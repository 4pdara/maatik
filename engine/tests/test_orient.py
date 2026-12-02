import json

from PIL import Image

from maatik_engine import orient


def _page(widths, W=1000):
    return {"image": {"width": W, "height": 800},
            "lines": [{"boundary": [[0, 0], [int(w * W), 0], [int(w * W), 20], [0, 20]]} for w in widths]}


def test_sideways_is_slivers_or_nothing():
    assert orient.looks_sideways(_page([]))
    assert orient.looks_sideways(_page([0.01, 0.02, 0.015, 0.03, 0.9]))
    assert not orient.looks_sideways(_page([0.7, 0.65, 0.72, 0.1]))
    assert not orient.looks_sideways(None)


def test_turn_keeps_the_original_and_switches_back(tmp_path):
    Image.new("RGB", (40, 10), "white").save(tmp_path / "0003.jpg")
    (tmp_path / "0003.thumb.jpg").write_bytes(b"old")
    img = orient.set_turn(tmp_path, 3, 90, auto=True)
    with Image.open(img) as im:
        assert im.size == (10, 40)
    assert orient.current_image(tmp_path, 3) == img and orient.current_turn(tmp_path, 3) == 90
    assert not (tmp_path / "0003.thumb.jpg").exists()
    assert json.loads(orient.marker(tmp_path, 3).read_text())["auto"] is True
    with Image.open(tmp_path / "0003.jpg") as im:
        assert im.size == (40, 10)  # the scan itself never changes
    orient.set_turn(tmp_path, 3, 0, auto=False)
    assert orient.current_image(tmp_path, 3) == tmp_path / "0003.jpg" and orient.current_turn(tmp_path, 3) == 0


def test_reading_score_prefers_more_sure_text():
    good = {"lines": [{"words": [{"text": "שלום", "confidence": 0.9}, {"text": "עולם", "confidence": 0.8}]}]}
    bad = {"lines": [{"words": [{"text": "ו", "confidence": 0.2}]}]}
    assert orient.reading_score(good) > orient.reading_score(bad)
