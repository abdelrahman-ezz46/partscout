"""Where things live, both when running from source and from the packaged .exe/app."""

from __future__ import annotations

import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)

# Folder the user sees: next to PartScout.exe, or the repo root when run from source.
BASE_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent

# Read-only files bundled into the build (web page, default config).
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))

MODELS_DIR = BASE_DIR / "models"
LLAMA_DIR = BASE_DIR / "runtime" / "llama"
LOG_DIR = BASE_DIR / "logs"


def config_path() -> Path:
    """config.json next to the exe wins, so users can edit it; else the bundled default."""
    for p in (BASE_DIR / "config.json", RESOURCE_DIR / "config.json"):
        if p.exists():
            return p
    raise FileNotFoundError("config.json not found")


def static_dir() -> Path:
    for p in (RESOURCE_DIR / "static", BASE_DIR / "static"):
        if (p / "index.html").exists():
            return p
    raise FileNotFoundError("static/index.html not found")
