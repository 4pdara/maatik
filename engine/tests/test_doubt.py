from pathlib import Path

from maatik_engine import doubt


def test_forms_are_counted_without_niqqud_tags_or_quote_variants(tmp_path: Path):
    c = doubt.count_forms('<b>בְּרֵאשִׁית</b> בָּרָא, אע״פ ח"ו אע"פ')
    assert c["בראשית"] == 1 and c["ברא"] == 1 and c['אע"פ'] == 2 and c['ח"ו'] == 1
    p = tmp_path / "lex.tsv.gz"
    doubt.save_lexicon(c, p)
    assert doubt.load_lexicon(p) == dict(c)
    assert doubt.form("אע״פ,") == 'אע"פ' and doubt.form("(שופר).") == "שופר"


def test_score_levels_follow_the_signals():
    good = doubt.score(0.99, -0.5, -0.8, 50_000, 1, 4, False)
    bad = doubt.score(0.70, -12.0, -14.0, 0, 3, 7, True)
    assert doubt.level(good) is None
    assert doubt.level(bad) == "high"
    assert bad > doubt.score(0.70, -12.0, -14.0, 0, 3, 7, False)  # disagreement adds doubt


class FakeLM:
    def line(self, words, prev, nxt):
        return [(-12.0, -13.0, 2) if w == "הפפורים" else (-0.3, -0.5, 1) for w in words]


def test_page_doubt_marks_the_garbled_word_and_skips_hand_drawn_lines():
    def w(t, c=0.97):
        return {"text": t, "confidence": c, "box": [0, 0, 1, 1], "alternatives": [], "doubtful": False}
    page = {"lines": [
        {"id": "a", "order": 0, "source": "engine", "region": "main", "engine_text": "יום הפפורים",
         "words": [w("יום"), w("הפפורים", 0.9)]},
        {"id": "b", "order": 1, "source": "manual", "region": "main", "engine_text": "", "words": []},
        {"id": "c", "order": 2, "source": "engine", "region": "decoration", "engine_text": "x", "words": [w("x")]},
    ]}
    marks = doubt.page_doubt(page, FakeLM(), {"יום": 90_000}, {"a": "יום הכפורים"})
    assert set(marks) == {"a"}
    assert marks["a"][0]["level"] is None and marks["a"][1]["level"] == "high"
