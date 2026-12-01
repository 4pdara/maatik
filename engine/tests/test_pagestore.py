import json

import pytest

from maatik_engine import pagestore


def _ms(tmp_path):
    ms = tmp_path / "ms"
    (ms / "pages").mkdir(parents=True)
    (ms / "manuscript.json").write_text(json.dumps({"name": "x", "split": {"test": [2], "train": [1, 3]},
                                                    "page_labels": {"1": "101A"}}), encoding="utf-8")
    for n in (1, 2, 3):
        (ms / "pages" / f"{n:04d}.jpg").write_bytes(b"\xff\xd8" + bytes([n]))
        (ms / "pages" / f"{n:04d}.json").write_text(json.dumps({"lines": [
            {"status": "approved"}, {"status": "pending"}]}), encoding="utf-8")
    (ms / "pages" / "0001.ppocrv6-small.alto.xml").write_text("<alto/>")
    (ms / "pages" / "0001.thumb.jpg").write_bytes(b"t")
    (ms / "pages" / "0010.jpg").write_bytes(b"\xff\xd8")  # 0010 must not be taken for 0001
    return ms


def test_delete_moves_every_file_of_the_page_aside(tmp_path):
    ms = _ms(tmp_path)
    e = pagestore.delete_page(ms, 1, by="yosef")
    assert pagestore.page_files(ms, 1) == []
    assert (ms / "pages" / "0010.jpg").exists() and (ms / "pages" / "0002.jpg").exists()
    kept = sorted(p.name for p in (ms / e["dir"]).iterdir())
    assert kept == ["0001.jpg", "0001.json", "0001.ppocrv6-small.alto.xml", "0001.thumb.jpg"]
    m = json.loads((ms / "manuscript.json").read_text())
    assert m["deleted_pages"][0]["page"] == 1 and m["deleted_pages"][0]["label"] == "101A"
    assert m["deleted_pages"][0]["approved"] == 1 and m["deleted_pages"][0]["by"] == "yosef"
    assert m["split"] == {"test": [2], "train": [1, 3]}  # the split never changes
    assert pagestore.deleted_numbers(m) == {1}


def test_restore_brings_the_same_files_back(tmp_path):
    ms = _ms(tmp_path)
    pagestore.delete_page(ms, 2)
    pagestore.restore_page(ms, 2, by="yosef")
    assert (ms / "pages" / "0002.jpg").read_bytes() == b"\xff\xd8\x02"
    m = json.loads((ms / "manuscript.json").read_text())
    assert m["deleted_pages"][0]["restored_by"] == "yosef" and pagestore.deleted_numbers(m) == set()
    assert not (ms / "deleted" / m["deleted_pages"][0]["dir"].split("/")[-1]).exists()


def test_delete_missing_and_restore_twice_are_refused(tmp_path):
    ms = _ms(tmp_path)
    with pytest.raises(FileNotFoundError):
        pagestore.delete_page(ms, 7)
    with pytest.raises(FileNotFoundError):
        pagestore.restore_page(ms, 3)
    pagestore.delete_page(ms, 3)
    (ms / "pages" / "0003.jpg").write_bytes(b"\xff\xd8new")
    with pytest.raises(FileExistsError):
        pagestore.restore_page(ms, 3)
