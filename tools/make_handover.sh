#!/bin/sh
# Pack the model library generator for the platform team.
# Output: build/handover/m55m1-model-library/ and the same folder as a zip.
#
# The files in the repo stay the single source:
#   tools/gen_model_lib.py, tools/vela.ini   the generator and its Vela settings
#   handover/model-library/                  README, self test and the example model
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/build/handover"
NAME="m55m1-model-library"

rm -rf "$OUT/$NAME" "$OUT/$NAME.zip"
mkdir -p "$OUT/$NAME"
cp -R "$ROOT/handover/model-library/." "$OUT/$NAME/"
cp "$ROOT/tools/gen_model_lib.py" "$ROOT/tools/vela.ini" "$OUT/$NAME/"
find "$OUT/$NAME" \( -name ".DS_Store" -o -name "__pycache__" \) -prune -exec rm -rf {} +

(cd "$OUT" && zip -qr "$NAME.zip" "$NAME")

SIZE="$(wc -c < "$OUT/$NAME.zip" | tr -d ' ')"
echo "wrote build/handover/$NAME.zip, $((SIZE / 1024)) KB"
echo "check it with: cd build/handover/$NAME && python selftest.py"
