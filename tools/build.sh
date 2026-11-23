#!/bin/sh
# Build the firmware. Output: build/firmware.elf and build/firmware.bin
# The full compiler output goes to build/build.log. It is shown only when the build fails.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$ROOT/build/build.log"

# Stamp every build, so the host can check which firmware the board runs.
BUILD_ID="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$ROOT/build" "$ROOT/firmware/generated"
printf '/* Written by tools/build.sh on every build. */\n#define BUILD_ID "%s"\n' "$BUILD_ID" > "$ROOT/firmware/generated/build_id.h"
printf '%s\n' "$BUILD_ID" > "$ROOT/build/build_id.txt"

# CMake remembers the folder it was first run in. After a move, a rename or a copy of this
# folder, start its cache fresh, so the build needs no manual clean-up.
CACHE="$ROOT/build/CMakeCache.txt"
if [ -f "$CACHE" ] && ! grep -q "^CMAKE_HOME_DIRECTORY:INTERNAL=$ROOT/firmware\$" "$CACHE"; then
  rm -rf "$CACHE" "$ROOT/build/CMakeFiles"
fi

if ! { cmake -S "$ROOT/firmware" -B "$ROOT/build" -G Ninja \
         -DCMAKE_TOOLCHAIN_FILE="$ROOT/firmware/cmake/arm-none-eabi-m55.cmake" "$@" \
       && cmake --build "$ROOT/build"; } > "$LOG" 2>&1; then
  grep -E -A4 'error|Error|undefined reference|FAILED' "$LOG" | head -60 || tail -30 "$LOG"
  echo "Build failed. Full output: build/build.log"
  exit 1
fi

SIZE="$(wc -c < "$ROOT/build/firmware.bin" | tr -d ' ')"
echo "built build/firmware.bin, $((SIZE / 1024)) KB, build id $BUILD_ID"
