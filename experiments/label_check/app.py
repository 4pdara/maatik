"""Numbers only, read-only: how trustworthy are the approved lines of each manuscript?
For every approved line the engine found: the character distance between what the engine read
and the approved text (a human-checked line sits near the model's error rate; a transcription
line aligned to the wrong line sits far above it), and whether its page was never saved again
after a transcription import (its approvals came from the import alone). No text leaves Modal."""

import json
from pathlib import Path

import modal

DATA = Path("/data")
app = modal.App("maatik-label-check")
image = modal.Image.debian_slim(python_version="3.12").uv_pip_install("rapidfuzz==3.14.6")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=image, volumes={DATA.as_posix(): volume}, cpu=0.5, memory=1024, timeout=600)
def check() -> list:
    from rapidfuzz.distance import Levenshtein

    out = []
    for ms in sorted((DATA / "manuscripts").iterdir()):
        if not (ms / "pages").is_dir():
            continue
        m = json.loads((ms / "manuscript.json").read_text(encoding="utf-8")) if (ms / "manuscript.json").exists() else {}
        rows, pages_import_only, pages_imported, per_page = [], 0, 0, {}
        for f in sorted((ms / "pages").glob("[0-9][0-9][0-9][0-9].json")):
            page = json.loads(f.read_text(encoding="utf-8"))
            imp = page.get("imported")
            only_import = bool(imp) and page.get("revision") == imp.get("revision")
            pages_imported += bool(imp)
            pages_import_only += only_import
            d = []
            for l in page["lines"]:
                if l.get("status") != "approved" or l.get("source") != "engine":
                    continue
                a, b = (l.get("engine_text") or "").replace(" ", ""), (l.get("text") or "").replace(" ", "")
                cer = Levenshtein.distance(a, b) / max(1, len(b))
                d.append(cer)
                rows.append((cer, only_import))
            if d:
                d.sort()
                per_page[int(f.stem)] = {"approved": len(d), "median_dist": round(d[len(d) // 2], 2),
                                         "over_60%": sum(x > 0.6 for x in d), "import_only": only_import}
        if not rows:
            continue
        ds = sorted(r[0] for r in rows)
        q = lambda p: round(ds[min(len(ds) - 1, int(p * len(ds)))], 2)
        out.append({"slug": ms.name, "name": m.get("name"), "approved": len(rows),
                    "from_import_only": sum(1 for r in rows if r[1]),
                    "pages_imported": pages_imported, "pages_import_only": pages_import_only,
                    "dist_p25_p50_p75": [q(0.25), q(0.5), q(0.75)],
                    "over_40%": sum(x > 0.4 for x in ds), "over_60%": sum(x > 0.6 for x in ds),
                    "per_page": per_page})
    return out


@app.local_entrypoint()
def main():
    for r in check.remote():
        print("LABEL " + json.dumps(r, ensure_ascii=False))
