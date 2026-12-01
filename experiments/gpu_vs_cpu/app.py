"""GPU vs CPU: the same short calibration, once on 8 CPU cores and once on a T4.

A separate Modal app (maatik-gpu-experiment), so the deployed engine does not change.
Run by .github/workflows/gpu-experiment.yml with `modal run`; nothing is deployed.

What it measures, on one manuscript (default toledano-rh):
    - training seconds per epoch on each worker (ketos, frozen BatchNorm, same settings
      as "improve the model": LR 1e-4, batch 8, no augment), from the base model
    - CER/WER of each result on the test pages, read on CPU the same way for both,
      to check the GPU run learns as well as the CPU run
    - duration and estimated cost of each arm (rule 2)

Only an experiment: the manuscript is read, never written. Its split must already exist.
Trained weights and the report go to /data/experiments/gpu-vs-cpu/<stamp>/<arm>/
(rule 5: nothing is overwritten). Test pages never go into training (rule 6).
The log is public (public repository), so only numbers are printed, never text.
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

from maatik_engine import BASE_MODELS, DEFAULT_MODEL

DATA = Path("/data")
MODELS = Path("/models")
OUT_ROOT = DATA / "experiments" / "gpu-vs-cpu"

# Prices from modal.com/pricing, read 01.12.2026.
USD_PER_CORE_SEC = 0.0000131
USD_PER_GIB_SEC = 0.00000222
USD_PER_GPU_SEC = {"T4": 0.000164}

CPU_ARM = {"cpu": 8.0, "memory_mib": 8192}  # the calibration worker the engine uses today
GPU_ARM = {"cpu": 4.0, "memory_mib": 8192, "gpu": "T4"}

TRAIN_TIMEOUT = 2400  # seconds of training on the GPU: caps the cost of a run that goes wrong
CPU_TRAIN_TIMEOUT = 9000  # 6 CPU epochs took 5,787 s for v2; at most ~1.10$ on 8 cores


def _download_models() -> list[str]:
    cmds = []
    for key, m in BASE_MODELS.items():
        if key != DEFAULT_MODEL:
            continue
        cmds += [
            "python -c \"from huggingface_hub import hf_hub_download; "
            f"hf_hub_download(repo_id='{m['repo']}', filename='{m['filename']}', "
            f"revision='{m['revision']}', local_dir='{(MODELS / key).as_posix()}')\"",
            f"echo '{m['sha256']}  {(MODELS / key / m['filename']).as_posix()}' | sha256sum -c -",
        ]
    return cmds


# CPU image: exactly the engine's (torch from the PyTorch CPU index).
cpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("torch==2.14.0", "torchvision==0.29.1", index_url="https://download.pytorch.org/whl/cpu")
    .uv_pip_install("kraken==7.2", "huggingface_hub==0.36.2")
    .run_commands(*_download_models())
    .apt_install("libfribidi0")
    .add_local_python_source("maatik_engine")
)
# GPU image: the same pins, but torch 2.14.0 from PyPI, which is the CUDA 13.0 build.
gpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("torch==2.14.0", "torchvision==0.29.1")
    .uv_pip_install("kraken==7.2", "huggingface_hub==0.36.2")
    .run_commands(*_download_models())
    .apt_install("libfribidi0")
    .add_local_python_source("maatik_engine")
)

app = modal.App("maatik-gpu-experiment")
volume = modal.Volume.from_name("maatik-data")


def _usd(seconds: float, arm: dict) -> float:
    per_sec = arm["cpu"] * USD_PER_CORE_SEC + arm["memory_mib"] / 1024 * USD_PER_GIB_SEC
    per_sec += USD_PER_GPU_SEC.get(arm.get("gpu", ""), 0.0)
    return round(seconds * per_sec, 4)


def _arm(name: str, arm: dict, device: str, slug: str, stamp: str, epochs: int, threads: int, workers: int,
         references: bool = False, train_timeout: int = TRAIN_TIMEOUT) -> dict:
    import tempfile

    from maatik_engine.calibrate import (active_model_path, build_sets, evaluate, load_json, page_numbers,
                                         split_validation)
    from maatik_engine.train import best_weights, finetune

    t0 = time.monotonic()
    volume.reload()
    out = OUT_ROOT / stamp / name
    record = {"kind": "gpu-vs-cpu", "arm": name, "slug": slug, "device": device, "worker": arm,
              "epochs": epochs, "threads": threads, "workers": workers,
              "started_at": datetime.now(timezone.utc).isoformat(), "out": str(out)}
    try:
        if device.startswith("cuda"):
            import torch

            if not torch.cuda.is_available():
                raise RuntimeError("CUDA is not available in the GPU container")
            record["cuda"] = {"torch": str(torch.__version__),  # TorchVersion would need torch to unpickle
                              "cuda": torch.version.cuda,
                              "device": torch.cuda.get_device_name(0),
                              "capability": list(torch.cuda.get_device_capability(0)),
                              "arch_list": torch.cuda.get_arch_list()}
            print(json.dumps({"arm": name, "cuda": record["cuda"]}), flush=True)
            # Fail early (cheaply) if this torch build has no kernels for the card.
            torch.ones(4, device=device).sum().item()

        ms_dir = DATA / "manuscripts" / slug
        manuscript = load_json(ms_dir / "manuscript.json", {})
        split = manuscript.get("split")
        if not split:
            raise ValueError("no stored split: calibrate the manuscript once first")
        base = MODELS / DEFAULT_MODEL / BASE_MODELS[DEFAULT_MODEL]["filename"]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            train_files, test_files, train_lines, test_lines = build_sets(ms_dir, page_numbers(ms_dir), split, tmp)
            fit_files, val_files = split_validation(train_files)
            record.update(train_lines=train_lines, test_lines=test_lines, test_pages=split["test"],
                          validation_pages=[int(p.stem) for p in (val_files or [])])
            if references:
                # The base model and the manuscript's active model, read the same way on the
                # same test lines, so the new result is compared with what exists today.
                active, active_name = active_model_path(ms_dir, manuscript, base)
                record["references"] = {"base": evaluate(base, test_files, tmp / "ref-base", threads=threads)}
                if active != base:
                    record["references"][active_name] = evaluate(active, test_files, tmp / "ref-active", threads=threads)
                print(json.dumps({"arm": name, "references": {k: {f: v.get(f) for f in ("cer", "wer", "lines", "chars")}
                                                                for k, v in record["references"].items()}}), flush=True)
            training = finetune(base, fit_files, out, fmt="alto", eval_files=val_files, epochs=epochs,
                                lrate=0.0001, threads=threads, workers=workers, device=device,
                                timeout=train_timeout)
            record["training"] = {k: v for k, v in training.items() if k != "log_tail"}
            print(json.dumps({"arm": name, "training_seconds": training["seconds"], "exit_code": training["exit_code"],
                              "timed_out": training["timed_out"], "epochs": training["epochs"]}), flush=True)
            if training.get("log_tail"):
                # ketos progress and errors only: no transcription text goes into its log.
                print(f"[{name}] ketos log tail:\n{training['log_tail'][-1500:]}", flush=True)
            weights = best_weights(out)
            if weights:
                t = time.monotonic()
                # Read on CPU in both arms, so the scores compare the models, not the readers.
                record["after"] = evaluate(weights, test_files, tmp / "eval", threads=threads)
                record["eval_seconds"] = round(time.monotonic() - t, 1)
                record["weights"] = str(weights.relative_to(out))
        record["status"] = "ok" if record.get("after") else "failed"
    except Exception as e:  # noqa: BLE001
        record.update(status="failed", error=str(e)[:2000])
        print(f"[{name}] failed: {record['error']}", flush=True)
    finally:
        seconds = round(time.monotonic() - t0, 2)
        record.update(seconds=seconds, estimated_usd=_usd(seconds, arm))
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        volume.commit()
    return record


@app.function(image=cpu_image, volumes={DATA.as_posix(): volume}, cpu=CPU_ARM["cpu"],
              memory=CPU_ARM["memory_mib"], timeout=3 * 3600)
def cpu_arm(slug: str, stamp: str, epochs: int) -> dict:
    # threads/workers as calibrate_manuscript uses them on 8 cores.
    return _arm("cpu-8", CPU_ARM, "cpu", slug, stamp, epochs, threads=6, workers=2,
                train_timeout=CPU_TRAIN_TIMEOUT)


@app.function(image=gpu_image, volumes={DATA.as_posix(): volume}, cpu=GPU_ARM["cpu"],
              memory=GPU_ARM["memory_mib"], gpu=GPU_ARM["gpu"], timeout=3600)
def gpu_arm(slug: str, stamp: str, epochs: int, references: bool = False, name: str = "gpu-t4") -> dict:
    return _arm(name, GPU_ARM, "cuda:0", slug, stamp, epochs, threads=2, workers=2, references=references)


@app.function(image=cpu_image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=120)
def log_runs(records: list[dict]) -> None:
    """Both arms' records into runs.jsonl from one container: two containers appending to
    the same file on a Volume would overwrite each other's commit."""
    volume.reload()
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    with (OUT_ROOT / "runs.jsonl").open("a", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    volume.commit()


@app.function(image=cpu_image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=120)
def collect(stamp: str) -> list[dict]:
    """The arms' reports of an earlier run, read back from the Volume and logged in runs.jsonl
    (for a run whose summary step failed after the arms had finished)."""
    volume.reload()
    records = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((OUT_ROOT / stamp).glob("*/report.json"))]
    logged = OUT_ROOT / "runs.jsonl"
    seen = {(r.get("arm"), r.get("out")) for r in map(json.loads, logged.read_text().splitlines())} if logged.exists() else set()
    new = [r for r in records if (r.get("arm"), r.get("out")) not in seen]
    if new:
        with logged.open("a", encoding="utf-8") as f:
            for r in new:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        volume.commit()
    return records


def _summary(r: dict) -> dict:
    ep = r.get("training", {}).get("epochs") or []
    per_epoch = [round(b["seconds"] - a["seconds"], 1) for a, b in zip([{"seconds": 0}] + ep, ep)]
    after = r.get("after") or {}
    return {"arm": r["arm"], "status": r["status"], "error": r.get("error"),
            "train_lines": r.get("train_lines"), "test_lines": r.get("test_lines"),
            "training_seconds": r.get("training", {}).get("seconds"), "epoch_seconds": per_epoch,
            "val_accuracy": [e["val_accuracy"] for e in ep],
            "cer": after.get("cer"), "wer": after.get("wer"), "chars": after.get("chars"),
            "references": {k: {f: v.get(f) for f in ("cer", "wer", "chars")} for k, v in (r.get("references") or {}).items()},
            "seconds": r["seconds"], "estimated_usd": r["estimated_usd"]}


@app.local_entrypoint()
def main(slug: str = "toledano-rh", epochs: int = 2, arms: str = "cpu,gpu", references: bool = False,
         gpu_repeats: int = 1, collect_stamp: str = ""):
    if collect_stamp:
        results = collect.remote(collect_stamp)
        print("SUMMARY " + json.dumps([_summary(r) for r in results]), flush=True)
        print("TOTAL_ESTIMATED_USD " + str(round(sum(r["estimated_usd"] for r in results), 4)), flush=True)
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    print(f"gpu-vs-cpu {slug} epochs={epochs} arms={arms} stamp={stamp}", flush=True)
    wanted = {a.strip() for a in arms.split(",")}
    calls = []
    if "cpu" in wanted:
        calls.append(cpu_arm.spawn(slug, stamp, epochs))
    if "gpu" in wanted:
        # Repeats: the same GPU calibration again, to see how much runs differ by chance.
        for i in range(max(1, gpu_repeats)):
            name = "gpu-t4" if gpu_repeats <= 1 else f"gpu-t4-r{i + 1}"
            calls.append(gpu_arm.spawn(slug, stamp, epochs, references and i == 0, name))
    results = [c.get() for c in calls]
    log_runs.remote(results)
    print("SUMMARY " + json.dumps([_summary(r) for r in results]), flush=True)
    print("TOTAL_ESTIMATED_USD " + str(round(sum(r["estimated_usd"] for r in results), 4)), flush=True)
