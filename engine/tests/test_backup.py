import tarfile

from maatik_engine import backup


def make(root):
    (root / "manuscripts" / "ms-a" / "pages").mkdir(parents=True)
    (root / "manuscripts" / "ms-a" / "pages" / "0001.json").write_text("{}")
    (root / "manuscripts" / "toledano-rh").mkdir(parents=True)
    (root / "manuscripts" / "toledano-rh" / "manuscript.json").write_text("{}")
    (root / "users.json").write_text("[]")
    (root / "lexicon").mkdir()
    (root / "lexicon" / "x.json").write_text("1")
    (root / "experiments").mkdir()
    (root / "experiments" / "big.json").write_text("x" * 100)


def test_parts_and_tar(tmp_path):
    make(tmp_path)
    ps = {p["name"]: p for p in backup.parts(tmp_path)}
    assert set(ps) == {"system", "ms-a", "toledano-rh"}
    assert ps["system"]["files"] == 2          # users.json and the lexicon; not experiments
    out = tmp_path / "out.tar"
    backup.write_tar(tmp_path, "ms-a", out)
    assert tarfile.open(out).getnames() == ["manuscripts/ms-a/pages/0001.json"]


def test_stamp_changes_with_content(tmp_path):
    make(tmp_path)
    a = {p["name"]: p["stamp"] for p in backup.parts(tmp_path)}
    (tmp_path / "manuscripts" / "ms-a" / "pages" / "0001.json").write_text('{"x": 1}')
    b = {p["name"]: p["stamp"] for p in backup.parts(tmp_path)}
    assert a["ms-a"] != b["ms-a"] and a["system"] == b["system"]


def test_bad_part_names(tmp_path):
    make(tmp_path)
    import pytest
    for bad in ("../x", "nope", ".hidden"):
        with pytest.raises(ValueError):
            backup.write_tar(tmp_path, bad, tmp_path / "o.tar")
