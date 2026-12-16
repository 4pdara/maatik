"""The Drive layout of the backup (scripts/backup_fetch.py, backup_record.py): a folder per part,
a subfolder per model, only what changed is uploaded again, and replaced copies go to the trash."""

import io
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import backup_fetch as bf  # noqa: E402
import backup_record as br  # noqa: E402


def tgz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def run(tmp, parts, store, last):
    out = tmp / f"out{len(list(tmp.iterdir()))}"
    out.mkdir()
    manifest, plan = bf.build(parts, {"ms-a": "כתב יד א"}, last, lambda n: store[n], out, "2026-12-16T00:00:00+00:00")
    ids = {p[1]: f"id-{p[1]}" for p in plan}
    trash = br.record(manifest, [list(p) for p in plan], ids)
    return manifest, plan, trash, out


def test_layout_and_weekly_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(bf, "PIECE", 10)
    model = b"M" * 25  # three pieces
    store = {"system": tgz({"users.json": b"[]", "models/general/v4/best_0.9383.safetensors": b"G" * 5}),
             "ms-a": tgz({"manuscripts/ms-a/pages/0001.json": b"{}",
                          "manuscripts/ms-a/models/v1/best_0.9572.safetensors": model})}
    parts = [{"name": "system", "stamp": "s1"}, {"name": "ms-a", "stamp": "a1"}]
    m1, plan1, trash1, out1 = run(tmp_path, parts, store, {})
    folders = {p[1]: (p[2], p[3]) for p in plan1 if p[0] == "FOLDER"}
    assert folders["ms-a"] == ("ROOT", "כתב יד א – ms-a")
    assert folders["ms-a/v1"] == ("ms-a", "מודל קריאה v1 (דיוק 95.7%)")
    assert folders["system/general/v4"] == ("system", "מודל כללי v4 (דיוק 93.8%)")
    model_ups = [p for p in plan1 if p[0] == "UPLOAD" and p[2] == "ms-a/v1"]
    assert [p[3] for p in model_ups] == ["best_0.9572.safetensors.001", "best_0.9572.safetensors.002",
                                         "best_0.9572.safetensors.003"]
    assert b"".join((out1 / p[1]).read_bytes() for p in model_ups) == model
    # the data has no model inside
    data = b"".join((out1 / c["file"]).read_bytes() for c in m1["parts"]["ms-a"]["pieces"])
    assert tarfile.open(fileobj=io.BytesIO(data)).getnames() == ["manuscripts/ms-a/pages/0001.json"]
    assert trash1 == []

    # a week later: ms-a has a changed page and a new model v2; system did not change
    store["ms-a"] = tgz({"manuscripts/ms-a/pages/0001.json": b'{"x": 1}',
                         "manuscripts/ms-a/models/v1/best_0.9572.safetensors": model,
                         "manuscripts/ms-a/models/v2/best_0.9600.safetensors": b"N" * 5})
    parts2 = [{"name": "system", "stamp": "s1"}, {"name": "ms-a", "stamp": "a2"}]
    m2, plan2, trash2, _ = run(tmp_path, parts2, store, m1)
    assert [p[1] for p in plan2 if p[0] == "FOLDER"] == ["ms-a/v2"]
    ups = {p[2] for p in plan2 if p[0] == "UPLOAD"}
    assert ups == {"ms-a", "ms-a/v2"}  # the data and the new model only; v1 and system stay
    assert sorted(trash2) == sorted(m1["parts"]["ms-a"]["drive_ids"])
    assert m2["models"]["manuscripts/ms-a/models/v1/best_0.9572.safetensors"]["drive_ids"] == \
        m1["models"]["manuscripts/ms-a/models/v1/best_0.9572.safetensors"]["drive_ids"]

    # the manuscript is deleted on the site: its last backup stays, marked gone
    m3, plan3, trash3, _ = run(tmp_path, [{"name": "system", "stamp": "s1"}], store, m2)
    assert plan3 == [] and trash3 == [] and m3["parts"]["ms-a"]["gone"] == "2026-12-16"
    assert len([r for r in m3["models"] if r.startswith("manuscripts/ms-a/")]) == 2


def test_record_refuses_missing_ids(tmp_path):
    import pytest

    with pytest.raises(SystemExit):
        br.record({"folders": {}, "parts": {}, "models": {}}, [["FOLDER", "x", "ROOT", "t"]], {})
