"""Smoke test of the deployed engine's calibrate_manuscript on the T4.

Runs a short calibration (2 epochs) on the newest synthetic manuscript on the Volume
(synthetic-*, made by e2e_synthetic from CC0 text: no customer material). A new model
version is added to that synthetic manuscript only; nothing else changes.
Prints only numbers (the Actions log is kept).
"""

import json
import sys

import modal

vol = modal.Volume.from_name("maatik-data")
slugs = sorted(e.path.rsplit("/", 1)[-1] for e in vol.listdir("manuscripts")
               if e.path.rsplit("/", 1)[-1].startswith("synthetic-"))
print("synthetic manuscripts:", slugs, flush=True)
if not slugs:
    # A small one first: 4 pages, 1 test page, 1 epoch on CPU (e2e_synthetic of the deployed engine).
    e2e = modal.Function.from_name("maatik-engine", "e2e_synthetic").remote(4, 1, 1)
    print("E2E " + json.dumps({k: e2e.get(k) for k in ("slug", "status", "seconds", "estimated_usd")}), flush=True)
    if e2e.get("status") != "ok":
        sys.exit(1)
    slug = e2e["slug"]
else:
    slug = slugs[-1]
fn = modal.Function.from_name("maatik-engine", "calibrate_manuscript")
r = fn.remote(slug, 2, 2, "smoke-test")
m = r.get("metrics") or {}
t = m.get("training") or {}
print("SMOKE " + json.dumps({
    "slug": slug, "status": r.get("status"), "worker": r.get("worker"), "seconds": r.get("seconds"),
    "estimated_usd": r.get("estimated_usd"), "version": m.get("version"), "device": (m.get("settings") or {}).get("device"),
    "train_lines": m.get("train_lines"), "test_lines": m.get("test_lines"),
    "before_cer": (m.get("before") or {}).get("cer"), "after_cer": (m.get("after") or {}).get("cer"),
    "promoted": m.get("promoted"), "training_seconds": t.get("seconds"), "epochs": t.get("epochs"),
    "rerecognize_pages": r.get("rerecognize_pages")}), flush=True)
