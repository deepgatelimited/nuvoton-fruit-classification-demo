# Vision demo on the Nuvoton NuMaker-GestureAI-M55M1 with DeepGate

Take photos with the board's camera, fine-tune an image classifier on [DeepGate](https://deepgate.ai), and run it live on the board's Arm Ethos-U55 NPU. The example: a fridge that knows what is on its shelf.

**Working with an AI coding agent?** It reads [`AGENTS.md`](AGENTS.md): what the demo is about, then how to run it.

## What you need

- A Nuvoton NuMaker-GestureAI-M55M1 board and a USB-C cable.
- A Mac. The demo is tested on macOS only. [`AGENTS.md`](AGENTS.md) says what is macOS-specific.
- The Arm GNU toolchain 13 or newer, CMake 3.20 or newer, Ninja, git, Python 3.10 or newer.
- A DeepGate account, and the DeepGate MCP server or the `dg` CLI, 0.8.0 or newer.
- Optional: the desk stand from the video. Its print files are in [`stand/`](stand/README.md).

## Steps

```bash
./board setup        # Python tools with Arm's Vela compiler, and Nuvoton's board package
./board record       # recorder page: take the photos for each class
./board pack         # check the photos and zip them for DeepGate
```

Fine-tune on DeepGate: upload `build/dataset.zip`, train `mobilenet-v1`, download the model.

```bash
./board deploy deepgate-downloads/<name>.tflite   # compile for the NPU, build, flash over USB
./board view         # live result page on http://127.0.0.1:8790
```

A new board needs one first flash through its USB bootloader. On a Mac: run `./board recover` first, then hold User, tap Reset, release User. [`AGENTS.md`](AGENTS.md) has the steps for each system, and what to do when something fails.

`./board` without arguments lists every command.

## What is in here

```
firmware/app/      the demo loop, the USB link, the self-update
firmware/vendor/   Nuvoton's board support, as they wrote it
tools/             host tools behind ./board, and the Vela settings
demo/              the live result page and the photo recorder
handover/          the model library generator for the platform team
stand/             print files of the desk stand for the board
```

Measured with DeepGate's `mobilenet-v1` (160 x 120 RGB, int8): the whole model runs on the NPU, about 3 ms per inference, 19 results per second. On the Cortex-M55 alone the same model takes 121 ms (`./board deploy MODEL.tflite --cpu-only`).

## Licence

Apache 2.0, see [`LICENSE`](LICENSE). `firmware/vendor/` holds Nuvoton's code under the same licence. Its [README](firmware/vendor/README.md) lists the origins and every change.

`demo/assets/` holds the pages' style: the DeepGate logo, and the fonts Inter and JetBrains Mono under the SIL Open Font License, whose texts sit next to them.
