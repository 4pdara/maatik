"""After carrying out the plan backup_fetch.py wrote: put the Drive ids into the manifest.

    python engine/scripts/backup_record.py <out-dir> <ids-file> [<ids-file> ...]

Each ids file has lines "<key> <drive id>" for the folders created and the pieces uploaded (the
keys of plan.tsv). If any folder or piece of the plan has no id, the script stops and changes
nothing. Otherwise it writes the ids into <out-dir>/manifest.json and prints "TRASH <id>" for each
Drive file of a previous copy that the new one replaces (move these to the Drive trash).
"""

import json
import sys
from pathlib import Path


def record(manifest: dict, plan: list[list[str]], ids: dict[str, str]) -> list[str]:
    missing = [p[1] for p in plan if p[1] not in ids]
    if missing:
        raise SystemExit(f"no Drive id for {len(missing)} of the plan, e.g. {missing[:5]}")
    for p in plan:
        if p[0] == "FOLDER":
            manifest["folders"][p[1]] = ids[p[1]]
    trash = []
    for item in list(manifest["parts"].values()) + list(manifest["models"].values()):
        if not item.pop("upload", False):
            continue
        item["drive_ids"] = [ids[c["file"]] for c in item["pieces"]]
        trash += item.pop("old_drive_ids", [])
    return trash


def main() -> None:
    out = Path(sys.argv[1])
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    plan = [line.split("\t") for line in (out / "plan.tsv").read_text(encoding="utf-8").splitlines() if line]
    ids = {}
    for f in sys.argv[2:]:
        for line in Path(f).read_text(encoding="utf-8").splitlines():
            bits = line.split()
            if len(bits) == 2:
                ids[bits[0]] = bits[1]
    trash = record(manifest, plan, ids)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    for t in trash:
        print("TRASH", t)
    print(f"recorded; {len(trash)} old files to trash")


if __name__ == "__main__":
    main()
