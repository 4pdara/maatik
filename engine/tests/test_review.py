from maatik_engine import review as rv


def _line(i, text, status="pending"):
    return {"id": f"l_{i:012x}", "order": i, "region": "main", "baseline": [[0, 50 * i + 40], [900, 50 * i + 40]],
            "boundary": [[0, 50 * i], [900, 50 * i], [900, 50 * i + 45], [0, 50 * i + 45]],
            "text": text, "engine_text": text, "words": [], "source": "engine", "status": status}


def test_mechanical_only_moves_spaces_and_quote_marks():
    assert rv.mechanical("כיחטאנו", "כי חטאנו")
    assert rv.mechanical("זצל", 'זצ"ל')
    assert rv.mechanical("האוי בים", "האויבים")
    assert not rv.mechanical("ראשינן", "ראשינו")        # a letter changed
    assert not rv.mechanical("לאץ", "לארץ")              # a letter added
    assert rv.mechanical("ושבעלפק", 'ושבע לפ"ק')          # a space and quote marks only
    assert not rv.mechanical("ור\"ו", 'נר"ו')             # a letter changed


def test_clean_fixes_keeps_only_what_fits():
    band = [_line(0, "כיחטאנו ונשמעפתגם"), _line(1, "ולותוץ לאץ")]
    raw = [{"line": 1, "from": "כיחטאנו", "to": "כי חטאנו", "kind": "split", "why": "חסר רווח"},
           {"line": 2, "from": "לאץ", "to": "לארץ", "kind": "missing", "why": "חסרה ר"},
           {"line": 2, "from": "אינו בשורה", "to": "x", "kind": "word", "why": ""},             # not in the line
           {"line": 1, "from": "ונשמעפתגם", "to": "ונשמע פתגם [הקול]", "kind": "split", "why": ""},  # an explanation
           {"line": 2, "from": "ולותוץ", "to": "ולותוץ את המזבח", "kind": "word", "why": "מילים שלא נקראו"},  # long: fine
           {"line": 9, "from": "לאץ", "to": "לארץ", "kind": "missing", "why": ""}]              # no such line
    out = rv.clean_fixes(raw, band)
    assert [(f["from"], f["mechanical"]) for f in out] == [("כיחטאנו", True), ("לאץ", False), ("ולותוץ", False)]


def test_abbreviations_are_not_opened():
    assert rv.expands_abbreviation('נר"ו', "נטריה רחמנא ופרקיה")
    assert rv.expands_abbreviation("המלאח", "המלאח [המלאך]")
    assert not rv.expands_abbreviation("זצל", 'זצ"ל')
    assert not rv.expands_abbreviation("הנז", "הנשבר")


def test_run_applies_mechanical_fixes_to_waiting_lines_only(monkeypatch):
    page = {"lines": [_line(0, "כיחטאנו ראשינן"), _line(1, "ושבעלפק זצל", status="approved")]}
    answers = {0: [{"line": 1, "from": "כיחטאנו", "to": "כי חטאנו", "kind": "split", "why": ""},
                   {"line": 1, "from": "ראשינן", "to": "ראשינו", "kind": "final", "why": ""},
                   {"line": 2, "from": "זצל", "to": 'זצ"ל', "kind": "quotes", "why": ""}]}
    monkeypatch.setattr(rv, "ask_band", lambda client, img, band: (rv.clean_fixes(answers[0], band), {"usd": 0.01}, None))
    import sys
    import types
    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=lambda **k: None))
    review, page = rv.run(page, None)
    st = {(i["from"], i["status"]) for i in review["items"]}
    assert st == {("כיחטאנו", "applied"), ("ראשינן", "suggested"), ("זצל", "suggested")}
    lines = sorted(page["lines"], key=lambda l: l["order"])
    assert lines[0]["text"] == "כי חטאנו ראשינן" and lines[0]["engine_text"] == "כיחטאנו ראשינן"
    assert lines[1]["text"] == "ושבעלפק זצל"                   # approved: never changed by the review
    # The owner takes the letter fix and takes back the split.
    ids = {i["from"]: i["id"] for i in review["items"]}
    out = rv.decide(review, page, accept=[ids["ראשינן"]], reject=[ids["כיחטאנו"]])
    assert out == {"accepted": 1, "undone": 1, "rejected": 0, "missing": []}
    assert lines[0]["text"] == "כיחטאנו ראשינו"
