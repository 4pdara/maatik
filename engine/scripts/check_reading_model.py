"""Read-only: asks the deployed engine which model reads a few manuscripts and which could be picked
(maatik_engine/reading.py). A handful of GET requests, as opening a page does. Slugs and
versions only (the logs are public): no names, no page text. Needs MODAL_TOKEN_SECRET.
    python engine/scripts/check_reading_model.py SLUG [SLUG ...]"""

import json
import os
import sys
import time
import urllib.request

from maatik_engine.auth import derive_api_token

BASE = "https://pdara--maatik-engine-api.us-east.modal.run"
TOKEN = derive_api_token(os.environ["MODAL_TOKEN_SECRET"])


def get(path: str):
    t = time.monotonic()
    req = urllib.request.Request(BASE + path, headers={"Authorization": f"Bearer {TOKEN}"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r), round(time.monotonic() - t, 2)


options, s = get("/v1/reading-models")
print(f"MODELS ({s} s)")
for o in options["options"]:
    print("  ", o["slug"], o["version"], "lines", o["train_lines"], "may lend" if o["allowed"] else "may not", "writer known" if o["writer"] else "no writer")
for slug in sys.argv[1:]:
    m, s0 = get(f"/v1/manuscripts/{slug}")
    r, s = get(f"/v1/manuscripts/{slug}/reading-model")
    full, s2 = get(f"/v1/manuscripts/{slug}/reading-model?options=true")
    offer = r["offer"] and {k: r["offer"][k] for k in ("value", "by", "sure", "votes", "of")}
    print(f"MS {slug} reads {r['reading']['label']} (page says {m['reading']['label']}), automatic {full['automatic']['label']}, "
          f"offer {json.dumps(offer)}, again {full['reread']}, options {len(full['options'])} | page {s0} s, model {s} s, list {s2} s")
