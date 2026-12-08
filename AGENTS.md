# Guide for agents: the vision demo on the Nuvoton NuMaker-GestureAI-M55M1

**Read this first.** When a user asks about this demo, tell them about it before you do anything. Use the "About this demo" part below, in your own words. Install nothing, build nothing and flash nothing until the user says they want to run it. Then follow "Run it", one step at a time.

`./board` is the single entry point, on macOS, Windows and Linux. Run it without arguments for every command. In Windows' cmd it is typed `board`.

## About this demo

### Why it matters

A fridge that knows what is on its shelf. A camera on a small board looks at the shelf and says "apple", "bananas", "oranges" or "empty", many times a second. The appliance can then keep a list, warn that something is missing, or suggest what to eat first.

- **It runs on the device.** No cloud, no network, no server. The board decides by itself, so a product built this way keeps its pictures to itself and works without a connection. In this demo the laptop shows the camera picture over the USB cable. Nothing goes further.
- **It runs on a microcontroller with an NPU.** The board's chip has an Arm Ethos-U55, a small accelerator for neural networks, next to its Cortex-M55 core. One inference takes about 3 milliseconds. That leaves the chip free for the rest of the product.
- **The recipe fits other products.** The fridge is the example. The same steps answer any question that a picture can settle with one of a few labels: is the cup under the tap, is the drawer empty, is the door open.
- **You build it with your own pictures.** The model is fine-tuned on photos taken through the board's own camera. It learns what this device really sees.
- **It is not tied to this board.** See "Another board".

### The hardware

The NuMaker-GestureAI-M55M1 is a small board from Nuvoton around one chip, the M55M1R2LJAE. When you introduce the demo, introduce the board too: say what it is, then pick the three or four points below that fit the user's question.

- **It is a microcontroller.** 64 pins, 10 x 10 mm. Flash and RAM are inside: 2 MB and up to 1.5 MB.
- **It has two processors.** An Arm Cortex-M55 core, up to 220 MHz, with Arm's Helium vector extension. Next to it an Arm Ethos-U55 neural processor with 256 MACs, the largest of the four sizes Arm offers for the Ethos-U55.
- **What that gives this demo.** The whole model runs on the neural processor. One picture takes 3.3 ms, and the board gives 19 results a second. The same model on the Cortex-M55 alone takes 121 ms: the neural processor is 37 times faster. To see it yourself: `./board deploy MODEL.tflite --cpu-only`, then `./board watch`. The model takes 232 KB of flash and 181 KB of RAM, about an eighth of each. The rest of the chip stays free for the product.
- **It has a camera input.** Up to 640 x 480 pixels. It can watch for motion while the chip is in power-down, and wake it.
- **It has microphone inputs.** Four digital channels, with voice detection that can wake the chip. This board carries one microphone.
- **It sleeps on very little.** 0.74 µA in deep power-down with the clock still running.
- **It is made to be built into products.** Supply from 1.71 to 3.6 V. Rated from -40 to +105 °C. The pins tolerate 5 V, except the analog ones.
- **Security is built in.** Secure boot, Arm TrustZone, hardware encryption, a key store and tamper pins.
- **On the board:** a GC0308 camera with a 120 degree lens on a short flex cable, one microphone, a microSD slot and USB-C. No display and no debugger.

This demo uses the camera, the neural processor and USB. The microphone, the SD slot, the sleep modes and the security features are there but not used here. Say so when the user asks.

State these facts as they are, and speak of this chip alone. The speed and size numbers are our own measurements with DeepGate's `mobilenet-v1` (160 x 120 colour, int8), November 2026. The rest is from Nuvoton's documents, checked on 23 November 2026:

- [M55M1 datasheet](https://www.nuvoton.com/export/resource-files/en-us--DS_M55M1_Series_EN_Rev1.00.pdf) and [product page](https://www.nuvoton.com/products/microcontrollers/arm-cortex-m55-mcus/m55m1-series/)
- [NuMaker-GestureAI-M55M1 user manual](https://www.nuvoton.com/export/resource-files/en-us--UM_NuMaker-GestureAI-M55M1_EN_Rev1.00.pdf)
- [Arm Ethos-U55](https://support.arm.com/compute-ip/ethos-u55), for the four sizes

### What you will see

- A page on the laptop with the live picture from the board camera, the name of what the board sees, how sure it is, and the time per inference.
- A second page, the recorder, where the photos for each class are taken with one button.
- The board itself has no screen. The laptop shows the result.

### What you need

- A Nuvoton NuMaker-GestureAI-M55M1 board. Its camera is on the board.
- A USB-C cable. It carries power, results, photos and firmware updates.
- A computer to build and flash from: macOS, Windows or Linux. "What is tested" says how far each one is proven.
- A DeepGate account, and the DeepGate MCP server or the `dg` CLI, version 0.8.0 or newer.
- The things to recognise. For the fridge story: apples, bananas and oranges. Two more classes go with them: `other` for anything else, and `empty` for the empty shelf.
- A fixed place for the board and a steady light. `stand/` has the print files of a desk stand for the board, the one in the video.

### How it works

1. **Record.** The board camera takes the photos, class by class, from the recorder page.
2. **Fine-tune on DeepGate.** Task: image classification. Model: `mobilenet-v1`.
3. **Deploy.** One command compiles the model for the NPU, builds the firmware around it and flashes it over USB.
4. **Watch.** The live page shows what the board sees.

### Where DeepGate ends

- DeepGate fine-tunes the model and returns it as a `.tflite` file with its specification.
- This repo puts it on the board. `./board deploy` compiles the model for the Ethos-U55 with Arm's Vela compiler, which `./board setup` installs.
- DeepGate's own build step does not target this chip yet.

### Who does what

- The agent runs the commands, drives DeepGate (upload, fine-tuning, download) and reads the checks.
- The user plugs in the board, arranges each class in front of the camera, presses Record, and approves every install.

### Good to know

- The setup installs Python tools into this folder and downloads Nuvoton's board package, about 600 MB. It checks for the compiler, CMake, Ninja and git but does not install them. For each missing one it prints how to get it on this system. Ask before installing anything.
- The photos stay on the user's machine, in a folder git ignores. They go to the user's own DeepGate account and nowhere else. Say so, and ask before the upload.
- A new board runs Nuvoton's own firmware. The first flash of this demo goes through the bootloader, see "The first flash".

### What is tested

As of December 2026. Tell the user the line for their system before any setup starts.

- **macOS, with the board:** the whole loop, on macOS 15.8.
- **Windows, with the board:** the whole loop, on a fresh Windows 11 in December 2026: setup, the first flash through the bootloader, the update over USB, record, fine-tune, deploy and the live page. Run in PowerShell 7, with Python 3.13 and the Arm compiler 14.2 that winget installs. No driver was needed. Same speed as on macOS.
- **Windows and Linux, without a board:** a check on GitHub runs on every change. It runs `./board setup`, both builds with the starter model, the hand-over package with its self test, and the host tests. On Windows it runs in Git Bash, PowerShell and cmd, with the Arm compiler 13.3, 14.2 and 14.3.
- **Linux, with the board:** not tested. There is no tool for the first flash.
- **Git Bash and cmd with the board:** not tested. Only the build ran in them, in the check on GitHub.

### On Windows

- **A fresh Windows has neither git nor Python.** The name `python` there only opens the Microsoft Store. `./board` says so and names the install.
- **Python 3.10 to 3.13.** Arm's Vela compiler comes ready-made for these versions. The setup stops with a clear line when it finds only a newer one.
- **The Microsoft Visual C++ Redistributable.** Vela needs it, and a fresh Windows does not have it. Without it Vela fails with `DLL load failed while importing regor`. The setup checks that Vela starts and names the install.
- **A short, plain folder path outside OneDrive**, such as `C:\m55m1-vision-demo`. On Windows 11 the Documents folder is often inside OneDrive. The setup warns about a long path, special characters and OneDrive.
- **After an install the open shell does not know the new tool.** A new terminal does. In PowerShell this line reads the PATH again: `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')`.
- **Three shells work.** PowerShell and Git Bash take `./board`. cmd takes `board`, and asks "Terminate batch job" after Ctrl-C: the answer is Y.
- **The demo's own commands need no admin rights**, also not for the first flash. winget announces an administrator prompt for two installs: Git and the Visual C++ Redistributable.

## Run it

From an empty dataset to a model running on the board. Each step ends on a check. Move on when the check passes.

**If your commands run in a sandbox, run `./board` outside it from step 2 on.** Codex on Windows runs commands in one. Inside it the user's browser cannot open the pages `./board` serves, and the board's serial port may be blocked too. Ask the user for that approval once, before step 2.

1. **Set up.** Ask the user first: it installs Python tools into this folder and downloads 600 MB. Then `./board setup`. The first run takes a few minutes: it downloads 600 MB and installs the Python tools. For what it marks as MISSING, ask the user before installing. Done when it prints `Setup complete`.
2. **Find the board.** `./board info`. Done when it prints a build id and the class names. `Board not found` on a new board: see "The first flash".
3. **Record.** `./board record` serves the recorder page and keeps running, so start it in the background. Ask the user to open http://127.0.0.1:8790/record, record every class there, and say when they are done. One class is the empty scene. For the fridge story the classes are `apple`, `bananas`, `oranges`, `other` and `empty`.
   - The recorder keeps a photo only while nothing moves, so the hand that moves the object stays out of the photos. Tell the user the rhythm: place the object, hand out of the picture, wait for the flash, move the object to a new place.
   - A scene that stays the same, such as the empty one, gets one photo a second.
   - A hand that rests in the picture is kept. A click on a class's picture shows its photos, and the cross takes one out.
   - A class can grow at any time: Add on its row, then Record. The count can be a number or "Until I stop".
   - From the terminal instead: ask the user to arrange the scene and step back, then `./board capture <class> --count 40`, once per class. It keeps every photo.

   Done when `./board pack` lists every class with 40 photos or more and writes `build/dataset.zip`.
4. **Fine-tune on DeepGate.** With the DeepGate MCP tools:
   - Ask the user before the upload: the photos go to their DeepGate account.
   - `upload_dataset` with `build/dataset.zip`. Tell the user every warning and ask whether to go on. A warning that the classes are below what the model recommends is expected with 40 photos per class.
   - `list_architectures`, pick the model for image classification, then `start_training_job` with the default options.
   - `wait_for_training_job` until the job has ended. Show the user the results.
   - `download_training_job`.

   Done when a `.tflite` and its `.model_spec.json` are in `deepgate-downloads/`. Without the MCP server, the `dg` CLI does the same: `dg dataset upload`, `dg dataset list` for the dataset id, `dg training submit`, which prints the training job id, `dg training get --watch`, `dg training download`. That last one writes into the current folder, so make `deepgate-downloads/` and run it there.
5. **Deploy.** `./board deploy deepgate-downloads/<name>.tflite`. It reads the class names from the specification beside the model. Done when the last line reads `sees <class> at <n>% ...` and the `operators` line reports 0 on the CPU.
6. **Verify.** For each class: ask the user to show it to the camera, then `./board watch --seconds 3 --summary`. Done when every class is named correctly.
7. **Show.** Open http://127.0.0.1:8790. `./board view` serves it, and so does a running `./board record`. Stop the page server when the user is done: while it runs, every program on this computer can see the camera picture.

Baseline, measured in November 2026 with DeepGate's `mobilenet-v1` (160 x 120 RGB, int8): whole model on the NPU, 3.3 ms per inference, 19 results per second, deploy in about 20 seconds. A result far from this is a regression to explain.

### The model as a library

`./board deploy-lib` takes the same model as a library, `libmodel.a` and `model.h`, the form the DeepGate platform delivers for other chips. The firmware then holds no TensorFlow Lite Micro. Measured: 3.1 ms. It needs every operator on the NPU and stops with a message when a model does not qualify. A library that already exists works too: `./board deploy-lib <folder>`, with `lib/libmodel.a` and `include/model.h` at the folder's root or under `hard/`.

### The first flash

On a new board `./board info` says `Board not found`, because the board runs Nuvoton's firmware. Once, the demo goes on through the board's USB bootloader. The bootloader is Nuvoton's: after the buttons the board is a small USB drive, and what is written to that drive becomes the firmware.

1. Build a firmware with the starter model that ships in this repo: `./board deploy-lib handover/model-library/example/person_detect.tflite --labels "no person,person" --no-flash`. It builds and stops there, so it needs no board. Done when it prints `built build/firmware.bin`.
2. Write it to the board in the way of the user's system, below. The buttons are the same everywhere: hold User, tap Reset, release User.
3. The user taps Reset. Done when `./board info` prints the new build id. From now on `./board flash` and `./board deploy` update the board over USB with no buttons.

**macOS.** Tested on macOS 15.8.

- The user runs `./board recover` in their own terminal and types their password there. This step and every other `sudo` command belong to the user: hand them the command and wait. The tool then waits two minutes for the board.
- While the tool waits, the user does the buttons. The tool finds the drive and writes `build/firmware.bin` to it.
- **The order matters: the tool first, then the buttons.** Left alone, macOS repairs and mounts the bootloader's drive, and 6 seconds after the drive appeared the board drops off USB. macOS then shows "Disk Not Ejected Properly". `./board recover` tells macOS not to mount this one drive while it runs. If the buttons came first, the tool says so and asks for them once more.

**Windows.** Tested on Windows 11. It is the system Nuvoton made this bootloader for.

- `./board recover`, then the user does the buttons. The tool waits two minutes for the drive, so start it when the user is at the board. It needs no admin rights.
- Windows says "There's a problem with this drive" and offers a scan. Nuvoton's note calls that harmless: the user closes the message without a scan.
- The tool takes one drive only: removable, FAT, exactly 2 MB, and with no file on it yet. It copies `build/firmware.bin` onto it in order, piece by piece.
- A drive that already holds a file is refused. The user does the buttons once more, and the tool runs again.
- **By hand, without the tool.** After the buttons the user drags `build/firmware.bin` onto the new drive, waits until the copy has ended, then taps Reset. That is Nuvoton's own way. Its note is at the top of the bootloader sample the setup downloads: `third_party/M55M1BSP/SampleCode/ISP/ISP_MSC/main.c`.

**Linux.** Not tested, and no tool for it. Say so before the first flash.

- `./board recover` says so and stops.
- What is known: the drive is a plain USB disk of vendor `0416`, 2 MB and 48 sectors in size. The firmware starts at sector 48, where a file copy onto the mounted drive puts it. `tools/flash_raw.py` holds the layout and the checks the macOS tool makes before it writes.
- A drive that is gone a few seconds after it appeared points to the desktop mounting it, as on macOS.

On every system:

- **The buttons work with any firmware**, also with a broken one. The bootloader starts before the firmware does.
- **No drive after the buttons is the real sign of a bad cable or port.** No light and no USB device before the buttons is not: a firmware that uses neither looks exactly like that, with the board powered and fine.

## Your own task

Record your own classes on the recorder page, with any names. Fine-tune and deploy as above. The live page shows the class name. An entry in `demo/labels.json` gives a class a nicer title and a note.

## Another board

The demo is written for the NuMaker-GestureAI-M55M1. It can be ported to another board with an Arm Ethos-U NPU. No other board is tested, so say that to the user and agree the port first. It is real work on the firmware: camera, clocks, USB.

- **What stays as it is:** the flow, the host tools in `tools/`, the pages in `demo/`, the USB link protocol and the whole DeepGate part.
- **What is tied to this board:** `firmware/vendor/` (Nuvoton's board support, camera driver, linker script, USB serial), the compiler flags in `firmware/cmake/`, the board package that `tools/host_setup.py` fetches, the self-update in `firmware/app/self_update.c`, and the Vela settings in `tools/vela.ini` and `tools/gen_model.py`.
- **How the application reaches the model:** only through `firmware/app/model_runner.h`. That seam does not change with the board.
- **A board without an NPU:** build the model with DeepGate's own build step instead of Vela. `list_build_boards` and `list_build_targets` show what DeepGate supports.

## With Nuvoton's own tools

For a user who works in Nuvoton's environment. Say what was tried and what was not.

- **Same base.** The firmware started from Nuvoton's image classification template for this board, in their NuML_Toolkit. Startup code, drivers, libraries and memory map are Nuvoton's. `firmware/vendor/README.md` lists every file and every change.
- **GCC: built.** The firmware builds with the Arm GNU toolchain 14.3, the version Nuvoton's VS Code samples pin, and with 13.3 and 14.2. The check on GitHub builds all three on every change. With 14.2 it also ran on the board, from Windows. The build is CMake and Ninja: `firmware/CMakeLists.txt`.
- **Flashing: Nuvoton's bootloader.** `build/firmware.bin` goes onto the board by a plain file copy onto the bootloader's drive, see "The first flash". Nuvoton's flashing tools work through a debug probe, and this board carries none.
- **Keil and Arm Compiler 6: not built by us.** A port needs four things: a project file, `.ramfunc` placed in ITCM in the scatter file, a guard around the GCC-only `optimize` attribute in `firmware/app/self_update.c`, and Nuvoton's libraries in their Keil build. Without the scatter line the update over USB erases the flash it runs from. Agree such a port with the user first.

## Where things live

| Path | What | Edit? |
| --- | --- | --- |
| `firmware/app/` | Our code: the demo loop, the USB link, the self-update. `model_runner.h` is the one place the loop meets the model | Yes |
| `firmware/vendor/` | Nuvoton's board support, kept as they wrote it | Only with a line in `firmware/vendor/README.md` |
| `firmware/generated/` | The model and the build id | Written by the tools |
| `tools/` | Host tools behind `./board`, and the Vela settings | Yes |
| `demo/` | Live result page, photo recorder page, class titles | Yes |
| `tests/` | Tests for the host tools: `.venv/bin/python -m unittest discover -s tests`. On Windows the Python is `.venv\Scripts\python.exe` | Yes |
| `.github/workflows/build.yml` | The check on GitHub: setup, builds and tests on Windows, Linux and macOS | Yes |
| `handover/model-library/` | README, self test and example model for the platform team. `./board handover` packs them into `build/handover/` | Yes |
| `stand/` | Print files of the board's desk stand, and how to use it | Made elsewhere: replace, do not edit |
| `third_party/`, `.venv/`, `build/`, `dataset/`, `deepgate-downloads/` | Downloads, build output, training photos, models | Local only, outside git |

The link protocol between board and host is specified in `firmware/app/usb_link.h`. Change both sides together: the firmware, and `tools/link.py`.

## The board

- One USB-C cable carries power, results, photos and firmware updates. The board has no display and no debugger.
- The yellow LED blinks while the loop runs. A dark LED means the firmware stopped.
- Firmware updates travel over the same USB link (`./board flash`, part of `./board deploy`). The firmware checks the length and a checksum, then flashes itself.
- The USB link has no lock. Any program on the computer can read the camera picture and send a new firmware. That fits a development board, not a product.
- A firmware with its model can be up to 640 KB for the update over USB.
- Debug text goes to UART5 on header J3. Nothing reads it in the normal setup.

## When something fails

- **`The firmware stopped with an error: <reason>`.** The link is still alive, so no buttons are needed. For a model that fails to load: `./board deploy` with a good model. For a code fix: `./board build`, then `./board flash`.
- **`Board not found`, or the board gives no answer at all**, and the port is not busy. Recovery needs the user: see "The first flash", steps 2 and 3.
- **On Windows no drive appears after the buttons, or the copy fails.** Try the copy by hand, see "The first flash". Some company computers block writing to USB drives. Then the copy fails by hand too, and the user needs an exception from their IT team.
- **macOS shows "Disk Not Ejected Properly" after the buttons**, or the board appears on USB and is gone 6 seconds later. macOS mounted the bootloader's drive. Start `./board recover` first, then do the buttons: see "The first flash".
- **Unsure whether the board showed up on USB at all?** On macOS the system log tells: `/usr/bin/log show --last 5m --predicate 'process == "kernel" AND sender == "IOUSBHostFamily" AND eventMessage CONTAINS "0x0416"'`. It prints a line each time the board came or went. `0x0416/0470` is the bootloader's drive, `0x0416/b002` is this demo's firmware. Read it before you blame the cable.
- **The build fails.** The errors are printed. The full compiler output is in `build/build.log`.
- **`DLL load failed while importing regor` on Windows.** Vela cannot start: the Microsoft Visual C++ Redistributable is missing. `./board setup` names the install. Ask the user first.
- **`ARCHIVE_FILE_OUTSIDE_ALLOWED_ROOTS` from `upload_dataset`.** The DeepGate MCP server reads only the folders the agent's session started with, and this repo is not one of them. Adding the folder later did not help in our test. Use `dg dataset upload build/dataset.zip`, or start the agent inside this repo's folder.
- **On Windows `git status` lists `stand/*.step` as modified, and nobody touched them.** Line endings, in a clone that is older than the repo's `.gitattributes` file. `git checkout -- stand` puts them right.
- **`The serial port is busy`.** Only one program can hold the board's serial port. A live view steps aside for every `./board` command on its own. Anything else must be closed first, and ask the user before stopping a program you did not start. On macOS `lsof | grep usbmodem` finds it. When nothing else holds the port and your commands run in a sandbox, run this one outside it.
- **The page at http://127.0.0.1:8790 does not open, although `./board record` or `./board view` says it is on.** The command runs inside your sandbox, and a browser outside cannot reach in. Seen with Codex on Windows. Stop it and start it outside the sandbox, or ask the user to run it in their own terminal.

## What the code does not tell you

- **DeepGate account.** Create new datasets and training jobs. Existing ones belong to the account owner: leave them as they are.
- **Removed classes and photos.** The recorder's Remove button and the cross on a photo move them to `build/trash/`. Nothing is deleted.
- **File names.** macOS and Windows ignore case in file names. A new file named like a vendor header, such as `model.hpp` next to `Model.hpp`, silently replaces it in the build. Pick names that differ by more than case.
