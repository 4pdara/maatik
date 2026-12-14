"""Moroccan Hebrew manuscripts from the National Library of Israel (the owner, 14.12.2026):
10 written pages from each of 50 manuscripts, original colour scans, only items whose terms
allow use for any purpose. Runs in GitHub Actions (the library refuses the Claude cloud), with
the key in NLI_API_KEY. Steps:

  probe, probe2   what the search API answers and how the scans are reached (structure only)
  run             collect, check rights and colour, choose 10 written pages, upload. Resumes from
                  docs/nli_moroccan.json (every manuscript looked at: taken, or left out and why).
                  Uploading does not read the pages (PUT /image only stores them), so this costs
                  almost nothing on Modal; reading is a separate decision.

Nothing here approves text or trains on the engine's reading (CLAUDE.md rules 3-4)."""
from __future__ import annotations

import json
import os
import sys
import urllib.parse

import requests

API = "https://api.nli.org.il/openlibrary/search"
UA = {"User-Agent": "maatik-research/0.1 (Hebrew manuscript transcription research)"}


def key() -> str:
    k = os.environ.get("NLI_API_KEY", "").strip()
    if not k:
        sys.exit("NLI_API_KEY is not set")
    return k


def search(query: str, page: int = 1, size: int = 20, **extra) -> list | dict:
    params = {"api_key": key(), "query": query, "output_format": "json", "result_page": page, "bulksize": size, **extra}
    r = requests.get(API, params=params, headers=UA, timeout=60)
    print("search", r.status_code, r.headers.get("content-type"), len(r.content), "bytes", file=sys.stderr)
    r.raise_for_status()
    return r.json()


def short(v, n=300):
    s = json.dumps(v, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "…"


def probe() -> None:
    tries = [
        ("any,contains,מרוקו", {"material_type": "manuscripts"}),
        ("any,contains,morocco", {"material_type": "manuscripts", "availability_type": "online_and_api_access"}),
        ("subject,contains,Morocco", {"material_type": "manuscripts", "availability_type": "online_and_api_access"}),
    ]
    first = None
    for q, extra in tries:
        try:
            res = search(q, size=5, **extra)
        except Exception as e:  # noqa: BLE001
            print("FAIL", q, extra, str(e)[:300]); continue
        recs = res if isinstance(res, list) else res.get("records") or res.get("results") or res
        print(f"\n### {q} {extra}: type={type(res).__name__} n={len(recs) if hasattr(recs, '__len__') else '?'}")
        if isinstance(res, dict):
            print("top keys:", list(res)[:30])
        if isinstance(recs, list) and recs:
            first = first or recs[0]
            for k, v in recs[0].items():
                print(" ", k, "=", short(v))
    if not first:
        return
    # How are scans reached? Print every value that looks like a link, then try the IIIF ones.
    links = set()
    for v in first.values():
        for item in (v if isinstance(v, list) else [v]):
            s = json.dumps(item, ensure_ascii=False)
            for tok in s.replace('"', " ").split():
                if tok.startswith("http"):
                    links.add(tok.rstrip(",}]"))
    print("\n### links in the first record")
    for l in sorted(links):
        print(" ", l)
    for l in sorted(links):
        if "iiif" in l.lower() or "manifest" in l.lower() or "thumbnail" in l.lower():
            for u in (l, l + ("&" if "?" in l else "?") + "api_key=" + key()):
                try:
                    r = requests.get(u, headers=UA, timeout=60)
                    shown = u.replace(key(), "KEY")
                    print("GET", shown, r.status_code, r.headers.get("content-type"), len(r.content))
                    if "json" in (r.headers.get("content-type") or ""):
                        print("   ", short(r.json(), 1200))
                except Exception as e:  # noqa: BLE001
                    print("GET fail", str(e)[:200])


def val(rec: dict, field: str) -> list[str]:
    out = []
    for x in rec.get("http://purl.org/dc/elements/1.1/" + field, []) or []:
        out.append(x.get("@value") or x.get("@id") or "")
    return out


def marc(recid: str) -> str:
    r = requests.get(f"https://iiif.nli.org.il/IIIFv21/marc/bib/{recid}", headers=UA, timeout=60)
    r.raise_for_status()
    return r.text


def probe2() -> None:
    """Which records are manuscripts proper, where the rights are, and whether the manifest opens."""
    from collections import Counter
    import re
    seen, kinds, ids = 0, Counter(), Counter()
    sample = []
    for q in ("any,contains,מרוקו", "subject,contains,מרוקו", "any,contains,Morocco"):
        for page in (1, 2):
            try:
                recs = search(q, page=page, size=50, material_type="manuscripts", availability_type="online_and_api_access")
            except Exception as e:  # noqa: BLE001
                print("FAIL", q, page, str(e)[:200]); continue
            for r in recs:
                seen += 1
                kinds[tuple(val(r, "type"))] += 1
                ids[r.get("@id", "").split("/")[4] if r.get("@id", "").count("/") > 4 else "?"] += 1
                if "/manuscripts/" in r.get("@id", "") and len(sample) < 4:
                    sample.append(r)
    print("records", seen, "types", kinds.most_common(10), "paths", ids.most_common(10))
    for r in sample:
        rid = val(r, "recordid")[0]
        print("\n=== ", r.get("@id"), val(r, "title")[:1], val(r, "language"), val(r, "date"), val(r, "rights"), val(r, "accessRights"))
        try:
            m = marc(rid)
            for tag in ("540", "506", "542", "500", "651", "650", "260", "264", "245", "300", "533", "852"):
                for f in re.findall(rf'<datafield tag="{tag}"[^>]*>(.*?)</datafield>', m, re.S):
                    sub = " | ".join(re.sub(r"<[^>]+>", "", x).strip() for x in re.findall(r"<subfield[^>]*>.*?</subfield>", f, re.S))
                    print(f"  {tag}: {sub[:240]}")
        except Exception as e:  # noqa: BLE001
            print("  marc fail", str(e)[:200])
        for rel in val(r, "relation"):
            if "manifest" in rel:
                for u in (rel, rel + "?api_key=" + key()):
                    try:
                        g = requests.get(u, headers=UA, timeout=60)
                        print("  manifest", g.status_code, g.headers.get("content-type"), len(g.content))
                        if g.ok and "json" in (g.headers.get("content-type") or ""):
                            j = g.json()
                            seq = (j.get("sequences") or [{}])[0].get("canvases", [])
                            print("   canvases", len(seq), "label", short(j.get("label"), 120), "license", short(j.get("license"), 200), "attribution", short(j.get("attribution"), 200))
                            print("   metadata", short(j.get("metadata"), 900))
                            if seq:
                                c = seq[0]; img = c.get("images", [{}])[0].get("resource", {})
                                print("   canvas0", c.get("width"), c.get("height"), short(img, 400))
                            break
                    except Exception as e:  # noqa: BLE001
                        print("  manifest fail", str(e)[:200])
        for d in val(r, "download")[:1]:
            g = requests.head(d, headers=UA, timeout=60, allow_redirects=True)
            print("  download HEAD", g.status_code, g.headers.get("content-type"), g.headers.get("content-length"))


# ---------------------------------------------------------------- the run (resumable) ---------
import io
import re
import time
from pathlib import Path

LEDGER = Path(__file__).resolve().parents[2] / "docs" / "nli_moroccan.json"
REPORT = LEDGER.with_suffix(".md")
WANT = int(os.environ.get("NLI_WANT", "50"))
PAGES = 10
FREE = ("public-domain-free-use",)
MOROCCO = ["מרוקו", "Morocco", "Maroc", "פאס", "Fez", "Fès", "מכנאס", "Meknes", "מראכש", "Marrakesh", "Marrakech",
           "תיטואן", "תטואן", "Tetouan", "Tétouan", "מוגדור", "Mogador", "Essaouira", "צפרו", "Sefrou", "רבאט", "Rabat",
           "סלא", "Salé", "טנג'יר", "Tangier", "קזבלנקה", "Casablanca", "דבדו", "Debdou", "תארודנט", "Taroudant",
           "דמנאת", "Demnat", "אגדיר", "Agadir", "תאפילאלת", "Tafilalet", "ספי", "Safi", "אזמור", "Azemmour", "וואזאן", "Ouezzane"]
QUERIES = ["any,contains,מרוקו", "any,contains,Morocco", "subject,contains,Morocco"] + \
          [f"any,contains,{c}" for c in ("פאס", "מכנאס", "מראכש", "תיטואן", "מוגדור", "צפרו", "רבאט", "סלא", "דבדו", "תארודנט", "טנגייר", "Fez", "Meknes", "Marrakesh", "Tetouan", "Mogador", "Sefrou",
                                                    "Maroc", "Marrakech", "Fès", "Rabat", "Salé", "Safi", "Tangier", "Debdou", "Tafilalet",
                                                    "Casablanca", "Essaouira", "Taroudant", "רבאט", "טנג'יר", "קזבלנקה", "תאפילאלת", "דמנאת", "אזמור", "וואזאן")]
SKIP_LABEL = re.compile(r"cover|spine|binding|edge|fly|paste|ruler|color|colour|chart|blank|description|label|note|slip|כריכה|שדרה|ריק|תיאור", re.I)


def load_ledger() -> dict:
    if LEDGER.exists():
        return json.loads(LEDGER.read_text(encoding="utf-8"))
    return {"seen_queries": {}, "items": {}}


def save_ledger(led: dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(led, ensure_ascii=False, indent=1), encoding="utf-8")
    taken = [i for i in led["items"].values() if i["status"] in ("taken", "uploaded")]
    left = [i for i in led["items"].values() if i["status"] == "left"]
    lines = ["# כתבי יד מרוקאים מהספרייה הלאומית", "",
             "נוצר אוטומטית על ידי engine/scripts/nli_moroccan.py. כל כתב יד שנבדק: נלקח, או לא נלקח ולמה.", "",
             f"נלקחו: {len(taken)}. לא נלקחו: {len(left)}.", "", "## נלקחו", "",
             "| כתב יד | מזהה | רישיון | עמודים שנבחרו | באתר |", "|---|---|---|---|---|"]
    for i in taken:
        lines.append(f"| {i['title'][:60]} | {i['recordid']} | {i.get('license','').split('/')[-1]} | {', '.join(i.get('labels', [])[:10])} | {i.get('slug','')} |")
    lines += ["", "## לא נלקחו", "", "| כתב יד | מזהה | סיבה |", "|---|---|---|"]
    for i in left:
        lines.append(f"| {i['title'][:60]} | {i['recordid']} | {i['why']} |")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def get(url: str, **kw) -> requests.Response:
    for attempt in range(4):
        try:
            r = requests.get(url, headers=UA, timeout=120, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(str(r.status_code))
            time.sleep(0.4)
            return r
        except Exception:  # noqa: BLE001
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("unreachable")


def image(service: str, size: str):
    from PIL import Image
    r = get(f"{service}/full/{size}/0/default.jpg")
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content)).convert("RGB"), r.content


def colour(img) -> float:
    """How far from grey the scan is (a microfilm or grey scan is about 0; paper is warm)."""
    import numpy as np
    a = np.asarray(img).astype(int)
    return float((abs(a[..., 0] - a[..., 1]) + abs(a[..., 1] - a[..., 2])).mean())


def ink(img) -> float:
    """The share of dark strokes on the page's middle (writing), ignoring the margins."""
    import numpy as np
    g = np.asarray(img.convert("L")).astype(int)
    h, w = g.shape
    mid = g[int(h * .1):int(h * .9), int(w * .1):int(w * .9)]
    med = np.median(mid)
    return float((mid < med - 45).mean())


def candidates(led: dict):
    for q in QUERIES:
        start = led["seen_queries"].get(q, 0)
        for page in range(start + 1, 41):
            try:
                recs = search(q, page=page, size=100, material_type="manuscripts", availability_type="online_and_api_access")
            except Exception as e:  # noqa: BLE001
                print("search fail", q, page, str(e)[:120]); break
            if not recs:
                break
            for r in recs:
                if "/manuscripts/" in r.get("@id", "") and "heb" in ";".join(val(r, "language")):
                    yield r
            led["seen_queries"][q] = page
            if len(recs) < 100:
                break


def check(r: dict) -> dict:
    """Rights, Moroccan, colour and enough written pages; the item's ledger entry."""
    rid = val(r, "recordid")[0]
    item = {"recordid": rid, "title": (val(r, "title") or ["?"])[0], "url": r.get("@id")}
    man = next((x for x in val(r, "relation") if "manifest" in x), None)
    if not man:
        return {**item, "status": "left", "why": "אין סריקה (manifest)"}
    g = get(man)
    if not g.ok:
        return {**item, "status": "left", "why": f"manifest {g.status_code}"}
    j = g.json()
    lic = " ".join(j.get("license") if isinstance(j.get("license"), list) else [j.get("license") or ""])
    item.update(license=lic, attribution=" ".join(j.get("attribution") or []) if isinstance(j.get("attribution"), list) else (j.get("attribution") or ""))
    if not any(f in lic for f in FREE):
        return {**item, "status": "left", "why": f"רישיון לא חופשי: {lic.split('/')[-1] or 'לא צוין'}"}
    meta = json.dumps(j.get("metadata"), ensure_ascii=False) + item["title"]
    if not any(m in meta for m in MOROCCO):
        return {**item, "status": "left", "why": "לא מזוהה כמרוקאי במטא-דאטה"}
    # Only later authorities, 1700 on (CLAUDE.md: the Middle Ages are out of scope).
    try:
        yr, ytext = year_of(marc(rid))
    except Exception:  # noqa: BLE001
        yr, ytext = None, ""
    item["year"] = yr
    if yr is not None and yr < 1700:
        return {**item, "status": "left", "why": f"לפני 1700 ({ytext or yr})"}
    canv = (j.get("sequences") or [{}])[0].get("canvases", [])
    pages = [(c.get("label") or "", c["images"][0]["resource"]["service"]["@id"]) for c in canv
             if c.get("images") and not SKIP_LABEL.search(str(c.get("label") or ""))]
    if len(pages) < PAGES:
        return {**item, "status": "left", "why": f"רק {len(pages)} עמודים (צריך {PAGES})"}
    # Colour: three pages across the manuscript.
    cols = []
    for k in (len(pages) // 4, len(pages) // 2, 3 * len(pages) // 4):
        cols.append(colour(image(pages[k][1], "200,")[0]))
    if sorted(cols)[1] < 6:
        return {**item, "status": "left", "why": f"לא צילום צבעוני (גוון {sorted(cols)[1]:.1f})"}
    # Written pages: look at up to 40 spread across, keep those with writing, choose 10 spread out.
    step = max(1, len(pages) // 40)
    looked = []
    for idx in range(0, len(pages), step):
        f = ink(image(pages[idx][1], "300,")[0])
        looked.append((idx, f))
    written = [i for i, f in looked if 0.012 <= f <= 0.30]
    if len(written) < PAGES:
        return {**item, "status": "left", "why": f"רק {len(written)} עמודים עם כתב מתוך {len(looked)} שנבדקו"}
    pick = [written[round(k * (len(written) - 1) / (PAGES - 1))] for k in range(PAGES)]
    return {**item, "status": "taken", "pages": [pages[i][1] for i in pick], "labels": [str(pages[i][0]) for i in pick],
            "canvases": len(canv)}


def engine():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from engine_client import session
    s, base = session()
    s.headers["x-maatik-user"] = os.environ.get("MAATIK_ADMIN_USER", "uri")
    return s, base


def upload(item: dict) -> None:
    from PIL import Image
    s, base = engine()
    if not item.get("slug"):
        r = s.post(f"{base}/v1/manuscripts", json={"name": item["title"].rstrip(".")[:190],
                                                    "source": f"הספרייה הלאומית, {item['recordid']} · {item.get('attribution','')}"[:500]}, timeout=120)
        r.raise_for_status()
        item["slug"] = r.json()["slug"]
        meta = {"script_type": "moroccan", "training_permission": "public"}
        try:
            w = writer_from_marc(marc(item["recordid"]))
            item["writer"] = {k: w[k] for k in ("writer", "sure", "why", "author")}
            if w["sure"]:
                meta["writer"] = w["writer"]
        except Exception as e:  # noqa: BLE001
            print("writer lookup failed", item["recordid"], str(e)[:120])
        m = s.put(f"{base}/v1/manuscripts/{item['slug']}/meta", json=meta, timeout=120)
        print("meta", m.status_code, m.text[:200])
    done = set(item.get("uploaded", []))
    for n, service in enumerate(item["pages"], start=1):
        if n in done:
            continue
        _, raw = image(service, "!4000,4000")
        if not raw.startswith(b"\xff\xd8"):
            buf = io.BytesIO(); Image.open(io.BytesIO(raw)).convert("RGB").save(buf, "JPEG", quality=92); raw = buf.getvalue()
        r = s.put(f"{base}/v1/manuscripts/{item['slug']}/pages/{n}/image", data=raw, headers={"Content-Type": "image/jpeg"}, timeout=300)
        if r.status_code not in (200, 409):
            raise RuntimeError(f"upload {item['slug']} p{n}: {r.status_code} {r.text[:200]}")
        done.add(n)
        item["uploaded"] = sorted(done)
    item["status"] = "uploaded"


def run() -> None:
    led = load_ledger()
    deadline = time.time() + float(os.environ.get("NLI_SECONDS", "19800"))
    try:
        # Items taken before the date check (14.12.2026): look up their year once.
        for item in led["items"].values():
            if item["status"] in ("taken", "uploaded") and "year" not in item:
                try:
                    item["year"], ytext = year_of(marc(item["recordid"]))
                except Exception:  # noqa: BLE001
                    item["year"], ytext = None, ""
                if item["year"] is not None and item["year"] < 1700:
                    item["status"], item["why"] = "left", f"לפני 1700 ({ytext or item['year']}); הועלה לפני הבדיקה ({item.get('slug')}), לבעל השירות: למחוק מהאתר"
                    print("pre-1700", item["recordid"], item.get("slug"), ytext)
        save_ledger(led)
        # First finish uploads that were cut off.
        for item in led["items"].values():
            if item["status"] == "taken" and time.time() < deadline:
                upload(item); save_ledger(led)
        taken = sum(i["status"] in ("taken", "uploaded") for i in led["items"].values())
        for r in candidates(led):
            if taken >= WANT or time.time() > deadline:
                break
            rid = val(r, "recordid")[0]
            if rid in led["items"]:
                continue
            try:
                item = check(r)
            except Exception as e:  # noqa: BLE001
                item = {"recordid": rid, "title": (val(r, "title") or ["?"])[0], "status": "left", "why": f"שגיאה בבדיקה: {str(e)[:80]}"}
            led["items"][rid] = item
            print(item["status"], rid, item["title"][:50], item.get("why", ""))
            if item["status"] == "taken":
                upload(item)
                taken += 1
            save_ledger(led)
    finally:
        save_ledger(led)
        t = sum(i["status"] == "uploaded" for i in led["items"].values())
        print(f"uploaded {t} of {WANT}; looked at {len(led['items'])}")


# ---------------------------------------------------------------- writers ---------------------
SCRIBE = re.compile(r"מעתיק|סופר|כותב|scribe|copyist|copier|\bscr\b", re.I)
AUTOGRAPH = re.compile(r"אוטוגרף|autograph|holograph|בכתב יד המחבר|בכתב ידו|בכתיבת ידו|כתב יד המחבר|in the author'?s hand", re.I)


def marc_fields(xml: str) -> list[tuple[str, dict]]:
    out = []
    for tag, body in re.findall(r'<datafield[^>]*\btag="(\d{3})"[^>]*>(.*?)</datafield>', xml, re.S):
        subs = {}
        for code, v in re.findall(r'<subfield code="(.)">(.*?)</subfield>', body, re.S):
            subs.setdefault(code, []).append(re.sub(r"\s+", " ", v).strip())
        out.append((tag, subs))
    return out


def name_of(subs: dict) -> str:
    n = " ".join(subs.get("a", [])).strip(" ,.")
    n = re.sub(r"\(\(.*?\)\)", "", n).strip(" ,.")
    if "," in n:                       # "בירדוגו, יוסף" -> "יוסף בירדוגו"
        last, first = [x.strip() for x in n.split(",", 1)]
        n = f"{first} {last}".strip()
    d = " ".join(subs.get("d", [])).strip(" ,.")
    return f"{n} ({d})" if d else n


def year_of(xml: str) -> tuple[int | None, str]:
    """The earliest year the catalog gives (008 positions 7-10, "14uu" -> 1400), and its text."""
    m = re.search(r'<controlfield tag="008">(.{40})', xml)
    c260 = next((" ".join(s.get("c", [])) for t, s in marc_fields(xml) if t in ("260", "264") and s.get("c")), "")
    if m:
        d = m.group(1)[7:11]
        if re.fullmatch(r"[0-9u]{4}", d) and d[:2].isdigit():
            return int(d.replace("u", "0")), c260 or d
    return None, c260


def writer_from_marc(xml: str) -> dict:
    """What the catalog says about the hand: a scribe named as such, or an autograph by the
    author. 'sure' only for those two; anything else is for the owner to decide."""
    f = marc_fields(xml)
    author = next((name_of(s) for t, s in f if t == "100"), None)
    people = []
    for t, s in f:
        if t in ("100", "700"):
            role = " ".join(s.get("e", []) + s.get("4", []) + re.findall(r"\(\((.*?)\)\)", " ".join(s.get("a", []))))
            people.append({"name": name_of(s), "role": role, "tag": t})
    notes = [" ".join(s.get("a", [])) for t, s in f if t in ("500", "561", "590", "245")]
    scribes = [p["name"] for p in people if SCRIBE.search(p["role"])]
    autograph = next((n for n in notes if AUTOGRAPH.search(n)), None)
    if len(scribes) == 1:
        return {"writer": scribes[0], "sure": True, "why": "מעתיק/סופר בקטלוג", "author": author, "people": people, "notes": notes[:4]}
    if autograph and author:
        return {"writer": author, "sure": True, "why": f"אוטוגרף: {autograph[:80]}", "author": author, "people": people, "notes": notes[:4]}
    why = "כמה מעתיקים" if len(scribes) > 1 else "הקטלוג לא אומר מי כתב"
    return {"writer": None, "sure": False, "why": why, "author": author, "people": people, "notes": notes[:4], "scribes": scribes}


def writers() -> None:
    """For every manuscript on the site that came from the library: who wrote it, from its
    catalog record. Sure ones are written into the site (only where the writer is still empty);
    the rest go to docs/nli_writers.md for the owner."""
    s, base = engine()
    rows = []
    for m in s.get(f"{base}/v1/manuscripts", timeout=120).json():
        d = s.get(f"{base}/v1/manuscripts/{m['slug']}", timeout=120).json()
        rid = re.search(r"\b(99\d{10,}5171)\b", d.get("source") or "")
        if not rid:
            rows.append({"slug": m["slug"], "name": d.get("name"), "recordid": None, "writer": d.get("writer"), "sure": False,
                         "why": "לא מהספרייה הלאומית (אין מזהה)" if not d.get("writer") else "כבר מולא באתר"})
            continue
        xml = marc(rid.group(1))
        w = writer_from_marc(xml)
        yr, ytext = year_of(xml)
        row = {"slug": m["slug"], "name": d.get("name"), "recordid": rid.group(1), **w}
        if yr is not None and yr < 1700:
            row["why"] = f"לפני 1700 ({ytext or yr}): מחוץ לתחום, לא למלא " + row["why"]
            row["sure"] = False
        if row["sure"] and not d.get("writer"):
            r = s.put(f"{base}/v1/manuscripts/{m['slug']}/meta", json={"writer": w["writer"]}, timeout=120)
            row["set"] = r.status_code
        elif d.get("writer"):
            row["why"] += f" (באתר כבר: {d['writer']})"
        rows.append(row)
        time.sleep(0.4)
    out = ["# הכותבים של כתבי היד (מהקטלוג של הספרייה הלאומית)", "",
           "נוצר אוטומטית על ידי engine/scripts/nli_moroccan.py writers. \"בטוח\" ומולא באתר: מעתיק או סופר שהקטלוג קורא לו כך, או כתב יד שהקטלוג אומר שהוא בכתב יד המחבר. השאר: לבעל השירות.", "",
           "| כתב יד | באתר | מזהה | כותב | בטוח | למה | מחבר בקטלוג | אנשים בקטלוג |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        ppl = "; ".join(f"{p['name']} ({p['role']})" if p.get("role") else p["name"] for p in r.get("people", []))[:200]
        out.append(f"| {r.get('name') or ''} | {r['slug']} | {r.get('recordid') or ''} | {r.get('writer') or ''} | {'כן' if r.get('sure') else 'לא'} | {r['why']} | {r.get('author') or ''} | {ppl} |")
    (LEDGER.parent / "nli_writers.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    {"probe": probe, "probe2": probe2, "run": run, "writers": writers, "marcraw": lambda: print(marc(os.environ.get("NLI_RID", "990001219350205171"))[:6000])}[sys.argv[1] if len(sys.argv) > 1 else "probe"]()
