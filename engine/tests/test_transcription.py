import io

import pytest

from maatik_engine import pagejson as pj
from maatik_engine import transcription as tr
from maatik_engine.layout import furniture_kinds


def line(i, text, y, x0=100, x1=900, status="pending", source="engine"):
    return {"id": f"l_{i:012x}", "order": i, "region": "main", "baseline": [[x0, y], [x1, y]],
            "boundary": [[x0, y - 30], [x1, y - 30], [x1, y + 5], [x0, y + 5]], "text": text,
            "words": [], "engine_text": text, "llm": None, "source": source, "status": status,
            "model_version": "base:ppocrv6-small"}


BODY = ["אחר קריאת התורה יכין כל אדם את עצמו", "לקיים מצות עשה של תקיעת שופר שכתוב",
        "בתורה יום תרועה יהיה לכם ויוסיף חרדה", "על חרדתו כי אעפ שתקיעת שופר בר״ה היא"]
TRUTH = ["אחר קריאת התורה יכין כל אדם את עצמו", "לקיים מצות עשה של תקיעת שופר שכתוב",
         "בתורה יום תרועה יהיה לכם ויוסיף חרדה", 'על חרדתו כי אע"פ שתקיעת שופר בר"ה היא']


def page(lines, revision=1):
    return {"schema_version": 1, "revision": revision, "image": {"file": "0001.jpg", "width": 1000, "height": 1500},
            "lines": lines}


def furnished_page():
    ls = [line(0, "שחרית של ר״ה", 40, 400, 600), line(1, "רמא", 45, 850, 900)]
    ls += [line(i + 2, t, 120 + 50 * i) for i, t in enumerate(BODY)]
    ls.append(line(6, "בשמים", 600, 100, 220))
    return page(ls)


def test_furniture_kinds_head_folio_catchword():
    p = furnished_page()
    kinds = furniture_kinds(p["lines"])
    by_text = {l["text"]: kinds.get(l["id"]) for l in p["lines"]}
    assert by_text["שחרית של ר״ה"] == "heading"
    assert by_text["רמא"] == "folio"
    assert by_text["בשמים"] == "catchword"
    assert all(by_text[t] is None for t in BODY)


def test_apply_approves_solid_lines_marks_furniture_and_keeps_engine_reading():
    p = furnished_page()
    rep = tr.apply([(1, p)], " ".join(TRUTH), file_name="t.docx", by="yosef")
    body = [l for l in p["lines"] if l["region"] == "main"]
    assert [l["text"] for l in body] == TRUTH
    assert all(l["status"] == "approved" for l in body)
    assert body[3]["engine_text"] == BODY[3]
    regions = {l["text"]: l["region"] for l in p["lines"]}
    assert regions["שחרית של ר״ה"] == "heading" and regions["רמא"] == "folio" and regions["בשמים"] == "catchword"
    assert p["revision"] == 2 and p["imported"]["revision"] == 2 and p["imported"]["by"] == "yosef"
    assert rep["totals"]["approved"] == 4 and rep["totals"]["heading"] == 1
    assert rep["model_alone"]["lines"] == 4 and rep["model_alone"]["cer"] > 0
    assert rep["pages_written"] == 1 and rep["pages_protected"] == []


def test_worked_pages_are_not_written_but_still_anchor_the_alignment():
    worked = page([line(0, BODY[0], 100), line(1, BODY[1], 150, status="approved")])
    worked["lines"][1]["text"] = TRUTH[1]
    fresh = page([line(2, BODY[2], 100), line(3, BODY[3], 150)])
    rep = tr.apply([(1, worked), (2, fresh)], " ".join(TRUTH))
    assert worked["revision"] == 1 and "imported" not in worked
    assert worked["lines"][0]["text"] == BODY[0] and worked["lines"][0]["status"] == "pending"
    assert [l["text"] for l in fresh["lines"]] == TRUTH[2:]
    assert rep["pages_protected"] == [1]


def test_a_page_only_touched_by_an_import_can_be_imported_again():
    p = page([line(i, t, 100 + 50 * i) for i, t in enumerate(BODY)])
    tr.apply([(1, p)], " ".join(TRUTH))
    assert tr.writable(p)
    p["revision"] += 1  # a save in the editor
    assert not tr.writable(p)


def test_text_running_past_the_scans_is_not_put_on_the_last_line():
    p = page([line(i, t, 100 + 50 * i) for i, t in enumerate(BODY[:2])])
    extra = " ".join(["ועוד טקסט מעמודים שלא נסרקו עדיין"] * 20)
    rep = tr.apply([(1, p)], " ".join(TRUTH[:2]) + " " + extra)
    assert p["lines"][0]["status"] == "approved"
    assert len(p["lines"][1]["text"]) < 100
    assert rep["totals"]["unmatched"] + rep["totals"]["approved"] + rep["totals"]["suggested"] == 2


def test_read_docx_and_text_files():
    from docx import Document

    d = Document()
    d.add_paragraph("שורה ראשונה של התעתוק")
    d.add_paragraph("והמשך")
    buf = io.BytesIO()
    d.save(buf)
    assert tr.read_file(buf.getvalue(), "x.docx") == "שורה ראשונה של התעתוק\nוהמשך"
    assert tr.read_file("טקסט".encode("cp1255"), "x.txt") == "טקסט"
    with pytest.raises(ValueError):
        tr.read_file(b"\xd0\xcf\x11\xe0", "old.doc")
    with pytest.raises(ValueError):
        tr.apply([(1, page([line(0, "abc", 100)]))], "no hebrew here at all")


def test_page_text_leaves_out_folio_and_catchword_and_regions_round_trip_alto():
    p = furnished_page()
    for l, r in zip(p["lines"], ["heading", "folio", "main", "main", "main", "main", "catchword"]):
        l["region"] = r
    text = pj.page_text(p)
    assert "רמא" not in text and "בשמים" not in text and "שחרית" in text
    back = pj.from_alto(pj.to_alto(dict(p, schema_version=1)))
    assert {l["id"]: l["region"] for l in back["lines"]} == {l["id"]: l["region"] for l in p["lines"]}


def test_realign_page_after_the_lines_were_put_in_order():
    # The engine numbered the lines wrongly (2 before 1), so the import put each text on the
    # wrong line. The person puts the lines in order; the transcription is split again.
    other = page([line(0, BODY[0], 100, status="approved")])
    other["lines"][0]["text"] = TRUTH[0]
    p = page([line(1, BODY[2], 100), line(2, BODY[1], 150), line(3, BODY[3], 200)])
    tr.apply([(1, other), (2, p)], " ".join(TRUTH))
    assert p["lines"][0]["text"] != TRUTH[2]        # the wrong order gave the wrong texts
    p["lines"][0]["order"], p["lines"][1]["order"] = 1, 0   # the person's new order
    rev = p["revision"]
    info = tr.realign_page([(1, other), (2, p)], " ".join(TRUTH), target=2)
    by_id = {l["id"]: l for l in p["lines"]}
    assert by_id["l_000000000002"]["text"] == TRUTH[1]
    assert by_id["l_000000000001"]["text"] == TRUTH[2]
    assert by_id["l_000000000003"]["text"] == TRUTH[3]
    assert info["changed"] >= 2 and info["lines"] == 3
    assert all(by_id[i]["engine_text"] for i in by_id)            # the engine's reading is kept
    assert other["lines"][0]["text"] == TRUTH[0] and p["revision"] == rev   # the caller writes


def test_clean_leaves_out_page_numbers_numbering_marks_and_chosen_paragraphs():
    text = "רשימה יח\nכת\"י כב · Or. 9977\n1\nא. אחר קריאת התורה, יכין כל אדם (את) עצמו.\nטז. לקיים מצות עשה [=הערה] של תקיעת שופר"
    main, notes, rep = tr.clean(text)
    assert rep["page_numbers"] == 1 and rep["numbering"] == 2 and rep["marks_removed"] >= 4
    assert [p["i"] for p in rep["paragraphs"] if p["suggest_skip"]] == [0, 1]   # short title, Latin letters
    assert notes == ["=הערה"]
    main, _, rep = tr.clean(text, skip={0, 1})
    assert main == "אחר קריאת התורה יכין כל אדם את עצמו לקיים מצות עשה של תקיעת שופר"
    assert rep["skipped"] == [0, 1]
    # Geresh and gershayim are written in the manuscripts: they stay.
    assert tr.clean('ר"ה ור\' יוסף, אמר.')[0] == 'ר"ה ור\' יוסף אמר'


def test_training_text_has_no_transcriber_punctuation():
    p = page([line(0, BODY[0], 100, status="approved")])
    p["lines"][0]["text"] = 'אחר קריאת, התורה. (יכין) ר"ה'
    t = pj.training_page(p)
    assert t["lines"][0]["text"] == 'אחר קריאת התורה יכין ר"ה'
    assert p["lines"][0]["text"] == 'אחר קריאת, התורה. (יכין) ר"ה'   # the page itself keeps it
    p["lines"][0]["text"] = ", ."
    assert pj.training_page(p)["lines"] == []
