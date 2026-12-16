"""Download the backup parts that changed since the last backup (engine endpoints /v1/backup/...),
for uploading to the owner's Drive (the owner, 16.12.2026). Needs MAATIK_ENGINE_URL and the
engine token (as engine_client.py). Nothing on the engine changes.

    python engine/scripts/backup_fetch.py <out-dir> [last-manifest.json]

Each changed part (data and models, no scans: see maatik_engine/backup.py) comes as a gzip tar and
is cut into pieces of at most 6 MB, <out-dir>/<name>.tar.gz.001, .002, ... (the Drive connector
takes about 7 MB a file). <out-dir>/manifest.json lists every part with its stamp and pieces;
unchanged parts keep the Drive file ids they had in the last manifest, and a changed part keeps
its old ids under "old_drive_ids" so the uploader can move them to the trash.
Prints one line per piece to upload: file name, size and "sha256:<hex>:<path>" (for the upload tool).

Restore a part: cat <name>.tar.gz.* > <name>.tar.gz && tar xzf <name>.tar.gz  (in the volume's root).
"""

import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_client import session  # noqa: E402

PIECE = 6 * 1024 * 1024


def cut(path: Path) -> list[dict]:
    """Cut path into pieces of PIECE bytes next to it, and delete it."""
    out = []
    with path.open("rb") as f:
        i = 1
        while data := f.read(PIECE):
            piece = path.with_name(f"{path.name}.{i:03d}")
            piece.write_bytes(data)
            out.append({"file": piece.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
            i += 1
    path.unlink()
    return out


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    last = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")) if len(sys.argv) > 2 else {"parts": {}}
    s, base = session()
    parts = s.get(f"{base}/v1/backup/parts", timeout=600).json()["parts"]
    names = {m["slug"]: m.get("name") or "" for m in s.get(f"{base}/v1/manuscripts", timeout=120).json()}
    manifest = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "parts": {}}
    for p in parts:
        prev = last["parts"].get(p["name"], {})
        entry = dict(p, title=names.get(p["name"], "") if p["name"] != "system" else "מערכת")
        if prev.get("stamp") == p["stamp"] and prev.get("drive_ids"):
            entry["pieces"], entry["drive_ids"] = prev["pieces"], prev["drive_ids"]
            manifest["parts"][p["name"]] = entry
            continue
        path = out / f"{p['name']}.tar.gz"
        for attempt in range(4):
            try:
                with s.get(f"{base}/v1/backup/part/{p['name']}", timeout=1800, stream=True) as r:
                    r.raise_for_status()
                    with path.open("wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                break
            except Exception as e:  # noqa: BLE001
                print("retry", p["name"], str(e)[:120], file=sys.stderr)
                time.sleep(10 * (attempt + 1))
        else:
            raise SystemExit(f"could not download {p['name']}")
        entry["tar_bytes"] = path.stat().st_size
        entry["pieces"] = cut(path)
        entry["upload"] = True
        if prev.get("drive_ids"):
            entry["old_drive_ids"] = prev["drive_ids"]
        manifest["parts"][p["name"]] = entry
        for c in entry["pieces"]:
            print(f"UPLOAD {c['file']} {c['bytes']} sha256:{c['sha256']}:{out / c['file']}", flush=True)
    for name, prev in last["parts"].items():  # a manuscript deleted on the site keeps its last backup
        if name not in manifest["parts"] and prev.get("drive_ids"):
            manifest["parts"][name] = dict(prev, gone=prev.get("gone") or manifest["at"][:10])
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    todo = [p for p in manifest["parts"].values() if p.get("upload")]
    print(f"parts {len(parts)}, to upload {len(todo)} ({sum(len(p['pieces']) for p in todo)} pieces), "
          f"{sum(p['tar_bytes'] for p in todo) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
