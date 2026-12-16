"""Download the backup parts that changed since the last backup (engine endpoints /v1/backup/...),
for uploading to the owner's Drive (the owner, 16.12.2026). Needs MAATIK_ENGINE_URL and the
engine token (as engine_client.py). Nothing on the engine changes.

    python engine/scripts/backup_fetch.py <out-dir> [last-manifest.json]

The layout in Drive (the owner: "each one in its own folder"): one folder per manuscript, named
after it, and one "מערכת" folder. In each, the data (pages, training files, transcriptions,
reports, logs; no scans, see maatik_engine/backup.py) as a gzip tar cut into pieces, and one
subfolder per trained model holding the model file itself. The Drive connector takes about 7 MB
a file, so files are cut into pieces of PIECE bytes: <name>.001, .002, ... (join them with cat).

A part whose stamp did not change is not downloaded. A model file never changes (a new training
is a new version), so a model already in Drive is not uploaded again.

Writes <out-dir>/manifest.json and <out-dir>/plan.tsv, and prints the plan, tab separated:
    FOLDER  <key>  <parent key, or ROOT>  <title>        a Drive folder to create
    UPLOAD  <key>  <folder key>  <title>  <bytes>  sha256:<hex>:<path>
After creating and uploading, write "<key> <drive id>" lines to a file and run backup_record.py.
"""

import hashlib
import io
import json
import re
import sys
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

PIECE = 6_600_000  # bytes; the Drive connector took 6.6 MB (16.12.2026) and refuses about 7 MB
SYSTEM_TITLE = "מערכת – משתמשים, מודלים כלליים, מילון"


def cut(data: bytes, out: Path, key: str) -> list[dict]:
    """data as pieces out/<key>.001, .002, ..."""
    pieces = []
    for i in range(0, max(len(data), 1), PIECE):
        chunk = data[i:i + PIECE]
        name = f"{key}.{i // PIECE + 1:03d}"
        (out / name).write_bytes(chunk)
        pieces.append({"file": name, "bytes": len(chunk), "sha256": hashlib.sha256(chunk).hexdigest()})
    return pieces


def model_title(part: str, rel: str) -> str:
    """'manuscripts/x/models/v2/best_0.9394.safetensors' -> 'מודל קריאה v2 (דיוק 93.9%)'."""
    bits = rel.split("/")
    version = bits[-2]
    m = re.match(r"best_(0\.\d+)", bits[-1])
    acc = f" (דיוק {float(m.group(1)) * 100:.1f}%)" if m else ""
    if part != "system":
        return f"מודל קריאה {version}{acc}"
    kind = bits[-3]
    if kind == "general":
        return f"מודל כללי {version}{acc}"
    if kind == "segmentation":
        return f"מודל מציאת השורות {version}"
    return f"מודל {kind} {version}{acc}"


def model_folder_key(part: str, rel: str) -> str:
    """The Drive folder key of a model: '<part>/v2', or for the shared models '<part>/general/v4'."""
    bits = rel.split("/")
    return f"{part}/{'/'.join(bits[-3:-1] if part == 'system' else bits[-2:-1])}"


def download(s, base: str, name: str) -> bytes:
    for attempt in range(4):
        try:
            with s.get(f"{base}/v1/backup/part/{name}", timeout=1800, stream=True) as r:
                r.raise_for_status()
                buf = io.BytesIO()
                for chunk in r.iter_content(1 << 20):
                    buf.write(chunk)
                return buf.getvalue()
        except Exception as e:  # noqa: BLE001
            print("retry", name, str(e)[:120], file=sys.stderr)
            time.sleep(10 * (attempt + 1))
    raise SystemExit(f"could not download {name}")


def split_part(raw: bytes) -> tuple[bytes, dict[str, bytes]]:
    """The part's tar.gz -> (the same without model files, {path: model file})."""
    models = {}
    out = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as src, \
            tarfile.open(fileobj=out, mode="w:gz", compresslevel=6) as dst:
        for m in src.getmembers():
            if m.isfile() and m.name.endswith(".safetensors"):
                models[m.name] = src.extractfile(m).read()
            else:
                dst.addfile(m, src.extractfile(m) if m.isfile() else None)
    return out.getvalue(), models


def build(parts: list[dict], names: dict, last: dict, fetch, out: Path, at: str) -> tuple[dict, list[tuple]]:
    """The new manifest and the plan. fetch(name) returns a part's tar.gz bytes."""
    if "folders" not in last:  # nothing yet, or the first (flat) layout of 16.12.2026
        last = {"folders": {}, "parts": {}, "models": {}}
    manifest = {"at": at, "folders": dict(last["folders"]), "parts": {}, "models": {}}
    plan: list[tuple] = []

    def folder(key: str, parent: str, title: str) -> None:
        if key not in manifest["folders"] and not any(p[0] == "FOLDER" and p[1] == key for p in plan):
            plan.append(("FOLDER", key, parent, title))

    def upload(pieces: list[dict], folder_key: str) -> None:
        for c in pieces:
            title = c["file"].split("__")[-1]
            plan.append(("UPLOAD", c["file"], folder_key, title, str(c["bytes"]), f"sha256:{c['sha256']}:{out / c['file']}"))

    def keep_models(name: str) -> None:
        for rel, mod in last["models"].items():
            if mod["part"] == name:
                manifest["models"][rel] = mod

    for p in parts:
        name = p["name"]
        title = SYSTEM_TITLE if name == "system" else f"{names.get(name) or name} – {name}"
        prev = last["parts"].get(name, {})
        entry = dict(p, title=title)
        folder(name, "ROOT", title)
        if prev.get("stamp") == p["stamp"] and prev.get("drive_ids"):
            entry["pieces"], entry["drive_ids"] = prev["pieces"], prev["drive_ids"]
            manifest["parts"][name] = entry
            keep_models(name)
            continue
        data, models = split_part(fetch(name))
        entry["data_bytes"] = len(data)
        entry["pieces"] = cut(data, out, f"{name}.tar.gz")
        entry["upload"] = True
        if prev.get("drive_ids"):
            entry["old_drive_ids"] = prev["drive_ids"]
        upload(entry["pieces"], name)
        manifest["parts"][name] = entry
        for rel, blob in sorted(models.items()):
            sha = hashlib.sha256(blob).hexdigest()
            had = last["models"].get(rel)
            mod = {"part": name, "folder": model_folder_key(name, rel), "title": model_title(name, rel),
                   "bytes": len(blob), "sha256": sha}
            if had and had.get("sha256") == sha and had.get("drive_ids"):
                manifest["models"][rel] = dict(mod, pieces=had["pieces"], drive_ids=had["drive_ids"])
                continue
            folder(mod["folder"], name, mod["title"])
            mod["pieces"] = cut(blob, out, rel.replace("/", "__"))
            mod["upload"] = True
            if had and had.get("drive_ids"):
                mod["old_drive_ids"] = had["drive_ids"]
            upload(mod["pieces"], mod["folder"])
            manifest["models"][rel] = mod
    for name, prev in last["parts"].items():  # a manuscript deleted on the site keeps its last backup
        if name not in manifest["parts"] and prev.get("drive_ids"):
            manifest["parts"][name] = dict(prev, gone=prev.get("gone") or at[:10])
            keep_models(name)
    return manifest, plan


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    last = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")) if len(sys.argv) > 2 else {}
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from engine_client import session

    s, base = session()
    parts = s.get(f"{base}/v1/backup/parts", timeout=600).json()["parts"]
    names = {m["slug"]: m.get("name") or "" for m in s.get(f"{base}/v1/manuscripts", timeout=120).json()}
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    manifest, plan = build(parts, names, last, lambda n: download(s, base, n), out, at)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "plan.tsv").write_text("".join("\t".join(p) + "\n" for p in plan), encoding="utf-8")
    for p in plan:
        print("\t".join(p), flush=True)
    ups = [p for p in plan if p[0] == "UPLOAD"]
    print(f"parts {len(parts)}; folders to create {len(plan) - len(ups)}; pieces to upload {len(ups)}, "
          f"{sum(int(p[4]) for p in ups) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
