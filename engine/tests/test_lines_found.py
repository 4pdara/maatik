from PIL import Image

from maatik_engine.pagejson import poor_lines


def _page(widths, W=1000):
    return {"image": {"width": W, "height": 800},
            "lines": [{"boundary": [[0, 0], [int(w * W), 0], [int(w * W), 20], [0, 20]]} for w in widths]}


def test_poor_lines_is_slivers_or_nothing():
    assert poor_lines(_page([]))
    assert poor_lines(_page([0.01, 0.02, 0.015, 0.03, 0.9]))
    assert not poor_lines(_page([0.7, 0.65, 0.72, 0.1]))
    assert not poor_lines(None)


def test_a_strip_is_padded_below_and_keeps_its_coordinates(tmp_path):
    from maatik_engine.recognize import _padded_for_lines, _unpad_alto

    Image.new("RGB", (400, 100), "black").save(tmp_path / "strip.jpg")
    out, size = _padded_for_lines(tmp_path / "strip.jpg", tmp_path)
    assert size == (400, 100)
    with Image.open(out) as im:
        assert im.size == (400, 560) and im.getpixel((10, 10))[0] < 30 and im.getpixel((10, 300))[0] > 220
    Image.new("RGB", (100, 140), "black").save(tmp_path / "page.jpg")
    assert _padded_for_lines(tmp_path / "page.jpg", tmp_path) == (tmp_path / "page.jpg", None)
    alto = tmp_path / "a.xml"
    alto.write_text('<alto xmlns="http://www.loc.gov/standards/alto/ns-v4#"><Layout><Page WIDTH="400" HEIGHT="560"/></Layout></alto>')
    _unpad_alto(alto, size)
    assert 'HEIGHT="100"' in alto.read_text() and 'WIDTH="400"' in alto.read_text()
