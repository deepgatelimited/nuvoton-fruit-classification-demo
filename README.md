# Vision demo on the Nuvoton NuMaker-GestureAI-M55M1 with DeepGate

Take photos with the board's camera, fine-tune an image classifier on [DeepGate](https://deepgate.ai), and run it live on the board's Arm Ethos-U55 NPU. The example: a fridge that knows what is on its shelf.

**Working with an AI coding agent?** It reads [`AGENTS.md`](AGENTS.md): what the demo is about, then how to run it.

## What you need

- A Nuvoton NuMaker-GestureAI-M55M1 board and a USB-C cable.
- A computer with macOS, Windows or Linux. See "What is tested" below.
- The Arm GNU toolchain 13 or newer, CMake 3.20 or newer, Ninja, git, and Python 3.10 to 3.13. `./board setup` checks them and says how to get what is missing.
- On a fresh Windows, first `winget install Git.Git` and `winget install Python.Python.3.13`, then a new terminal. Clone into a short folder outside OneDrive, such as `C:\m55m1-vision-demo`. The setup also asks for the Microsoft Visual C++ Redistributable.
- A DeepGate account, and the DeepGate MCP server or the `dg` CLI, 0.8.0 or newer.
- For the way with an AI coding agent: `dg mcp install` connects the agent to DeepGate, and `dg mcp doctor` checks it. For Claude Code it looks for the `claude` command. The Claude desktop app alone does not provide it. On Windows, if `claude` is not found after its install, add `%USERPROFILE%\.local\bin` to your PATH and open a new terminal.
- Optional: the desk stand from the video. Its print files are in [`stand/`](stand/README.md).

## Steps

```bash
./board setup        # Python tools with Arm's Vela compiler, and Nuvoton's board package

# Once, on a new board: the first flash
./board deploy-lib handover/model-library/example/person_detect.tflite --labels "no person,person" --no-flash
./board recover      # then hold the User button, tap the Reset button, release the User button
./board info         # prints the build id when the board runs the demo

./board record       # recorder page: take the photos for each class
./board pack         # check the photos and zip them for DeepGate
```

Fine-tune on DeepGate: upload `build/dataset.zip`, train `mobilenet-v1`, download the model. An AI coding agent does this with the DeepGate MCP server. By hand it is five commands:

```bash
dg dataset upload build/dataset.zip
dg dataset list                                               # the first column is the dataset id
dg training submit <dataset-id> --architecture mobilenet-v1   # prints the training job id
dg training get <training-job-id> --watch
dg training download <training-job-id>
```

The MCP server puts the model into `deepgate-downloads/`. The `dg` command puts it into the current folder.

```bash
./board deploy deepgate-downloads/<name>.tflite   # compile for the NPU, build, flash over USB
./board view         # live result page on http://127.0.0.1:8790
```

A new board runs Nuvoton's own firmware, so it needs the first flash once, through its USB bootloader. `deploy-lib` builds a firmware with the starter model that ships in this repo, and `recover` writes it. Start `./board recover` first, then press the buttons. On a Mac it asks for your password. From then on `./board deploy` updates the board over USB with no buttons. [`AGENTS.md`](AGENTS.md) has the steps for each system, and what to do when something fails.

`./board` without arguments lists every command. On Windows, type the same commands in PowerShell. In cmd it is `board` instead of `./board`.

## What is tested

As of December 2026.

- **macOS:** the whole loop with the board.
- **Windows:** the whole loop with the board, on a fresh Windows 11 in PowerShell. It includes the first flash.
- **Linux:** setup, build and the host tests, by a check on GitHub on every change. Not with a board.
- **AI coding agents:** Claude Code. Others that `dg` connects are not tested with this demo yet.
- **Nuvoton's own tools:** the firmware builds with the Arm GNU toolchain 14.3, the version Nuvoton's VS Code samples pin, and with 13.3 and 14.2. It is not built with Keil.

[`AGENTS.md`](AGENTS.md) has the details, under "What is tested" and "With Nuvoton's own tools".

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
