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
for part in ["", "/thumb", "/image?size=read", "/image"]:
    got = [get(f"/v1/manuscripts/{s}/pages/{n}{part}") for _ in range(3)]
    show(f"one page {part or '(text)'}", ms=[g[0] for g in got], kb=round(len(got[0][2]) / 1000))
together("24 thumbnails at once", [f"/v1/manuscripts/{s}/pages/{p['page']}/thumb" for p in pages[:24]])
together("editor: text, scan and page list at once",
         [f"/v1/manuscripts/{s}/pages", f"/v1/manuscripts/{s}/pages/{n}", f"/v1/manuscripts/{s}/pages/{n}/image"])

# Opening a page in the editor as the browser does (web/src/components/Editor.tsx): the page's
# address first, then these together. When the text and the scan came, for pages not asked before.
def open_page(n: int, paths: dict[str, str]) -> None:
    t = time.monotonic()
    with ThreadPoolExecutor(len(paths)) as pool:
        jobs = {k: pool.submit(lambda p: (get(p, timeout=280), time.monotonic()), v) for k, v in paths.items()}
        done = {k: j.result() for k, j in jobs.items()}
    show("editor opens a page", came_ms={k: round((at - t) * 1000) for k, (_, at) in done.items()},
         codes=sorted({g[1] for g, _ in done.values()}))


recognised = [p["page"] for p in pages if p["recognized"]]
for n in recognised[-3:]:
    u = f"/v1/manuscripts/{s}"
    open_page(n, {"training": f"{u}/training", "review": f"{u}/pages/{n}/review", "text": f"{u}/pages/{n}",
                  "writer": f"{u}/pages/{n}/writer-guess", "scan": f"{u}/pages/{n}/image"})
for n in recognised[-6:-3]:  # the same without the writer guess
    u = f"/v1/manuscripts/{s}"
    open_page(n, {"training": f"{u}/training", "review": f"{u}/pages/{n}/review", "text": f"{u}/pages/{n}",
                  "scan": f"{u}/pages/{n}/image"})
show("largest manuscript /training", ms=[get(f"/v1/manuscripts/{s}/training")[0] for _ in range(3)])

# What the statistics, the models and the screens under "more" ask for.
for part in ["stats?days=30", "assistant/usage?days=30", "users", "invites", "dictionary"]:
    got = [get(f"/v1/{part}") for _ in range(4)]
    show(f"statistics, {part}", ms=[g[0] for g in got], codes=sorted({g[1] for g in got}))

# The two that read the whole library before 23.12.2026: last of all, and never twice when slow.
def once_or_more(name: str, path: str, times: int = 4) -> None:
    ms = []
    while len(ms) < times and (not ms or ms[-1] < 8000):
        ms.append(get(path, timeout=90)[0])
    show(name, ms=ms)


once_or_more("the models screen", "/v1/shared-models")
once_or_more("cost of marking doubtful words", f"/v1/manuscripts/{s}/doubt/estimate")

# What the home page asks for (web/src/app/(home)/page.tsx): one request. Right after an update some
# pages may still wait to be summed up: "ready" says how many manuscripts are.
for i in range(6):
    ms, code, body = get("/v1/manuscripts?progress=true", timeout=200)
    got = json.loads(body) if code == 200 else []
    ready = sum(r.get("progress") is not None for r in got)
    show(f"home page, visit {i + 1}", ms=ms, code=code, manuscripts=len(got), ready=ready, kb=round(len(body) / 1000))
    if i >= 2 and ready == len(got):
        break
# Every ready summary against what is counted from the manuscript's own list of pages.
mine = {r["slug"]: r["progress"] for r in got if r.get("progress")}
wrong, times = 0, []
for r in rows:
    ms, code, body = get(f"/v1/manuscripts/{r['slug']}/pages")
    times.append(ms)
    p, c = (json.loads(body) if code == 200 else None), mine.get(r["slug"])
    wrong += p is None or c is None or (c["lines"], c["approved"]) != (sum(x["lines"] for x in p), sum(x["approved"] for x in p))
show("pages of every manuscript, one after another", asked=len(rows), median_ms=round(statistics.median(times)), max_ms=max(times), differ=wrong)
