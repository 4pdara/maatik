"""Delete whole manuscripts through the deployed engine API, as the website does (admin only,
confirmed by name), checking on the way that a wrong name and a request with no admin are
refused. Prints numbers and slugs only. Run by hand (.github/workflows/delete-manuscripts.yml):
    MAATIK_ENGINE_URL=... MODAL_TOKEN_SECRET=... python engine/scripts/delete_manuscripts.py slug[,slug]"""

import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from maatik_engine.auth import derive_api_token  # noqa: E402

base = os.environ["MAATIK_ENGINE_URL"].rstrip("/")
s = requests.Session()
s.headers["Authorization"] = "Bearer " + derive_api_token(os.environ["MODAL_TOKEN_SECRET"])
admin = next(u["username"] for u in s.get(f"{base}/v1/users", timeout=60).json()
             if u.get("role") == "admin" and not u.get("disabled"))
print(f"::add-mask::{admin}")
as_admin = {"X-Maatik-User": admin}
failed = False
for slug in [x for x in sys.argv[1].split(",") if x]:
    listed = {m["slug"]: m for m in s.get(f"{base}/v1/manuscripts", timeout=60).json()}
    if slug not in listed:
        print(f"{slug}: not found, skipped")
        continue
    name = listed[slug].get("name") or slug
    url = f"{base}/v1/manuscripts/{slug}/delete"
    r1 = s.post(url, json={"confirm": name + "x"}, headers=as_admin, timeout=120)
    r2 = s.post(url, json={"confirm": name}, timeout=120)  # no user: not an admin
    still = slug in {m["slug"] for m in s.get(f"{base}/v1/manuscripts", timeout=60).json()}
    print(f"{slug}: wrong name -> {r1.status_code}, no admin -> {r2.status_code}, still there: {still}")
    if r1.status_code != 422 or r2.status_code != 403 or not still:
        print(f"{slug}: refusals did not behave as expected, not deleting")
        failed = True
        continue
    r = s.post(url, json={"confirm": name}, headers=as_admin, timeout=300)
    gone = slug not in {m["slug"] for m in s.get(f"{base}/v1/manuscripts", timeout=60).json()}
    print(f"{slug}: delete -> {r.status_code} {r.json() if r.ok else r.text[:200]}, gone from the list: {gone}")
    failed |= not (r.ok and gone)
sys.exit(1 if failed else 0)
