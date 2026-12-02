"""Read-only: how long the deployed engine API takes to answer the requests a page of the
site makes. Prints only timings and sizes. Needs MODAL_TOKEN_SECRET (the API token is
derived from it, as in maatik_engine/auth.py)."""

import json
import os
import sys
import time
import urllib.request

from maatik_engine.auth import derive_api_token

BASE = "https://pdara--maatik-engine-api.us-east.modal.run"
TOKEN = derive_api_token(os.environ["MODAL_TOKEN_SECRET"])
SLUG = sys.argv[1] if len(sys.argv) > 1 else "toledano-rh"
PAGE = int(sys.argv[2]) if len(sys.argv) > 2 else 1


def get(path: str) -> tuple[float, int, int]:
    req = urllib.request.Request(BASE + path, headers={"Authorization": f"Bearer {TOKEN}"})
    t = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            body = r.read()
            code = r.status
    except urllib.error.HTTPError as e:
        body, code = e.read(), e.code
    return round((time.monotonic() - t) * 1000), code, len(body)


paths = ["/v1/health", "/v1/manuscripts", f"/v1/manuscripts/{SLUG}", f"/v1/manuscripts/{SLUG}/pages",
         f"/v1/manuscripts/{SLUG}/transcription", f"/v1/manuscripts/{SLUG}/models",
         f"/v1/manuscripts/{SLUG}/doubt-stats", f"/v1/manuscripts/{SLUG}/pages/{PAGE}",
         f"/v1/manuscripts/{SLUG}/pages/{PAGE}/thumb", f"/v1/manuscripts/{SLUG}/pages/{PAGE}/image",
         f"/v1/manuscripts/{SLUG}/pages/{PAGE}/image?v={PAGE:04d}.jpg"]
out = {}
for rnd in range(3):
    for p in paths:
        ms, code, size = get(p)
        out.setdefault(p.replace(SLUG, "<ms>"), []).append([ms, code, size])
# The website (Next.js on Modal): its login page needs no session. The first request may
# include starting the container if it was idle.
WEB = "https://pdara--maatik-web.us-east.modal.run"
for rnd in range(3):
    t = time.monotonic()
    try:
        with urllib.request.urlopen(WEB + "/login", timeout=120) as r:
            r.read(); code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    out.setdefault("WEB /login", []).append([round((time.monotonic() - t) * 1000), code, 0])
print("PROBE " + json.dumps(out))
