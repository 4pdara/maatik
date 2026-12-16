"""After uploading the pieces backup_fetch.py printed: write their Drive file ids into the manifest.

    python engine/scripts/backup_record.py <out-dir>/manifest.json <ids-file> [<ids-file> ...]

Each ids file has lines "<piece file name> <drive id>". Every part that was to be uploaded gets
"drive_ids" (in piece order) and loses "upload"; if any of its pieces has no id the script stops
and changes nothing. Prints "TRASH <id>" for each Drive file of the part's previous backup (these
are now replaced and can go to the Drive trash), then drops "old_drive_ids".
"""

import json
import sys
from pathlib import Path


def main() -> None:
    path = Path(sys.argv[1])
    manifest = json.loads(path.read_text(encoding="utf-8"))
    ids = {}
    for f in sys.argv[2:]:
        for line in Path(f).read_text(encoding="utf-8").splitlines():
            bits = line.split()
            if len(bits) == 2:
                ids[bits[0]] = bits[1]
    missing = [c["file"] for p in manifest["parts"].values() if p.get("upload") for c in p["pieces"] if c["file"] not in ids]
    if missing:
        raise SystemExit(f"no Drive id for {len(missing)} pieces, e.g. {missing[:5]}")
    trash = []
    for p in manifest["parts"].values():
        if not p.pop("upload", False):
            continue
        p["drive_ids"] = [ids[c["file"]] for c in p["pieces"]]
        trash += p.pop("old_drive_ids", [])
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    for t in trash:
        print("TRASH", t)
    print(f"recorded; {len(trash)} old files to trash")


if __name__ == "__main__":
    main()
