"""Read-only: the end of the training log of a line-finder version (ketos segtrain), without
the boxes Kraken draws around its tracebacks. The log has no page text."""

import json
import re
from pathlib import Path

import modal

app = modal.App("maatik-show-seg-log")
volume = modal.Volume.from_name("maatik-data")


@app.function(image=modal.Image.debian_slim(python_version="3.12"), volumes={"/data": volume}, cpu=0.25, memory=256)
def show(version: str) -> str:
    volume.reload()
    f = Path("/data/models/segmentation") / version / "ketos.log"
    if not f.exists():
        return "no log"
    lines = [re.sub(r"[│╭╮╰╯─❱]", "", l).rstrip() for l in f.read_text(encoding="utf-8", errors="replace").splitlines()]
    lines = [l for l in lines if l.strip()]
    return "\n".join(lines[-45:])


@app.local_entrypoint()
def main(version: str = "v2"):
    print(show.remote(version))
