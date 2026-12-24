"""Proposed line ends: a letter the frame cuts is completed, and nothing past a real space is taken."""

import numpy as np

from maatik_engine.line_ends import propose

H, W, XH = 400, 1200, 40


def _page(frame_left: int, letters: list[tuple[int, int]], y: int = 200):
    """One row of square letters [x0, x1), and a line whose frame starts at frame_left."""
    gray = np.full((H, W), 220, dtype=np.uint8)
    for a, b in letters:  # an open square: strokes, like a letter
        gray[y - XH:y - XH + 7, a:b] = 40
        gray[y - 7:y, a:b] = 40
        gray[y - XH:y, b - 7:b] = 40
        gray[y - XH:y, a:a + 7] = 40
    line = {"id": "a", "region": "main", "baseline": [[frame_left, y], [1100, y]],
            "boundary": [[frame_left, y - 55], [1100, y - 55], [1100, y + 15], [frame_left, y + 15]]}
    return {"image": {"width": W, "height": H}, "lines": [line]}, gray


ROW = [(x, x + 32) for x in range(400, 1060, 40)]   # 8 pixels between letters


def test_a_cut_letter_is_completed():
    page, gray = _page(415, ROW)
    got = propose(page, gray)
    assert [(p["id"], p["side"]) for p in got] == [("a", "left")]
    assert 392 <= got[0]["to"] <= 400


def test_a_whole_line_is_left_alone():
    assert propose(*_page(396, ROW)) == []


def test_a_word_after_a_space_is_not_taken():
    page, gray = _page(415, [(300, 332), (340, 372)] + ROW)   # 28 pixels: a space between words
    got = propose(page, gray)
    assert len(got) == 1 and got[0]["to"] >= 392
    page, gray = _page(396, [(300, 332), (340, 372)] + ROW)
    assert propose(page, gray) == []


def test_not_into_another_line():
    page, gray = _page(415, ROW)
    page["lines"].append({"id": "b", "region": "main", "baseline": [[100, 200], [414, 200]],
                          "boundary": [[100, 145], [414, 145], [414, 215], [100, 215]]})
    assert [p for p in propose(page, gray) if p["id"] == "a"] == []


def test_a_pulled_out_stroke_is_not_a_letter():
    page, gray = _page(396, ROW)
    gray[193:200, 330:400] = 40
    assert propose(page, gray) == []
