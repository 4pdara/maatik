"""Build the extra word-form files of the lexicon (maatik_engine/lexicon_sources.py), one per
source: /data/lexicon/extra-<name>.tsv.gz and extra-<name>.meta.json. Counts of word forms only,
never the texts. Adds files; changes nothing that is in use until the engine reads them.
Logs every run in /data/lexicon/runs.jsonl with its time and cost.
Usage: modal run engine/scripts/build_extra_lexicon.py [--only benyehuda,wikisource]"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

DATA = Path("/data")
CPU, MEMORY_MIB = 4.0, 16384
USD_PER_CORE_SEC, USD_PER_GIB_SEC = 0.0000131, 0.00000222

app = modal.App("maatik-build-extra-lexicon")
image = modal.Image.debian_slim(python_version="3.12").add_local_python_source("maatik_engine")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=CPU, memory=MEMORY_MIB, timeout=3 * 3600)
def build(name: str) -> dict:
    from maatik_engine import doubt, lexicon_sources

    t0 = time.time()
    record = {"kind": "build_extra_lexicon", "source": name, "started_at": datetime.now(timezone.utc).isoformat()}
    try:
        counts, meta = lexicon_sources.SOURCES[name]()
        out = DATA / "lexicon" / f"extra-{name}.tsv.gz"
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        doubt.save_lexicon(counts, tmp)
        tmp.replace(out)
        meta.update(forms=len(counts), tokens=sum(counts.values()),
                    built_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        (DATA / "lexicon" / f"extra-{name}.meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
        record.update(status="ok", summary=meta)
    except Exception as e:  # noqa: BLE001
        record.update(status="failed", error=str(e)[:1500])
    sec = time.time() - t0
    record.update(seconds=round(sec, 1), estimated_usd=round(sec * (CPU * USD_PER_CORE_SEC + MEMORY_MIB / 1024 * USD_PER_GIB_SEC), 4))
    with (DATA / "lexicon" / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    volume.commit()
    return record


@app.local_entrypoint()
def main(only: str = ""):
    from maatik_engine.lexicon_sources import SOURCES

    names = [n for n in (only.split(",") if only else SOURCES) if n]
    for r in build.map(names, return_exceptions=True):
        print(json.dumps(r, ensure_ascii=False, default=str))
