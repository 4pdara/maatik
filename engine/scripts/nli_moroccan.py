"""Moroccan Hebrew manuscripts from the National Library of Israel (the owner, 14.12.2026):
10 written pages from each of 50 manuscripts, original colour scans, only items whose terms
allow use for any purpose. Runs in GitHub Actions (the library refuses the Claude cloud), with
the key in NLI_API_KEY. Steps:

  probe   what the search API answers and how the scans are reached (prints structure only)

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


if __name__ == "__main__":
    {"probe": probe}[sys.argv[1] if len(sys.argv) > 1 else "probe"]()
