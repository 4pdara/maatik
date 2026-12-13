"""Read-only: where signatures are marked. Per manuscript: training permission, pages, pages
marked "lines found right" (layout_checked), and every line marked as a signature (page, line
order, status, size relative to the page's median line). Numbers and ids only. Runs in Modal."""

import json
import statistics
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-survey-signatures")
image = modal.Image.debian_slim(python_version="3.12")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.25, memory=512, timeout=600)
def survey() -> dict:
    volume.reload()
    out = {}
    for d in sorted((DATA / "manuscripts").iterdir()):
        mf = d / "manuscript.json"
        if not mf.exists():
            continue
        m = json.loads(mf.read_text(encoding="utf-8"))
        row = {"name": m.get("name"), "permission": m.get("training_permission"), "script": m.get("script_type"),
               "same_as": m.get("same_as"), "pages": 0, "checked": 0, "approved_lines": 0, "signatures": []}
        for p in sorted((d / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            page = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(page, dict):
                continue
            row["pages"] += 1
            row["checked"] += bool(page.get("layout_checked"))
            lines = page.get("lines", [])
            row["approved_lines"] += sum(l.get("status") == "approved" for l in lines)
            hs = [max(q[1] for q in l["boundary"]) - min(q[1] for q in l["boundary"])
                  for l in lines if len(l.get("boundary") or []) >= 3 and l.get("region") == "main"]
            mh = statistics.median(hs) if hs else None
            for l in lines:
                if l.get("region") == "signature" and len(l.get("boundary") or []) >= 3:
                    b = l["boundary"]
                    h = max(q[1] for q in b) - min(q[1] for q in b)
                    w = max(q[0] for q in b) - min(q[0] for q in b)
                    row["signatures"].append({"page": int(p.stem), "order": l.get("order"), "status": l.get("status"),
                                              "source": l.get("source"), "checked": bool(page.get("layout_checked")),
                                              "h_rel": round(h / mh, 2) if mh else None, "w": w, "h": h})
        out[d.name] = row
    return out


@app.local_entrypoint()
def main():
    print("SIGNATURES " + json.dumps(survey.remote(), ensure_ascii=False))
