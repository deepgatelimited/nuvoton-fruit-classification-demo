#!/bin/sh
# Fetch Nuvoton's M55M1 board package (about 600 MB). It is not committed to this repo.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BSP_TAG="V3.01.005"
BSP_COMMIT="adb58c8527521738a2423f39d61e092241d0da52"    # what that tag pointed to when this demo was tested

mkdir -p "$ROOT/third_party"
if [ -d "$ROOT/third_party/M55M1BSP" ]; then
  echo "third_party/M55M1BSP already exists."
  exit 0
fi
# Clone into a temporary folder and move it when complete, so an interrupted download leaves nothing half done.
rm -rf "$ROOT/third_party/M55M1BSP.partial"
git clone --depth 1 --branch "$BSP_TAG" https://github.com/OpenNuvoton/M55M1BSP.git "$ROOT/third_party/M55M1BSP.partial"
GOT="$(git -C "$ROOT/third_party/M55M1BSP.partial" rev-parse HEAD)"
if [ "$GOT" != "$BSP_COMMIT" ]; then
  rm -rf "$ROOT/third_party/M55M1BSP.partial"
  echo "Stopped: the tag $BSP_TAG now points to $GOT, not to the tested $BSP_COMMIT. Nothing was installed."
  exit 1
fi
mv "$ROOT/third_party/M55M1BSP.partial" "$ROOT/third_party/M55M1BSP"
