"""Train a version of a shared model on the deployed engine (train_shared_model) and print
its numbers: CER/WER on the held-out manuscripts before and after, lines, time, cost.
Usage: python engine/scripts/train_shared.py <layer> <holdout,slugs> [epochs]"""

import json
import sys
import time

import modal

layer, holdout = sys.argv[1], [s for s in sys.argv[2].split(",") if s]
epochs = int(sys.argv[3]) if len(sys.argv) > 3 else 6
fn = modal.Function.from_name("maatik-engine", "train_shared_model")
# Started and then asked about, so that the training goes on if this runner stops.
call = fn.spawn(layer, holdout, epochs, "claude-session")
print("CALL " + call.object_id, flush=True)
while True:
    try:
        r = call.get(timeout=0)
        break
    except TimeoutError:
        time.sleep(20)
m = r.get("metrics") or {}
keep = ("layer", "version", "trained_from", "train_manuscripts", "holdout", "train_lines", "train_pages",
        "before", "after", "before_by_manuscript", "after_by_manuscript", "promoted", "seconds")
out = {k: m.get(k) for k in keep}
out.update(status=r.get("status"), run_seconds=r.get("seconds"), estimated_usd=r.get("estimated_usd"),
           epochs=[(e["epoch"], e["val_accuracy"]) for e in (m.get("training") or {}).get("epochs", [])])
print("TRAINED " + json.dumps(out, ensure_ascii=False))
