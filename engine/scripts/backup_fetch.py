"""Download the backup parts that changed since the last backup (engine endpoints /v1/backup/...),
for uploading to the owner's Drive (the owner, 16.12.2026). Needs MAATIK_ENGINE_URL and the
engine token (as engine_client.py). Nothing on the engine changes.

    python engine/scripts/backup_fetch.py <out-dir> [last-manifest.json]

Writes each changed part as <out-dir>/<name>.tar, and <out-dir>/manifest.json: every part with its
stamp, size and file count (unchanged parts keep the Drive file id they had in the last manifest).
Prints one line per part to upload: name, size and the file's sha256 (for the upload tool).
"""

import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_client import session  # noqa: E402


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
        if prev.get("stamp") == p["stamp"] and prev.get("drive_id"):
            entry["drive_id"] = prev["drive_id"]
            manifest["parts"][p["name"]] = entry
            continue
        path = out / f"{p['name']}.tar"
        for attempt in range(4):
            try:
                with s.get(f"{base}/v1/backup/part/{p['name']}", timeout=1800, stream=True) as r:
                    r.raise_for_status()
                    h = hashlib.sha256()
                    with path.open("wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                            h.update(chunk)
                break
            except Exception as e:  # noqa: BLE001
                print("retry", p["name"], str(e)[:120], file=sys.stderr)
                time.sleep(10 * (attempt + 1))
        else:
            raise SystemExit(f"could not download {p['name']}")
        entry["sha256"] = h.hexdigest()
        entry["tar_bytes"] = path.stat().st_size
        entry["upload"] = True
        if prev.get("drive_id"):
            entry["old_drive_id"] = prev["drive_id"]
        manifest["parts"][p["name"]] = entry
        print(f"UPLOAD {p['name']} {path.stat().st_size} sha256:{entry['sha256']}:{path}", flush=True)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    todo = [p for p in manifest["parts"].values() if p.get("upload")]
    print(f"parts {len(parts)}, to upload {len(todo)}, {sum(p['tar_bytes'] for p in todo) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
