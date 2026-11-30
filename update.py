"""Bring this folder up to date with the newest version on GitHub.

Run by the Transcribe .bat files before each start. Downloads the repository
archive (a few dozen KB), and replaces only the program files that changed.
Models, Python and transcripts are never touched. Without internet it does
nothing and the transcriber runs as it is.
"""

import io
import sys
import urllib.request
import zipfile
from pathlib import Path

ARCHIVE_URL = "https://github.com/mos-ks/hu-sr-transcriber/archive/refs/heads/main.zip"
HERE = Path(__file__).resolve().parent


def main():
    try:
        with urllib.request.urlopen(ARCHIVE_URL, timeout=15) as response:
            data = response.read()
        archive = zipfile.ZipFile(io.BytesIO(data))
    except Exception:
        print("Could not check for updates (no internet?). Using this version.")
        return 0

    changed = []
    for entry in archive.infolist():
        # Entries look like "hu-sr-transcriber-main/transcribe.py"; only take top-level files.
        parts = entry.filename.split("/", 1)
        if entry.is_dir() or len(parts) != 2 or not parts[1] or "/" in parts[1]:
            continue
        new = archive.read(entry)
        target = HERE / parts[1]
        if target.is_file() and target.read_bytes() == new:
            continue
        changed.append((target, new))

    if not changed:
        return 0
    try:
        for target, new in changed:
            tmp = target.with_name(target.name + ".new")
            tmp.write_bytes(new)
            tmp.replace(target)
    except OSError as e:
        print(f"Could not install the update ({e}). Using this version.")
        return 0
    print("Updated to the newest version: " + ", ".join(t.name for t, _ in changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
