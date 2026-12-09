import numpy as np
from PIL import Image, ImageDraw

from maatik_engine.extend import extend_baselines


def _page(letters_from, found_from, pale_from=None):
    W, H = 1800, 600
    im = Image.new("L", (W, H), 230)
    d = ImageDraw.Draw(im)
    # A line of "letters" from letters_from to 1600 at y 200-260 (baseline at 260).
    for x in range(letters_from, 1600, 45):
        d.rectangle([x, 205, x + 25, 258], fill=40)
    if pale_from is not None:  # show-through: pale strokes past the end of the line
        for x in range(pale_from, letters_from, 45):
            d.rectangle([x, 205, x + 25, 258], fill=185)
    line = {"id": "l1", "region": "main", "baseline": [[found_from, 260], [1600, 260]],
            "boundary": [[found_from, 190], [1600, 190], [1600, 275], [found_from, 275]]}
    return {"image": {"width": W, "height": H}, "lines": [line]}, np.asarray(im)


def test_a_cut_end_is_stretched_to_the_last_writing():
    page, gray = _page(letters_from=300, found_from=800)
    r = extend_baselines(page, gray)
    assert r["extended"] == 1
    left = min(x for x, _ in page["lines"][0]["baseline"])
    assert 280 <= left <= 360


def test_a_whole_line_is_left_alone():
    page, gray = _page(letters_from=300, found_from=300)
    assert extend_baselines(page, gray)["extended"] == 0


def test_show_through_is_not_writing():
    page, gray = _page(letters_from=800, found_from=800, pale_from=300)
    assert extend_baselines(page, gray)["extended"] == 0
