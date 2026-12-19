"""Finish a PyInstaller build into a ready-to-ship folder, then zip it.

    python tools/assemble.py --target windows-x64 --dist dist/PartScout
    python tools/assemble.py --target windows-x64 --dist dist/PartScout --zip PartScout-Windows-x64.zip

Adds: the pinned llama.cpp engine (runtime/llama), Microsoft C++ runtime DLLs it
needs (Windows), an editable config.json, a start-here text and, on macOS, a
double-clickable launcher.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.runtime import LLAMA_TAG, fetch_llama  # noqa: E402

START_HERE_WIN = """PartScout - electronic part prices across Egyptian stores
==========================================================

1. Double-click PartScout.exe
   If Windows shows "Windows protected your PC", click "More info" then "Run anyway"
   (the app isn't code-signed, so Windows shows this for any new download).

2. The first time only, PartScout downloads its AI model (about 2.5 GB).
   A progress bar shows in your browser. You can already search stores meanwhile.

3. Keep the black PartScout window open while you use the app. Close it to quit.

Needs: Windows 10/11 64-bit, 8 GB RAM recommended, ~4 GB free disk space,
internet for the first download and for store searches.

Problems? Look in the logs folder, or open an issue on GitHub.
"""

START_HERE_MAC = """PartScout - electronic part prices across Egyptian stores
==========================================================

1. Right-click "Start PartScout.command" and choose Open, then Open again.
   (The app isn't signed by Apple, so macOS asks once.) If macOS only offers
   "Done", open System Settings > Privacy & Security and click "Open Anyway".

2. The first time only, PartScout downloads its AI model (about 2.5 GB).
   A progress bar shows in your browser. You can already search stores meanwhile.

3. Keep the Terminal window open while you use the app. Close it to quit.

Needs: a Mac with Apple Silicon (M1 or newer), 8 GB RAM recommended,
~4 GB free disk space, internet for the first download and for store searches.
"""

MAC_COMMAND = """#!/bin/bash
# Starts PartScout. The first line clears macOS's "downloaded from the internet"
# flag on this folder so the app's own files can run.
DIR="$(cd "$(dirname "$0")" && pwd)"
xattr -dr com.apple.quarantine "$DIR" 2>/dev/null
cd "$DIR"
exec "$DIR/PartScout"
"""

MSVC_PREFIXES = ("msvcp", "vcruntime", "concrt", "vcomp")


def windows_runtime_dlls(folder: Path) -> list[str]:
    """Copy the Microsoft C++ runtime DLLs the engine imports, so it also runs on
    PCs that never installed the Visual C++ Redistributable."""
    import pefile  # installed with PyInstaller on Windows

    present = {p.name.lower() for p in folder.iterdir()}
    wanted: set[str] = set()
    for f in folder.iterdir():
        if f.suffix.lower() not in (".exe", ".dll"):
            continue
        pe = pefile.PE(str(f), fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
        for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
            name = entry.dll.decode(errors="replace").lower()
            if name.startswith(MSVC_PREFIXES) and name not in present:
                wanted.add(name)
        pe.close()
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    copied = []
    for name in sorted(wanted):
        src = system32 / name
        if src.exists():
            shutil.copy2(src, folder / name)
            copied.append(name)
        else:
            print(f"  warning: {name} is imported but not found in {system32}")
    return copied


def assemble(target: str, dist: Path) -> None:
    if not dist.exists():
        sys.exit(f"{dist} not found - run pyinstaller first")
    shutil.copy2(ROOT / "config.json", dist / "config.json")
    for extra in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(ROOT / extra, dist / extra)

    llama = dist / "runtime" / "llama"
    print(f"Fetching llama.cpp {LLAMA_TAG} for {target}…")
    asyncio.run(fetch_llama(llama, target))
    if target.startswith("windows"):
        print("  C++ runtime DLLs added:", windows_runtime_dlls(llama) or "none needed")
        (dist / "README - START HERE.txt").write_text(START_HERE_WIN, encoding="utf-8")
    else:
        cmd = dist / "Start PartScout.command"
        cmd.write_text(MAC_COMMAND)
        cmd.chmod(0o755)
        (dist / "README - START HERE.txt").write_text(START_HERE_MAC, encoding="utf-8")
    print("Assembled:", dist)


SKIP_DIRS = {"models", "logs"}


def make_zip(dist: Path, out: Path, target: str) -> None:
    for d in SKIP_DIRS:  # self-test leftovers never ship
        shutil.rmtree(dist / d, ignore_errors=True)
    out = out.resolve()
    out.unlink(missing_ok=True)
    if target.startswith("macos"):
        # ditto keeps symlinks and executable bits
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(dist), str(out)], check=True)
    else:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for p in sorted(dist.rglob("*")):
                if p.is_file():
                    z.write(p, Path(dist.name) / p.relative_to(dist))
    print(f"Wrote {out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True, choices=["windows-x64", "macos-arm64", "linux-x64"])
    ap.add_argument("--dist", type=Path, default=ROOT / "dist" / "PartScout")
    ap.add_argument("--zip", type=Path, help="write the release zip instead of assembling")
    args = ap.parse_args()
    if args.zip:
        make_zip(args.dist, args.zip, args.target)
    else:
        assemble(args.target, args.dist)
