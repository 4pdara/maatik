"""Read-only: how long the deployed site and engine take to answer what each screen asks for.
Prints only timings, sizes and counts (the logs are public): no manuscript names or addresses.
Needs MODAL_TOKEN_SECRET (the API token is derived from it, as in maatik_engine/auth.py)."""

import json
import os
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from maatik_engine.auth import derive_api_token

BASE = "https://pdara--maatik-engine-api.us-east.modal.run"
WEB = "https://pdara--maatik-web.us-east.modal.run"
TOKEN = derive_api_token(os.environ["MODAL_TOKEN_SECRET"])


def get(path: str, base: str = BASE, timeout: float = 60) -> tuple[int, int, bytes]:
    headers = {"Authorization": f"Bearer {TOKEN}"} if base == BASE else {}
    t = time.monotonic()
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, headers=headers), timeout=timeout) as r:
            body, code = r.read(), r.status
    except urllib.error.HTTPError as e:
        body, code = e.read(), e.code
    except OSError:  # no answer in time
        body, code = b"", 0
    return round((time.monotonic() - t) * 1000), code, body


def show(name: str, **values) -> None:
    print("PROBE " + json.dumps({"what": name, **values}), flush=True)


def together(name: str, paths: list[str]) -> None:
    """All at once, as the site or the browser asks: when the last answer came."""
    t = time.monotonic()
    with ThreadPoolExecutor(max(1, len(paths))) as pool:
        got = list(pool.map(get, paths))
    show(name, requests=len(paths), all_done_ms=round((time.monotonic() - t) * 1000),
         first_ms=min(g[0] for g in got), kb=round(sum(len(g[2]) for g in got) / 1000),
         not_ok=sum(g[1] != 200 for g in got))


ms, code, _ = get("/login", WEB)
show("site, first request (may wake the site and the engine)", ms=ms, code=code)
show("site, login page, running", ms=[get("/login", WEB)[0] for _ in range(5)])
show("engine, health", ms=[get("/v1/health")[0] for _ in range(5)])

rows = [r for r in json.loads(get("/v1/manuscripts")[2]) if not r["slug"].startswith("synthetic-")]
show("library", manuscripts=len(rows), pages=sum(r["pages"] for r in rows))
show("engine, list of manuscripts", ms=[get("/v1/manuscripts")[0] for _ in range(3)])

# The largest manuscript: its screen, then the editor.
s = max(rows, key=lambda r: r["pages"])["slug"]
pages = json.loads(get(f"/v1/manuscripts/{s}/pages")[2])
show("largest manuscript", pages=len(pages))
for part in ["", "/pages", "/transcription", "/models", "/doubt-stats"]:
    show(f"largest manuscript {part or '/'}", ms=[get(f"/v1/manuscripts/{s}{part}")[0] for _ in range(3)])
n = next(p["page"] for p in pages if p["recognized"])
for part in ["", "/thumb", "/image"]:
    got = [get(f"/v1/manuscripts/{s}/pages/{n}{part}") for _ in range(3)]
    show(f"one page {part or '(text)'}", ms=[g[0] for g in got], kb=round(len(got[0][2]) / 1000))
together("24 thumbnails at once", [f"/v1/manuscripts/{s}/pages/{p['page']}/thumb" for p in pages[:24]])
together("editor: text, scan and page list at once",
         [f"/v1/manuscripts/{s}/pages", f"/v1/manuscripts/{s}/pages/{n}", f"/v1/manuscripts/{s}/pages/{n}/image"])

# What the home page asks for (web/src/app/page.tsx): every manuscript's pages. First one after
# another, for at most 80 seconds, then all at once, exactly one visit to the home page.
t0, alone = time.monotonic(), []
for r in rows:
    if time.monotonic() - t0 > 80:
        break
    alone.append((get(f"/v1/manuscripts/{r['slug']}/pages")[0], r["pages"]))
show("pages of one manuscript, one after another", asked=len(alone), of=len(rows), pages=sum(p for _, p in alone),
     total_ms=sum(ms for ms, _ in alone), median_ms=round(statistics.median(ms for ms, _ in alone)),
     ms_and_pages=alone)
t = time.monotonic()
with ThreadPoolExecutor(len(rows)) as pool:
    got = list(pool.map(lambda r: get(f"/v1/manuscripts/{r['slug']}/pages", timeout=280), rows))
show("home page, all at once", requests=len(rows), all_done_ms=round((time.monotonic() - t) * 1000),
     not_ok=sum(g[1] != 200 for g in got), answered_at_ms=sorted(g[0] for g in got))
