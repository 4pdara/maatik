"""Once: the lighter copy (maatik_engine/scancopy.py) of every scan that has none, so that nobody
waits for it when opening a page. Adds files only; nothing is changed or deleted. Prints counts
only (the logs are public). Safe to run again: copies that exist are left as they are."""

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import modal

app = modal.App("maatik-read-copies")
volume = modal.Volume.from_name("maatik-data")
image = modal.Image.debian_slim(python_version="3.12").uv_pip_install("pillow==12.0.0").add_local_python_source("maatik_engine")
CPU, MEMORY_MIB = 4.0, 2048


@app.function(image=image, volumes={"/data": volume}, cpu=CPU, memory=MEMORY_MIB, timeout=1500)
def make() -> dict:
    from maatik_engine import scancopy

    t0 = time.monotonic()
    volume.reload()
    scans = sorted(Path("/data/manuscripts").glob("*/pages/[0-9][0-9][0-9][0-9].jpg"))
    todo = [s for s in scans if not scancopy.read_copy_path(s).exists()]

    def one(scan: Path) -> tuple[int, int] | None:
        try:
            return scan.stat().st_size, scancopy.make_read_copy(scan).stat().st_size
        except Exception as e:  # noqa: BLE001 - the scan itself is shown instead
            print(f"one failed: {type(e).__name__}")
            return None

    with ThreadPoolExecutor(int(CPU) * 2) as pool:
        got = list(pool.map(one, todo))
    volume.commit()
    ok = [g for g in got if g]
    s = time.monotonic() - t0
    return {"scans": len(scans), "made": len(ok), "failed": len(got) - len(ok), "scans_mb": round(sum(g[0] for g in ok) / 1e6),
            "copies_mb": round(sum(g[1] for g in ok) / 1e6), "seconds": round(s),
            "estimated_usd": round(s * (CPU * 0.0000131 + MEMORY_MIB / 1024 * 0.00000222), 4)}


@app.local_entrypoint()
def main():
    print(make.remote())
