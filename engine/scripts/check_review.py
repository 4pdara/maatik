"""A real AI review (the deployed review_page) on a few pages, and a check that the page itself
did not change: nothing goes in by itself (the owner, 15.12.2026). Prints numbers and ids only,
never text (the repo's run logs can be public). Costs ~$0.15 a page (Claude) plus a little Modal.

Pages: a list like "5,26", or "auto:N" for N pages with the most lines still waiting and no
review yet. The manuscript: its slug, or part of its name."""

import collections
import hashlib
import json
import re
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-check-review")
image = modal.Image.debian_slim(python_version="3.12").add_local_python_source("maatik_engine")
volume = modal.Volume.from_name("maatik-data")


def _find(text: str, frm: str) -> int:
    for m in re.finditer(re.escape(frm), text):
        a, b = m.start(), m.end()
        if (a == 0 or text[a - 1].isspace()) and (b == len(text) or text[b].isspace() or not text[b].isalpha()):
            return a
    return -1


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def look(ms: str, pages: str) -> dict:
    volume.reload()
    root = DATA / "manuscripts"
    slug = None
    for d in sorted(root.iterdir()):
        mf = d / "manuscript.json"
        name = (json.loads(mf.read_text(encoding="utf-8")).get("name") or "") if mf.exists() else ""
        if d.name == ms or (ms and ms in name):
            slug = d.name
            break
    if not slug:
        return {"error": "no such manuscript"}
    pdir, rdir = root / slug / "pages", root / slug / "reviews"
    if pages.startswith("auto:"):
        n, cand = int(pages[5:]), []
        for f in sorted(pdir.glob("[0-9][0-9][0-9][0-9].json")):
            p = int(f.stem)
            if (rdir / f.name).exists():
                continue
            pg = json.loads(f.read_text(encoding="utf-8"))
            waiting = sum(1 for l in pg["lines"] if isinstance(l, dict) and l.get("status") != "approved" and (l.get("text") or "").strip())
            cand.append((waiting, p))
        nums = [p for w, p in sorted(cand, reverse=True)[:n]]
    else:
        nums = [int(x) for x in pages.split(",") if x.strip()]
    return {"slug": slug, "pages": nums}


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def snapshot(slug: str, page: int) -> dict:
    volume.reload()
    pg = json.loads((DATA / "manuscripts" / slug / "pages" / f"{page:04d}.json").read_text(encoding="utf-8"))
    lines = [l for l in pg["lines"] if isinstance(l, dict)]
    blob = json.dumps([[l["id"], l.get("text"), l.get("status"), l.get("ai_fixes")] for l in lines], ensure_ascii=False)
    rv = DATA / "manuscripts" / slug / "reviews" / f"{page:04d}.json"
    review = json.loads(rv.read_text(encoding="utf-8")) if rv.exists() else None
    out = {"revision": pg["revision"], "hash": hashlib.sha256(blob.encode()).hexdigest()[:16], "lines": len(lines),
           "waiting": sum(1 for l in lines if l.get("status") != "approved")}
    if review:
        by_id = {l["id"]: l for l in lines}
        items = review.get("items") or []
        found = sum(1 for it in items if it["line_id"] in by_id and _find(by_id[it["line_id"]].get("text") or "", it["from"]) >= 0)
        out["review"] = {"at": review.get("at"), "items": len(items), "usd": review.get("usd"), "bands": review.get("bands"),
                         "errors": len(review.get("errors") or []),
                         "status": dict(collections.Counter(it["status"] for it in items)),
                         "mechanical": sum(1 for it in items if it.get("mechanical")),
                         "on_approved_lines": sum(1 for it in items if it.get("approved_line")),
                         "kinds": dict(collections.Counter(it["kind"] for it in items)),
                         "lines_with_items": len({it["line_id"] for it in items}),
                         "found_in_line_text": found}
    return out


@app.local_entrypoint()
def main(manuscript: str, pages: str = "auto:2"):
    pick = look.remote(manuscript, pages)
    print(json.dumps(pick))
    if "error" in pick:
        raise SystemExit(1)
    review_page = modal.Function.from_name("maatik-engine", "review_page")
    for p in pick["pages"]:
        before = snapshot.remote(pick["slug"], p)
        res = review_page.remote(pick["slug"], p, "בדיקה")
        after = snapshot.remote(pick["slug"], p)
        print(json.dumps({"page": p, "before": before, "after": after,
                          "page_unchanged": before["hash"] == after["hash"] and before["revision"] == after["revision"],
                          "error": bool(res.get("error")), "usd": res.get("usd"), "month_usd": res.get("month_usd"),
                          "cap_usd": res.get("cap_usd")}, ensure_ascii=False))
