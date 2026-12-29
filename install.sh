#!/usr/bin/env sh
# ============================================================
#  Strata Remote - one-command setup (Linux / macOS)
#  The Strata app proxy works on any platform with Python 3.
#  The phone remote (mouse/keyboard/media keys) is Windows-only.
# ============================================================
cd "$(dirname "$0")" || exit 1

if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  echo "Python 3 not found. Install it first:"
  echo "  Debian/Ubuntu: sudo apt install python3"
  echo "  Fedora:        sudo dnf install python3"
  echo "  macOS:         brew install python3"
  exit 1
fi

echo "Using $($PY --version 2>&1)"
echo "Note: phone remote control is Windows-only; the Strata app proxy runs here."
echo
exec "$PY" server.py