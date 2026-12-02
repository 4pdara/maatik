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
    Image.new("RGB", (100, 75), "black").save(tmp_path / "page.jpg")  # a squarish landscape page: not a strip
    assert _padded_for_lines(tmp_path / "page.jpg", tmp_path) == (tmp_path / "page.jpg", None)
    alto = tmp_path / "a.xml"
    alto.write_text('<alto xmlns="http://www.loc.gov/standards/alto/ns-v4#"><Layout><Page WIDTH="400" HEIGHT="560"/></Layout></alto>')
    _unpad_alto(alto, size)
    assert 'HEIGHT="100"' in alto.read_text() and 'WIDTH="400"' in alto.read_text()


def test_specks_are_marked_not_text_and_go_last():
    from maatik_engine.pagejson import from_kraken_alto

    def tl(i, x0, x1, y, words):
        strings = "".join(f'<String CONTENT="{w}" WC="0.9" HPOS="{x0}" VPOS="{y-30}" WIDTH="10" HEIGHT="30"/>' for w in words)
        return (f'<TextLine ID="l{i}" BASELINE="{x1} {y} {x0} {y}"><Shape><Polygon POINTS="{x0} {y-40} {x1} {y-40} {x1} {y+10} {x0} {y+10}"/></Shape>'
                f'{strings}</TextLine>')
    alto = ('<alto xmlns="http://www.loc.gov/standards/alto/ns-v4#"><Layout><Page WIDTH="4000" HEIGHT="1200"><PrintSpace><TextBlock>'
            + tl(1, 3000, 3050, 100, [])            # a speck on the right, read as nothing
            + tl(2, 2900, 3200, 400, ["א"])          # a stray mark, one letter
            + tl(3, 50, 2400, 600, ["שלום", "עולם", "הזה"])
            + tl(4, 40, 2390, 700, ["ועוד", "שורה", "ארוכה"])
            + tl(5, 1800, 2380, 900, ["סוף", "הקטע"])  # a short real line: kept as text
            + '</TextBlock></PrintSpace></Page></Layout></alto>')
    page = from_kraken_alto(alto, "x.jpg", "base")
    regions = [(l["engine_text"], l["region"]) for l in page["lines"]]
    assert regions[:3] == [("שלום עולם הזה", "main"), ("ועוד שורה ארוכה", "main"), ("סוף הקטע", "main")]
    assert [r for _, r in regions[3:]] == ["decoration", "decoration"]
