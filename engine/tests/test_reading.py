"""Which model reads a manuscript (maatik_engine/reading.py): the model of the same writer's other
manuscript, picked by a person or offered from the first pages (the owner, 24.12.2026)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from maatik_engine import calibrate as cal
from maatik_engine import reading

BASE = (Path("/base"), "base:b")


def _ms(root, slug, model=None, lines=100, **fields):
    d = root / "manuscripts" / slug
    (d / "pages").mkdir(parents=True)
    if model:
        v = d / "models" / model
        v.mkdir(parents=True)
        (v / "best_0.9000.safetensors").write_text(slug)
        (v / "metrics.json").write_text(json.dumps({"version": model, "train_lines": lines, "after": {"cer": 0.05}}))
        fields["active_model"] = model
    (d / "manuscript.json").write_text(json.dumps(fields, ensure_ascii=False), encoding="utf-8")
    return fields


@pytest.fixture
def lib(tmp_path):
    g = tmp_path / "models" / "general" / "v6"
    g.mkdir(parents=True)
    (g / "best_0.9.safetensors").write_text("general")
    (tmp_path / "models" / "registry.json").write_text(json.dumps({"general": {"active": "v6"}}))
    _ms(tmp_path, "rafael", "v1", name="חידושים דינים", writer="ר' רפאל אבן צור", training_permission="owner")
    _ms(tmp_path, "private", "v1", name="פרטי", writer="משה", training_permission="none")
    return tmp_path


def _all(root):
    return {d.name: json.loads((d / "manuscript.json").read_text(encoding="utf-8")) for d in sorted((root / "manuscripts").iterdir())}


def _label(root, slug, m):
    return reading.current(root / "manuscripts", root / "models", slug, m, *BASE)[1]


def test_order_picked_then_own_then_shared(lib):
    assert _label(lib, "new", {}) == "general:v6"
    assert _label(lib, "new", {"reading_model": "ms:rafael"}) == "rafael:v1"
    own = _ms(lib, "own", "v2")
    assert _label(lib, "own", own) == "v2"
    assert _label(lib, "own", {**own, "reading_model": "ms:rafael"}) == "rafael:v1"
    assert _label(lib, "own", {**own, "reading_model": "general"}) == "general:v6"


def test_a_picked_model_that_may_not_be_used_is_passed_over_and_said(lib):
    for choice in ("ms:private", "ms:gone", "ms:new", "ms:../x"):
        m = {"reading_model": choice}
        assert _label(lib, "new", m) == "general:v6"
        assert reading.now(lib / "manuscripts", lib / "models", "new", m, "base:b")["lost"]
        assert reading.problem(lib / "manuscripts", "new", m, choice)
    ok = reading.now(lib / "manuscripts", lib / "models", "new", {"reading_model": "ms:rafael"}, "base:b")
    assert not ok["lost"] and ok["kind"] == "writer" and ok["writer"] == "ר' רפאל אבן צור" and ok["version"] == "v1"
    assert not reading.now(lib / "manuscripts", lib / "models", "new", {}, "base:b")["lost"]


def _g(writer, closeness="close"):
    return {"writer": writer, "closeness": closeness}


R = "ר' רפאל אבן צור"


def test_the_first_pages_must_agree():
    agree = reading.agreed_writer
    assert agree([(1, _g(R)), (2, _g(R, "very"))], 40) is None                       # too early to tell
    assert agree([(1, _g(R)), (2, _g(R, "very"))], 2)["writer"] == R                 # a manuscript of two pages
    assert agree([(1, _g(R)), (2, _g(R)), (3, _g(None, "unknown"))], 40) == {"writer": R, "votes": 2, "of": 3, "very": 0}
    assert agree([(1, _g(R)), (2, _g("אחר")), (3, _g(None, "unknown")), (4, _g(R))], 40) is None   # half is not most
    assert agree([(n, _g(None, "none")) for n in range(1, 9)], 40) is None            # nothing to go by
    late = [(n, _g(R)) for n in range(1, 11)] + [(n, _g("אחר")) for n in range(11, 40)]
    assert agree(late, 40)["of"] == 10                                                # only the first pages


def test_offer_only_a_model_of_that_writer_and_only_until_answered(lib):
    opts = lambda: reading.options(lib / "manuscripts", _all(lib), "new")  # noqa: E731
    three = [(n, _g(R)) for n in (1, 2, 3)]
    o = reading.offer({}, three, 40, opts)
    assert (o["value"], o["writer"], o["by"], o["votes"], o["of"]) == ("ms:rafael", R, "guess", 3, 3)
    assert reading.offer({}, [(n, _g("משה")) for n in (1, 2, 3)], 40, opts) is None    # has a model, may not lend it
    assert reading.offer({"active_model": "v1"}, three, 40, opts) is None
    assert reading.offer({"reading_model": "general"}, three, 40, opts) is None
    assert reading.offer({"reading_model_declined": [R]}, three, 40, opts) is None
    # The writer written in the manuscript's settings counts more than a guess, title or not.
    typed = reading.offer({"writer": "רפאל אבן צור"}, [], 40, opts)
    assert typed["value"] == "ms:rafael" and typed["by"] == "writer"
    assert reading.offer({"writer": "שלמה אבן צור"}, three, 40, opts) is None


def test_options_say_what_may_not_be_lent_and_leave_out_copies(lib):
    _ms(lib, "copy", "v1", name="עותק", same_as="rafael", training_permission="owner")
    _ms(lib, "nomodel", name="בלי", training_permission="owner")
    got = {o["slug"]: o["allowed"] for o in reading.options(lib / "manuscripts", _all(lib))}
    assert got == {"rafael": True, "private": False}


def test_improving_starts_from_the_writers_model_and_ends_the_pick(lib, monkeypatch):
    d = lib / "manuscripts" / "new"
    _ms(lib, "new", name="חדש", reading_model="ms:rafael", split={"test": [6], "train": [1, 2, 3, 4, 5]})
    calls = {}

    def finetune(start, fit, out, **kw):
        calls["start"] = Path(start).read_text()
        out.mkdir(parents=True, exist_ok=True)
        (out / "best_0.95.safetensors").write_text("new")
        return {}

    monkeypatch.setattr(cal, "finetune", finetune)
    monkeypatch.setattr(cal, "evaluate", lambda model, *a, **k: {"cer": calls["cer"][Path(model).read_text()]})
    monkeypatch.setattr(cal, "ensure_split", lambda m, pages, n_test: m["split"])
    monkeypatch.setattr(cal, "build_sets", lambda *a: ([Path("a.xml")], [Path("t.xml")], 50, 10))
    now = lambda: reading.current(lib / "manuscripts", lib / "models", "new",  # noqa: E731
                                  json.loads((d / "manuscript.json").read_text(encoding="utf-8")), *BASE)
    calls["cer"] = {"rafael": 0.10, "new": 0.12}
    m = cal.calibrate(d, BASE[0], current=now())
    assert calls["start"] == "rafael" and m["trained_from"] == m["compared_with"] == "rafael:v1"
    assert not m["promoted"] and now()[1] == "rafael:v1"          # worse: the writer's model goes on reading
    calls["cer"]["new"] = 0.08
    m = cal.calibrate(d, BASE[0], current=now())
    assert m["promoted"] and now()[1] == "v2"
    assert "reading_model" not in json.loads((d / "manuscript.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ the HTTP API ------
from test_api_smoke import _seed, client  # noqa: E402,F401 - the API on a temporary folder


@pytest.fixture
def api(client, monkeypatch):  # noqa: F811
    import modal_app as m

    asked = []
    monkeypatch.setattr(m, "recognize", SimpleNamespace(spawn=lambda s, n, model: asked.append((s, n, model)) or SimpleNamespace(object_id=f"fc-{n}")))
    _ms(client.data, "rafael", "v1", name="חידושים דינים", writer=R, training_permission="owner")
    _ms(client.data, "private", "v1", name="פרטי", writer="משה", training_permission="none")
    client.asked = asked
    return client


def _guess(c, slug, n, writer):
    f = c.data / "cache" / "writer-guess" / slug / f"{n:04d}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"key": "k", "guess": _g(writer)}, ensure_ascii=False), encoding="utf-8")


def test_api_offer_accept_and_what_the_site_then_says(api):
    slug = _seed(api)   # page 1 has an approved line
    url = f"/v1/manuscripts/{slug}/reading-model"
    from test_api_smoke import _jpeg
    for n in (2, 3):
        assert api.put(f"/v1/manuscripts/{slug}/pages/{n}/image", content=_jpeg()).status_code == 200
    assert api.get(url).json()["offer"] is None
    for n in (1, 2, 3):
        _guess(api, slug, n, R)
    got = api.get(url).json()
    assert got["offer"]["value"] == "ms:rafael" and got["reading"]["kind"] == "base" and "options" not in got
    assert got["reread"]["pages"] == 2 and 0 < got["reread"]["usd"] < 0.05     # the cost, before anything runs
    r = api.put(url, json={"choice": "ms:rafael", "reread": True, "offered": True}).json()
    assert r["pages"] == [2, 3] and api.asked == [(slug, 2, "active"), (slug, 3, "active")]   # page 1 has work in it
    assert r["reading"]["label"] == "rafael:v1"
    assert api.get(url).json()["offer"] is None
    assert api.get(f"/v1/manuscripts/{slug}").json()["reading"]["name"] == "חידושים דינים"
    assert api.get(f"/v1/manuscripts/{slug}/training").json()["reading"]["label"] == "rafael:v1"
    rows = {x["slug"]: x for x in api.get("/v1/manuscripts").json()}
    assert rows[slug]["reading"]["label"] == "rafael:v1" and "reading" not in rows["rafael"]
    # Back to automatic, without reading anything again.
    r = api.put(url, json={"choice": None}).json()
    assert r["pages"] == [] and r["reading"]["choice"] is None and len(api.asked) == 2


def test_api_decline_and_refusals(api):
    slug = _seed(api)
    url = f"/v1/manuscripts/{slug}/reading-model"
    _guess(api, slug, 1, R)
    assert api.get(url).json()["offer"]
    assert api.put(url, json={"decline": R}).status_code == 200
    assert api.get(url).json()["offer"] is None and not api.asked
    assert api.put(url, json={"choice": "ms:private"}).status_code == 403
    assert api.put(url, json={"choice": "ms:nothing"}).status_code == 404
    assert api.put(url, json={"choice": "v3"}).status_code == 422
    assert api.put(url, json={}).status_code == 422
    o = api.get(url + "?options=true").json()
    assert {x["slug"]: x["allowed"] for x in o["options"]} == {"rafael": True, "private": False}
    assert o["automatic"]["kind"] == "base"


def test_api_new_manuscript_with_a_picked_model(api):
    assert [x["slug"] for x in api.get("/v1/reading-models").json()["options"]] == ["rafael", "private"]
    before = len(api.get("/v1/manuscripts").json())
    assert api.post("/v1/manuscripts", json={"name": "א", "reading_model": "ms:private"}).status_code == 403
    assert len(api.get("/v1/manuscripts").json()) == before     # nothing half made
    slug = api.post("/v1/manuscripts", json={"name": "ב", "reading_model": "ms:rafael"}).json()["slug"]
    assert api.get(f"/v1/manuscripts/{slug}").json()["reading"]["label"] == "rafael:v1"


def test_a_page_read_with_the_model_before_the_pick_is_read_again(api, monkeypatch):
    import modal_app as m

    slug = _seed(api)
    monkeypatch.setattr(m, "_active_weights", lambda s: (Path("/w"), "rafael:v1"))
    monkeypatch.setattr(m, "_page_is_untouched", lambda p: True)
    m._read_again_if_model_changed(slug, 1, "rafael:v1")
    assert not api.asked
    m._read_again_if_model_changed(slug, 1, "general:v6")
    assert api.asked == [(slug, 1, "active")]
    monkeypatch.setattr(m, "_page_is_untouched", lambda p: False)
    m._read_again_if_model_changed(slug, 1, "general:v6")
    assert len(api.asked) == 1
