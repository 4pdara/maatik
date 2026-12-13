"""Train a version of our own line finder on the deployed engine (train_line_finder) and print
its numbers: lines right / end cut / merged / split / missing / extra on the pages set aside,
with the line finder in use and with the new one, time and cost. Prints numbers only.
Usage: python engine/scripts/train_line_finder.py <holdout,slugs> [epochs]"""

import json
import sys

import modal

holdout = [s for s in sys.argv[1].split(",") if s]
epochs = int(sys.argv[2]) if len(sys.argv) > 2 else 50
fn = modal.Function.from_name("maatik-engine", "train_line_finder")
r = fn.remote(holdout, epochs, "claude-session")
m = r.get("metrics") or {}
keep = ("version", "trained_from", "holdout", "train_pages", "val_pages", "test_pages", "exit_code", "weights",
        "signature_pages", "train_seconds", "before", "after", "promoted", "seconds", "log_tail")
out = {k: m.get(k) for k in keep}
out.update(status=r.get("status"), error=r.get("error"), run_seconds=r.get("seconds"), estimated_usd=r.get("estimated_usd"))
print("LINEFINDER " + json.dumps(out, ensure_ascii=False))
