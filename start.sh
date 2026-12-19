#!/usr/bin/env bash
# Run PartScout from source (macOS / Linux). Downloads the AI engine and model on first run.
set -e
cd "$(dirname "$0")"
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "Python 3 not found. Install it with:  brew install python   (or from python.org)"
  exit 1
fi
if [ ! -d .venv ]; then
  echo "Creating virtual environment with $PY ..."
  "$PY" -m venv .venv
fi
source .venv/bin/activate
pip install -q --upgrade pip >/dev/null 2>&1 || true
pip install -q -r requirements.txt
python launcher.py "$@"
