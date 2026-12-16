"""Print one manuscript's last uploaded transcription, as the import reads it (paragraph by
paragraph, cleaned), plus which paragraphs the last import skipped and its stored marks.
For checking placement by eye. The manuscripts in the system are public domain (owner's
decision, 09.12.2026); do not run this on a client manuscript without permission.

    modal run engine/scripts/dump_transcription.py --slug ms-...
"""

import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-dump-transcription")
image = (modal.Image.debian_slim(python_version="3.12")
         .uv_pip_install("rapidfuzz==3.14.6", "python-docx==1.2.0")
         .add_local_python_source("maatik_engine"))
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=300)
def dump(slug: str) -> str:
    from maatik_engine import transcription as tr
    from maatik_engine.calibrate import load_json

    volume.reload()
    ms = DATA / "manuscripts" / slug
    files = [f for f in sorted((ms / "transcription").glob("*")) if f.is_file()]
    rep = load_json(ms / "reports" / "transcription.json", {}) or {}
    m = load_json(ms / "manuscript.json", {}) or {}
    # The repository is public, so this run's log is too (security review 15.12.2026): only a
    # manuscript in the public domain is printed.
    if m.get("training_permission") != "public":
        return json.dumps({"refused": "not public domain (training_permission != public): its text is not printed"})
    text = tr.read_file(files[-1].read_bytes(), files[-1].name)
    out = {"files": [f.name for f in files], "skipped": (rep.get("transcription") or {}).get("skipped"),
           "marks": m.get("transcription_marks"), "paragraphs": []}
    for i, raw in enumerate(text.split("\n")):
        if raw.strip():
            main, notes, _ = tr.clean(raw)
            out["paragraphs"].append({"i": i, "raw": raw, "main": main})
    return json.dumps(out, ensure_ascii=False)


@app.local_entrypoint()
def main(slug: str):
    print("DUMP-START")
    print(dump.remote(slug))
    print("DUMP-END")
