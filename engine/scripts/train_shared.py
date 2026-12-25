"""Train a version of a shared model on the deployed engine (train_shared_model) and print
its numbers: CER/WER on the held-out manuscripts before and after, lines, time, cost.
Usage: python engine/scripts/train_shared.py <layer> <holdout,slugs> [epochs]   starts it, prints its id
       python engine/scripts/train_shared.py <layer> <holdout,slugs> <epochs> <id>   its numbers, once it is done"""

import json
import sys

from long_call import start_or_ask

layer, holdout = sys.argv[1], [s for s in sys.argv[2].split(",") if s]
epochs = int(sys.argv[3]) if len(sys.argv) > 3 else 6
r = start_or_ask("train_shared_model", (layer, holdout, epochs, "claude-session"), sys.argv[4] if len(sys.argv) > 4 else "")
if r is None:
    sys.exit()
m = r.get("metrics") or {}
keep = ("layer", "version", "trained_from", "train_manuscripts", "holdout", "train_lines", "train_pages",
        "before", "after", "before_by_manuscript", "after_by_manuscript", "promoted", "seconds")
out = {k: m.get(k) for k in keep}
out.update(status=r.get("status"), run_seconds=r.get("seconds"), estimated_usd=r.get("estimated_usd"),
           epochs=[(e["epoch"], e["val_accuracy"]) for e in (m.get("training") or {}).get("epochs", [])])
print("TRAINED " + json.dumps(out, ensure_ascii=False))
