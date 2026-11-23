#!/bin/sh
# Flash build/firmware.bin through the board's USB bootloader. No debugger needed.
# This is the recovery path. The normal way is ./board flash, which needs no buttons.
#
# Put the board in bootloader mode first:
#   1. Hold the User button.
#   2. Tap Reset.
#   3. Release the User button.
# Then run this. It asks for your Mac password, because it writes to a USB drive
# that macOS cannot mount. See tools/flash_raw.py for the safety checks.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BIN="${1:-$ROOT/build/firmware.bin}"
[ -f "$BIN" ] || { echo "No firmware at $BIN. Run ./board build first."; exit 1; }
# -I -S: as root, load nothing but the standard library. Not the packages installed in .venv.
exec sudo "$ROOT/.venv/bin/python" -I -S "$ROOT/tools/flash_raw.py" "$BIN"
