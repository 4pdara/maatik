from maatik_engine.columns import across, gutter, split_across


def line(id_, x0, x1, y, words=None):
    return {"id": id_, "order": 0, "region": "main", "status": "pending", "source": "engine",
            "baseline": [[x0, y], [x1, y]], "boundary": [[x0, y - 40], [x1, y - 40], [x1, y + 8], [x0, y + 8]],
            "text": "", "engine_text": "", "words": words or []}


def page_two_columns(merged_rows=(3, 7)):
    lines = []
    for i in range(12):
        y = 100 + 60 * i
        if i in merged_rows:
            words = [{"text": f"R{i}", "box": [1100, y - 35, 300, 40]}, {"text": f"L{i}", "box": [200, y - 35, 300, 40]}]
            l = line(f"m{i}", 120, 1580, y, words)
            l["text"] = l["engine_text"] = f"R{i} L{i}"
            lines.append(l)
        else:
            lines += [line(f"r{i}", 900 + (i * 13) % 60, 1580, y), line(f"l{i}", 120, 760 - (i * 17) % 80, y)]
    for k, l in enumerate(lines):
        l["order"] = k
    return {"image": {"width": 1700, "height": 1000}, "lines": lines}


def test_gutter_and_lines_across():
    p = page_two_columns()
    X = gutter(p["lines"], 1700)
    assert 760 < X < 900
    assert sorted(across(p["lines"], X)) == ["m3", "m7"]


def test_split_across_cuts_and_orders_by_columns():
    p = page_two_columns()
    assert split_across(p) == 2
    texts = [l["text"] for l in p["lines"] if l["text"]]
    assert texts == ["R3", "R7", "L3", "L7"]           # right column first, then left
    right = [l for l in p["lines"] if l["text"] == "R3"][0]
    assert min(x for x, _ in right["boundary"]) >= 800 and right["derived_from"] == ["m3"]


def test_one_column_page_is_left_alone():
    lines = [line(f"a{i}", 100, 1600, 100 + 60 * i) for i in range(10)]
    p = {"image": {"width": 1700, "height": 1000}, "lines": lines}
    assert split_across(p) == 0


def test_page_of_one_column_with_a_margin_note_is_not_cut():
    # One column of long lines; beside a few of them a short note in the margin.
    lines = [line(f"a{i}", 100, 1500, 100 + 60 * i) for i in range(12)]
    lines += [line(f"n{i}", 1530, 1690, 100 + 60 * i) for i in (2, 5, 8)]
    for k, l in enumerate(lines):
        l["order"] = k
    p = {"image": {"width": 1700, "height": 1000}, "lines": lines}
    assert split_across(p) == 0
