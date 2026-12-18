"""calibrate(start_from=...): "recalibrate from the general model" trains from the shared
model, but is measured against the manuscript's own active version and replaces it only if
it reads the test pages better."""

import json
from pathlib import Path

import pytest

from maatik_engine import calibrate as cal


@pytest.fixture
def ms(tmp_path, monkeypatch):
    d = tmp_path / "ms"
    (d / "pages").mkdir(parents=True)
    for n in range(1, 7):
        (d / "pages" / f"{n:04d}.json").write_text("{}")
    v1 = d / "models" / "v1"
    v1.mkdir(parents=True)
    (v1 / "best.safetensors").write_text("own")
    (d / "manuscript.json").write_text(json.dumps({"active_model": "v1", "split": {"test": [6], "train": [1, 2, 3, 4, 5]}}))
    calls = {}

    def weights(out: Path):
        w = out / "best.safetensors"
        return w if w.exists() else None

    def finetune(start, fit, out, **kw):
        calls["start"] = start
        out.mkdir(parents=True, exist_ok=True)
        (out / "best.safetensors").write_text("new")
        return {"epochs": []}

    def evaluate(model, files, work, threads=2):
        calls.setdefault("evaluated", []).append(Path(model).read_text())
        return {"cer": calls["cer"][Path(model).read_text()], "wer": 0.3, "lines": 10, "chars": 100, "words": 20}

    monkeypatch.setattr(cal, "best_weights", weights)
    monkeypatch.setattr(cal, "finetune", finetune)
    monkeypatch.setattr(cal, "evaluate", evaluate)
    monkeypatch.setattr(cal, "ensure_split", lambda m, pages, n_test: m["split"])
    monkeypatch.setattr(cal, "build_sets", lambda *a: ([Path(f"{i}.xml") for i in range(5)], [Path("t.xml")], 50, 10))
    general = tmp_path / "general.safetensors"
    general.write_text("general")
    return d, general, calls


def test_restart_trains_from_shared_and_compares_with_own(ms):
    d, general, calls = ms
    calls["cer"] = {"own": 0.10, "new": 0.08}
    m = cal.calibrate(d, Path("/base"), start_from=(general, "general:v5"))
    assert calls["start"] == general
    assert calls["evaluated"] == ["own", "new"]          # before = the manuscript's own active version
    assert m["trained_from"] == "general:v5" and m["compared_with"] == "v1" and m["restarted"]
    assert m["promoted"] and json.loads((d / "manuscript.json").read_text())["active_model"] == "v2"


def test_restart_that_is_worse_keeps_the_old_version(ms):
    d, general, calls = ms
    calls["cer"] = {"own": 0.10, "new": 0.12}
    m = cal.calibrate(d, Path("/base"), start_from=(general, "general:v5"))
    assert not m["promoted"]
    assert json.loads((d / "manuscript.json").read_text())["active_model"] == "v1"


def test_plain_calibration_still_continues_from_own_version(ms):
    d, general, calls = ms
    calls["cer"] = {"own": 0.10, "new": 0.09}
    m = cal.calibrate(d, Path("/base"))
    assert calls["start"].read_text() == "own"
    assert m["trained_from"] == "v1" and not m["restarted"]
