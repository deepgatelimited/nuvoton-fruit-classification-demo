# Model library generator for the Nuvoton M55M1

A quantized `.tflite` goes in. `libmodel.a` and `model.h` come out, for the Nuvoton M55M1 with its Arm Ethos-U55 NPU (256 MACs).

- Arm's Vela compiles the model for the NPU.
- `gen_model_lib.py` wraps Vela's output in C source and a header.
- An Arm compiler turns the source into a static library.
- The library holds no TensorFlow Lite Micro. `run_model()` calls Arm's Ethos-U driver directly.

Status, 19 Nov 2026: runs on one board with two image classifiers, built on macOS. Since 7 Dec 2026 the self test also passes on Windows and Linux, in the check on GitHub.

## Run it

Each step ends on a check. Move on when the check passes.

1. **Install.** `pip install -r requirements.txt`, into Python 3.10 or newer. Done when `vela --version` prints `5.2.0`.
2. **Self test.** `python selftest.py`. Done when the last line is `PASS`. Without an Arm compiler it checks the source only, and says so.
3. **Your model.** `python gen_model_lib.py model.tflite --spec model_spec.json --out out`. Done when it prints `operators  all on the NPU` and `out/hard/lib/libmodel.a` exists.

Keep `vela.ini` next to `gen_model_lib.py`. One model takes about a second.

Options:

- `--spec FILE`: the model's `model_spec.json` from the platform. The class names are read from `postprocessing.labels`.
- `--labels a,b,c`: class names, for a model without a spec.
- `--source-only`: write `model.c` and `model.h`, do not compile.
- `--cc`, `--ar`: another compiler and archiver. Default: `arm-none-eabi-gcc`, `arm-none-eabi-ar`.
- `--arena-section NAME`: linker section of the working memory. See "What the firmware must provide".

## What comes out

```
out/
  hard/lib/libmodel.a      the compiled model and run_model()
  hard/include/model.h     the interface
  src/model.c              the generated source
  manifest.json            sizes, Vela flags, compile flags
```

`model.h`:

| Name | What |
|---|---|
| `int run_model(void)` | One inference on the NPU. Returns 0 on success |
| `MODEL_INPUT_BUFFERS[0]`, `MODEL_INPUT_SIZES[0]` | Where to write the input, and its size in bytes |
| `MODEL_OUTPUT_BUFFERS[0]`, `MODEL_OUTPUT_SIZES[0]` | Where to read the result, and its size in bytes |
| `MODEL_ARENA`, `MODEL_ARENA_SIZE` | Working memory. The buffers above sit inside it |
| `MODEL_INPUT_DIMS`, `MODEL_INPUT_RANK` | Input shape, as in the `.tflite` |
| `MODEL_INPUT_SCALE`, `MODEL_INPUT_ZERO_POINT`, `MODEL_INPUT_IS_SIGNED` | Input quantisation |
| `MODEL_OUTPUT_DIMS`, `MODEL_OUTPUT_SCALE`, `MODEL_OUTPUT_ZERO_POINT`, `MODEL_OUTPUT_IS_SIGNED` | The same for the output |
| `MODEL_LABELS`, `MODEL_LABEL_COUNT` | Class names, in output order |
| `MODEL_OUTPUT_IS_LOGITS` | 1: the output holds raw scores and the application applies softmax |

- Input and output share memory. Write the input again before every call.
- `run_model()` and the four buffer tables follow the header of the platform's other targets.
- The rest is new for this chip. See "Open points".

## Where it fits in the platform pipeline

The platform makes a library in three steps today. The script maps onto them like this.

| Platform step | For this chip |
|---|---|
| Generate source | `gen_model_lib.py model.tflite --spec model_spec.json --source-only --out out` |
| Compile library | The worker's compiler on `out/src/model.c`, with `compile_flags` from `out/manifest.json` and `-Iout/hard/include` |
| Package | A zip with exactly `lib/libmodel.a` and `include/model.h` |

- The worker needs Python with `ethos-u-vela`, and a compiler that knows `-mcpu=cortex-m55`.
- The script uses no network.
- It stops with a clear message on a model it cannot handle. The exit code is not 0 then.

## What the firmware must provide

- **Arm's Ethos-U core driver, started.** The library calls `ethosu_reserve_driver`, `ethosu_invoke_v3` and `ethosu_release_driver`.
- **A cache rule for `MODEL_ARENA`.** Write-through, or not cached. Otherwise the NPU reads stale data.
- **A RAM block for `MODEL_ARENA`.** The default section is `.bss.NoInit.activation_buf_sram`. The demo firmware puts it in the chip's 1 MB RAM block. For another firmware, `--arena-section ""` gives a plain `.bss.model_arena`.
- **Flash for the weights.** They are `const` data.

The demo firmware does all of this. With its repo: `./board deploy-lib out` builds, flashes and checks a library folder.

## Limits

- Every operator must run on the NPU. The script stops and names the operators that do not.
- One input and one output, both 8 bit.
- Classification only. The header carries class names, no box decoding yet.
- The Vela settings are fixed for this chip: `ethos-u55-256`, `Shared_Sram`.
- Tested on macOS. Not yet on Linux.

Measured on the board, MobileNetV1 0.25 at 160 x 120: 3.1 ms per inference, 230 KB of flash, 151 KB of working memory.

## Open points

1. Does `model.h` match the header of the DeepGate compiler? One real header from another target would settle it.
2. Which compiler does the build worker use for `-mcpu=cortex-m55`?
3. Where do class names and quantisation live in a platform package: in `model.h`, or in `deepgate_model.h`?
4. The detection part of `model_spec.json`, and which side decodes the boxes.

## The example model

- `example/person_detect.tflite` is the person detection sample of TensorFlow Lite Micro. Licence: Apache-2.0.
- 96 x 96 grey picture in. Two classes out: `no_person`, `person`.
- `example/expected_manifest.json` is what the self test compares with.
- `vela.ini` comes from Arm's Vela. Licence: Apache-2.0.
