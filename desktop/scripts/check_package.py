"""What a built Windows file says about itself: its icon, name, version and copyright.

    python desktop/scripts/check_package.py <setup.exe> <Maatik.exe> ...

Run by build-desktop before anything is published. 0.1.0 came out with the icon of the installer
maker (NSIS) on the setup file, because no check looked at the file itself."""

import json
import struct
import sys
from pathlib import Path

import pefile

TAURI = Path(__file__).resolve().parents[1] / "src-tauri"
RT_ICON = pefile.RESOURCE_TYPE["RT_ICON"]


def ico_images(path: Path) -> set[bytes]:
    b = path.read_bytes()
    n = struct.unpack("<HHH", b[:6])[2]
    out = set()
    for i in range(n):
        size, offset = struct.unpack("<II", b[6 + 16 * i + 8:6 + 16 * i + 16])
        out.add(b[offset:offset + size])
    return out


def check(path: Path, conf: dict) -> list[str]:
    pe = pefile.PE(str(path))
    said = {k.decode(): v.decode("utf-8", "replace") for info in getattr(pe, "FileInfo", []) for e in info
            if e.Key == b"StringFileInfo" for t in e.StringTable for k, v in t.entries.items()}
    icons = {pe.get_data(e.directory.entries[0].data.struct.OffsetToData, e.directory.entries[0].data.struct.Size)
             for t in pe.DIRECTORY_ENTRY_RESOURCE.entries if t.id == RT_ICON for e in t.directory.entries}
    ours = ico_images(TAURI / "icons" / "icon.ico")
    bad = []
    if not icons or not icons <= ours:
        bad.append(f"icon: {len(icons - ours)} of {len(icons)} images are not from icons/icon.ico")
    for key, want in (("ProductName", conf["productName"]), ("ProductVersion", conf["version"]),
                      ("LegalCopyright", conf["bundle"]["copyright"])):
        if said.get(key) != want:
            bad.append(f"{key}: {said.get(key)!r}, not {want!r}")
    if path.name == "Maatik.exe":  # src/taskbar.rs: without it a pinned Maatik and the open one are two
        used = {i.name for d in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []) for i in d.imports}
        if b"SetCurrentProcessExplicitAppUserModelID" not in used:
            bad.append("the app does not tell the taskbar who it is")
    print(path.name, said, f"{len(icons)} icon images", "WRONG: " + "; ".join(bad) if bad else "ok")
    return bad


if __name__ == "__main__":
    conf = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
    files = [Path(p) for p in sys.argv[1:]]
    sys.exit(1 if not files or any([check(p, conf) for p in files]) else 0)
