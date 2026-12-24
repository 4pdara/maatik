"""Make a version of a shared model (general, script-<type>) the one in use, for going back to an
earlier one: versions are never overwritten, only /data/models/registry.json says which is read.
Runs on the GitHub runner, no Modal machine. Prints what is in use before and after.
    python engine/scripts/set_shared_model.py LAYER VERSION [REASON]"""

import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import modal

layer, version, reason = sys.argv[1], sys.argv[2], " ".join(sys.argv[3:])
if layer != "general" and not layer.startswith("script-"):
    raise SystemExit("layer: general or script-<type> (the line finder has set-line-finder)")
vol = modal.Volume.from_name("maatik-data")
files = [Path(e.path).name for e in vol.listdir(f"models/{layer}/{version}")]
if not any(f.startswith("best_") and f.endswith(".safetensors") for f in files):
    raise SystemExit(f"no weights for {layer} {version}")
read = lambda: json.loads(b"".join(vol.read_file("models/registry.json")))  # noqa: E731
reg = read()
before = (reg.get(layer) or {}).get("active")
reg[layer] = {"active": version, "since": datetime.now(timezone.utc).isoformat(), "reason": reason}
with vol.batch_upload(force=True) as up:
    up.put_file(io.BytesIO(json.dumps(reg, ensure_ascii=False, indent=1).encode()), "/models/registry.json")
print("SET " + json.dumps({"layer": layer, "before": before, "after": read()[layer]["active"]}))
