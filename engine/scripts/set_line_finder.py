"""Make a line-finder version the one recognition uses (or "blla" for Kraken's default), as
recorded in /data/models/registry.json under "segmentation". Used after a measurement
(measure_line_finders) shows a version finds more lines right on the test pages (rule 5).
Prints what is in use before and after."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import modal

app = modal.App("maatik-set-line-finder")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=modal.Image.debian_slim(python_version="3.12"), volumes={"/data": volume}, cpu=0.25, memory=256)
def set_active(version: str, reason: str) -> dict:
    volume.reload()
    f = Path("/data/models/registry.json")
    reg = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    before = (reg.get("segmentation") or {}).get("active")
    if version == "blla":
        reg.pop("segmentation", None)
    else:
        if not any((Path("/data/models/segmentation") / version).glob("best_*.safetensors")):
            return {"error": f"no weights for {version}"}
        reg["segmentation"] = {"active": version, "since": datetime.now(timezone.utc).isoformat(), "reason": reason}
    f.write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
    volume.commit()
    return {"before": before, "after": (reg.get("segmentation") or {}).get("active")}


@app.local_entrypoint()
def main(version: str, reason: str = ""):
    print("SET " + json.dumps(set_active.remote(version, reason), ensure_ascii=False))
