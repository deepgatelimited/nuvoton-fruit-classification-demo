#!/bin/sh
# Install what the demo needs and check the machine. Safe to run again.
#
# Installs into this folder only: .venv/ (Python tools) and third_party/ (Nuvoton's board package).
# The compiler, CMake and Ninja are checked but not installed.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
missing=0

check() {   # check <program> <what it is, how to get it>
  if command -v "$1" >/dev/null 2>&1; then
    echo "ok       $1"
  else
    echo "MISSING  $1: $2"
    missing=1
  fi
}

check arm-none-eabi-gcc "Arm GNU toolchain, version 13 or newer (brew install --cask gcc-arm-embedded)"
check cmake "version 3.20 or newer (brew install cmake)"
check ninja "brew install ninja"
check git "needed to fetch Nuvoton's board package"

# Python tools
if [ ! -x .venv/bin/python ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --quiet .venv
  else
    python3 -m venv .venv
  fi
fi
if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
  echo "MISSING  Python 3.10 or newer in .venv. Delete .venv and run this again with a newer python3."
  missing=1
elif .venv/bin/python -c 'import ethosu.vela, serial, PIL' >/dev/null 2>&1; then
  echo "ok       Python tools in .venv"
else
  echo "...      installing the Python tools. This takes about 3 minutes."
  if command -v uv >/dev/null 2>&1; then
    uv pip install --quiet --python .venv/bin/python -r requirements.txt
  else
    .venv/bin/python -m pip install --quiet -r requirements.txt
  fi
  echo "ok       Python tools installed in .venv"
fi

# Nuvoton's board package
if [ ! -d third_party/M55M1BSP ]; then
  echo "...      downloading Nuvoton's board package, about 600 MB. This takes a few minutes."
fi
"$ROOT/tools/fetch_third_party.sh" > /dev/null 2>&1 || { echo "MISSING  third_party/M55M1BSP: the download failed. Check the network and run ./board setup again."; exit 1; }
echo "ok       third_party/M55M1BSP"

# DeepGate CLI: needed to train, not to build
if command -v dg >/dev/null 2>&1; then
  echo "ok       dg ($(dg version 2>/dev/null | head -1))"
else
  echo "todo     dg, the DeepGate CLI with its MCP server, is not installed. It is needed to train a model: https://app.deepgate.ai/docs/cli"
fi

# What is still needed before the first build
if [ -f firmware/generated/demo_model.cpp ]; then
  echo "ok       model in firmware/generated"
else
  echo "todo     no model yet: ./board deploy MODEL.tflite"
fi

if [ "$missing" -ne 0 ]; then
  echo "Setup is incomplete. Install what is marked MISSING and run ./board setup again."
  exit 1
fi
echo "Setup complete. Next: ./board info"
