#!/usr/bin/env python3
"""Turn a quantized .tflite model into a model library for the Nuvoton M55M1 (Ethos-U55, 256 MACs).

Output, in the --out folder (default: ./model_library):
  hard/lib/libmodel.a      the compiled model and run_model()
  hard/include/model.h     what an application needs to call it
  src/model.c              the generated source
  manifest.json            sizes, settings and the compile flags

The library holds no TensorFlow Lite Micro. run_model() hands Vela's command stream
straight to Arm's Ethos-U driver. That works when Vela puts every operator on the NPU.
The script stops with a message for a model that keeps operators on the CPU.

This file stands on its own. It needs Python with ethos-u-vela, the vela.ini next to it,
and an Arm compiler for the last step (skip that step with --source-only).

Usage:
  gen_model_lib.py model.tflite
  gen_model_lib.py model.tflite --spec model_spec.json --out build/model_library
  gen_model_lib.py model.tflite --labels empty,person --source-only

Class names come from --labels, else from --spec, else from <model>.model_spec.json next
to the model. That file is what the DeepGate platform writes for every trained model.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from ethosu.vela.tflite.BuiltinOperator import BuiltinOperator
from ethosu.vela.tflite.Model import Model
from ethosu.vela.tflite.TensorType import TensorType

HERE = Path(__file__).resolve().parent
VELA_INI = HERE / "vela.ini"
SYSTEM_CONFIG = "Ethos_U55_High_End_Embedded"
VELA_FLAGS = [
    "--accelerator-config=ethos-u55-256",
    "--optimise=Performance",
    "--memory-mode=Shared_Sram",
    f"--system-config={SYSTEM_CONFIG}",
]
FLOAT_ABI = "hard"
MAX_LABEL = 48              # characters of a class name: it is printed to the user and to agents

# CPU settings of the M55M1: Cortex-M55 with Helium and a double precision FPU.
CPU_FLAGS = ["-mcpu=cortex-m55", "-mfloat-abi=hard", "-mthumb"]

# Where the demo firmware's linker script puts the model's working memory: the 1 MB RAM block.
DEMO_ARENA_SECTION = ".bss.NoInit.activation_buf_sram"

# The NPU wants 16 bytes, the memory protection unit 32.
ARENA_ALIGN = 32

BUILTIN_NAMES = {v: k for k, v in vars(BuiltinOperator).items() if k.isupper()}


def run_vela(tflite: Path, out_dir: Path, raw: bool) -> None:
    # Vela as a module of this Python: it works wherever this folder is, and from any environment
    # that has ethos-u-vela installed.
    cmd = [sys.executable, "-m", "ethosu.vela", str(tflite), *VELA_FLAGS,
           f"--config={VELA_INI}", f"--output-dir={out_dir}"]
    if raw:
        cmd.append("--output-format=raw")
    done = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace")
    if done.returncode != 0:
        sys.exit(f"Vela failed on {tflite.name}:\n{done.stdout[-2000:]}")


def read_tflite(path: Path) -> dict:
    """Operators and the first input and output of a .tflite file."""
    model = Model.GetRootAsModel(path.read_bytes(), 0)
    graph = model.Subgraphs(0)

    names = []
    for i in range(graph.OperatorsLength()):
        code = model.OperatorCodes(graph.Operators(i).OpcodeIndex())
        builtin = max(code.BuiltinCode(), code.DeprecatedBuiltinCode())
        name = BUILTIN_NAMES.get(builtin, str(builtin))
        names.append(code.CustomCode().decode() if name == "CUSTOM" else name)

    def describe(index, what):
        tensor = graph.Tensors(index)
        if tensor.Type() not in (TensorType.INT8, TensorType.UINT8):
            sys.exit(f"Only 8 bit {what}s are supported. This model's {what} has tensor type {tensor.Type()}.")
        return [tensor.Shape(j) for j in range(tensor.ShapeLength())], tensor.Type() == TensorType.INT8

    if graph.InputsLength() != 1 or graph.OutputsLength() != 1:
        sys.exit("Only models with one input and one output are supported.")
    in_shape, in_signed = describe(graph.Inputs(0), "input")
    out_shape, out_signed = describe(graph.Outputs(0), "output")
    return {"names": names, "input_shape": in_shape, "input_signed": in_signed,
            "output_shape": out_shape, "output_signed": out_signed}


def read_labels(tflite: Path, given: str | None, spec: Path | None) -> list[str]:
    """Class names in model output order."""
    if given:
        labels = [s.strip() for s in given.split(",") if s.strip()]
    else:
        spec = spec or tflite.with_name(tflite.stem + ".model_spec.json")
        if not spec.exists():
            sys.exit(f"No class names. Pass --labels a,b,c or --spec, or put {spec.name} next to the model.")
        labels = json.loads(spec.read_text(encoding="utf-8"))["postprocessing"]["labels"]
    for label in labels:
        if "," in label or not label.isprintable() or len(label) > MAX_LABEL:
            sys.exit(f"Class name {label[:60]!r} is not supported: no commas or control characters, "
                     f"{MAX_LABEL} characters at most.")
    return labels


def read_raw(npz: Path) -> dict:
    """Read Vela's raw output and stop on any memory layout this generator does not handle."""
    raw = np.load(npz, allow_pickle=True)
    layout = {
        "commands": raw["cmd_data"].tobytes(),
        "weights": raw["weight_data"].tobytes(),
        "arena": int(raw["scratch_size"]),
        "input_offset": int(raw["input_offset"][0]),
        "output_offset": int(raw["output_offset"][0]),
        "input_quant": raw["input_quantization"].tolist()[0],
        "output_quant": raw["output_quantization"].tolist()[0],
    }
    # run_model() passes the driver two memory areas: 0 is the weights, 1 is the working memory.
    regions = [int(raw["weight_region"]), int(raw["scratch_region"])]
    io_regions = [int(v) for v in raw["input_region"]] + [int(v) for v in raw["output_region"]]
    if regions != [0, 1] or any(r != 1 for r in io_regions) or int(raw["scratch_fast_size"]) != 0:
        sys.exit("Vela chose a memory layout this generator does not handle: "
                 f"weights in area {regions[0]}, working memory in area {regions[1]}, "
                 f"input and output in {io_regions}, fast scratch of {int(raw['scratch_fast_size'])} bytes.")
    for quant in (layout["input_quant"], layout["output_quant"]):
        if quant["quant_type"] != "per_tensor":
            sys.exit("Input and output must be quantized with one scale per tensor.")
    return layout


def c_array(data: bytes) -> str:
    return "\n".join("    " + ", ".join(f"0x{b:02x}" for b in data[i:i + 16]) + ","
                     for i in range(0, len(data), 16))


def byte_count(shape: list[int]) -> int:
    total = 1
    for d in shape:
        total *= d
    return total


def model_h(source_name, info, layout, labels, logits) -> str:
    arena = (layout["arena"] + ARENA_ALIGN - 1) // ARENA_ALIGN * ARENA_ALIGN
    in_q, out_q = layout["input_quant"], layout["output_quant"]
    in_shape, out_shape = info["input_shape"], info["output_shape"]
    return f"""/* Generated by gen_model_lib.py from {source_name}. Do not edit. */
#ifndef MODEL_H
#define MODEL_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {{
#endif

/*
 * Run the model once on the Ethos-U55.
 * Before the call: write the input into MODEL_INPUT_BUFFERS[0].
 * After the call:  read the result from MODEL_OUTPUT_BUFFERS[0].
 * Input and output share memory, so write the input again before every call.
 * Returns 0 on success.
 *
 * The application must link Arm's Ethos-U driver and start the NPU before the first call.
 */
int run_model(void);

#define MODEL_INPUT_COUNT   1
#define MODEL_OUTPUT_COUNT  1

extern void *const    MODEL_INPUT_BUFFERS[MODEL_INPUT_COUNT];
extern const uint32_t MODEL_INPUT_SIZES[MODEL_INPUT_COUNT];      /* bytes */
extern void *const    MODEL_OUTPUT_BUFFERS[MODEL_OUTPUT_COUNT];
extern const uint32_t MODEL_OUTPUT_SIZES[MODEL_OUTPUT_COUNT];    /* bytes */

/*
 * Working memory. The NPU reads and writes it, and the buffers above sit inside it.
 * A firmware with a data cache must make this area write-through, or keep it out of the cache.
 */
#define MODEL_ARENA_SIZE    {arena}
extern uint8_t MODEL_ARENA[MODEL_ARENA_SIZE];

/* First input. real value = (stored value - zero point) * scale */
#define MODEL_INPUT_RANK        {len(in_shape)}
#define MODEL_INPUT_DIMS        {{ {', '.join(str(d) for d in in_shape)} }}
#define MODEL_INPUT_IS_SIGNED   {1 if info['input_signed'] else 0}       /* 1: int8, 0: uint8 */
#define MODEL_INPUT_SCALE       {float(in_q['scale'][0])!r}f
#define MODEL_INPUT_ZERO_POINT  ({int(in_q['zero_point'][0])})

/* First output. */
#define MODEL_OUTPUT_RANK       {len(out_shape)}
#define MODEL_OUTPUT_DIMS       {{ {', '.join(str(d) for d in out_shape)} }}
#define MODEL_OUTPUT_IS_SIGNED  {1 if info['output_signed'] else 0}
#define MODEL_OUTPUT_SCALE      {float(out_q['scale'][0])!r}f
#define MODEL_OUTPUT_ZERO_POINT ({int(out_q['zero_point'][0])})

/* Classification. 1: the output holds raw scores and the application applies softmax. */
#define MODEL_OUTPUT_IS_LOGITS  {1 if logits else 0}
#define MODEL_LABEL_COUNT       {len(labels)}
extern const char *const MODEL_LABELS[MODEL_LABEL_COUNT];

#ifdef __cplusplus
}}
#endif

#endif /* MODEL_H */
"""


def model_c(source_name, info, layout, labels) -> str:
    label_lines = "\n".join(f"    {json.dumps(label)}," for label in labels)
    return f"""/* Generated by gen_model_lib.py from {source_name}. Do not edit. */
#include <stddef.h>

#include "model.h"

/* Arm's Ethos-U driver. The application links it and starts the NPU. */
struct ethosu_driver;
struct ethosu_driver *ethosu_reserve_driver(void);
void ethosu_release_driver(struct ethosu_driver *drv);
int ethosu_invoke_v3(struct ethosu_driver *drv, const void *custom_data_ptr, const int custom_data_size,
                     const uint64_t *base_addr, const size_t *base_addr_size, const int num_base_addr,
                     void *user_arg);

/* Set MODEL_ARENA_SECTION when compiling to choose the RAM block for the working memory. */
#ifndef MODEL_ARENA_SECTION
#define MODEL_ARENA_SECTION ".bss.model_arena"
#endif

uint8_t MODEL_ARENA[MODEL_ARENA_SIZE] __attribute__((aligned({ARENA_ALIGN}), section(MODEL_ARENA_SECTION)));

void *const    MODEL_INPUT_BUFFERS[MODEL_INPUT_COUNT]   = {{ &MODEL_ARENA[{layout['input_offset']}] }};
const uint32_t MODEL_INPUT_SIZES[MODEL_INPUT_COUNT]     = {{ {byte_count(info['input_shape'])} }};
void *const    MODEL_OUTPUT_BUFFERS[MODEL_OUTPUT_COUNT] = {{ &MODEL_ARENA[{layout['output_offset']}] }};
const uint32_t MODEL_OUTPUT_SIZES[MODEL_OUTPUT_COUNT]   = {{ {byte_count(info['output_shape'])} }};

const char *const MODEL_LABELS[MODEL_LABEL_COUNT] =
{{
{label_lines}
}};

/* What the NPU executes. Written by Vela. */
static const uint8_t s_commands[] __attribute__((aligned(16))) =
{{
{c_array(layout['commands'])}
}};

/* The weights, as Vela packed them. The NPU reads them from flash. */
static const uint8_t s_weights[] __attribute__((aligned(16))) =
{{
{c_array(layout['weights'])}
}};

int run_model(void)
{{
    /* The command stream addresses memory by area: 0 is the weights, 1 is the working memory. */
    const uint64_t base[2] = {{ (uintptr_t)s_weights, (uintptr_t)MODEL_ARENA }};
    const size_t size[2] = {{ sizeof(s_weights), sizeof(MODEL_ARENA) }};
    struct ethosu_driver *drv = ethosu_reserve_driver();
    const int result = ethosu_invoke_v3(drv, s_commands, (int)sizeof(s_commands), base, size, 2, NULL);

    ethosu_release_driver(drv);
    return result;
}}
"""


def compile_flags(arena_section: str) -> list[str]:
    flags = [*CPU_FLAGS, "-O2", "-std=gnu11", "-ffunction-sections", "-fdata-sections"]
    if arena_section:
        flags.append(f'-DMODEL_ARENA_SECTION="{arena_section}"')
    return flags


def build_library(src: Path, include: Path, lib: Path, cc: str, ar: str, flags: list[str]):
    if shutil.which(cc) is None:
        sys.exit(f"Compiler {cc} not found. Install it, name another with --cc, or pass --source-only.")
    obj = src.with_suffix(".o")
    subprocess.run([cc, *flags, "-Wall", "-Werror", f"-I{include}", "-c", str(src), "-o", str(obj)], check=True)
    lib.unlink(missing_ok=True)
    subprocess.run([ar, "rcs", str(lib), str(obj)], check=True)
    obj.unlink()


def clear_outputs(out: Path):
    """Remove an earlier run's files from the output folder. Only what this tool writes: whatever
    else is in the folder stays, so naming a folder that is in use costs nothing."""
    for old in (out / "src", out / FLOAT_ABI):
        shutil.rmtree(old, ignore_errors=True)
    (out / "manifest.json").unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tflite", type=Path, help="quantized int8 .tflite model")
    ap.add_argument("--spec", type=Path, help="the model's model_spec.json (default: <model>.model_spec.json)")
    ap.add_argument("--labels", help="comma separated class names, in model output order (overrides the spec)")
    ap.add_argument("--out", type=Path, default=Path("model_library"), help="output folder (default: ./model_library)")
    ap.add_argument("--source-only", action="store_true", help="write model.c and model.h, do not compile")
    ap.add_argument("--cc", default="arm-none-eabi-gcc", help="C compiler (default: arm-none-eabi-gcc)")
    ap.add_argument("--ar", default="arm-none-eabi-ar", help="archiver (default: arm-none-eabi-ar)")
    ap.add_argument("--arena-section", default=DEMO_ARENA_SECTION,
                    help="linker section for the working memory. The default fits the demo firmware. "
                         "Pass an empty value for a plain .bss section")
    args = ap.parse_args()

    tflite = args.tflite.resolve()
    if not tflite.exists():
        sys.exit(f"No model at {args.tflite}")
    labels = read_labels(tflite, args.labels, args.spec)
    info = read_tflite(tflite)
    # A model that does not end in softmax outputs raw scores. The application then applies softmax.
    logits = info["names"][-1] != "SOFTMAX"
    if info["output_shape"][-1] != len(labels):
        sys.exit(f"The model has {info['output_shape'][-1]} outputs but {len(labels)} class names were given.")

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        # First pass, Vela's normal output: it tells which operators stay on the CPU.
        run_vela(tflite, work, raw=False)
        placed = read_tflite(work / f"{tflite.stem}_vela.tflite")["names"]
        cpu = [n for n in placed if n != "ethos-u"]
        if cpu or placed.count("ethos-u") != 1:
            sys.exit(f"This model cannot be a library without TensorFlow Lite Micro: {len(cpu)} operator(s) "
                     f"stay on the CPU ({', '.join(cpu) or 'none'}), in {placed.count('ethos-u')} NPU block(s).")
        # Second pass, raw output: the command stream, the weights and where the buffers sit.
        run_vela(tflite, work, raw=True)
        layout = read_raw(work / f"{tflite.stem}_vela.npz")

    out = args.out.resolve()
    clear_outputs(out)
    src_dir, inc_dir, lib_dir = out / "src", out / FLOAT_ABI / "include", out / FLOAT_ABI / "lib"
    for d in (src_dir, inc_dir):
        d.mkdir(parents=True)

    (inc_dir / "model.h").write_text(model_h(tflite.name, info, layout, labels, logits), encoding="utf-8")
    (src_dir / "model.c").write_text(model_c(tflite.name, info, layout, labels), encoding="utf-8")
    flags = compile_flags(args.arena_section)
    if not args.source_only:
        lib_dir.mkdir(parents=True)
        build_library(src_dir / "model.c", inc_dir, lib_dir / "libmodel.a", args.cc, args.ar, flags)

    flash = len(layout["commands"]) + len(layout["weights"])
    (out / "manifest.json").write_text(json.dumps({
        "model": tflite.name,
        "target": "Nuvoton M55M1, Ethos-U55 with 256 MACs",
        "vela_flags": VELA_FLAGS,
        "compile_flags": flags,
        "float_abi": FLOAT_ABI,
        "flash_bytes": flash,
        "arena_bytes": layout["arena"],
        "input_shape": info["input_shape"],
        "output_shape": info["output_shape"],
        "labels": labels,
        "output_is_logits": logits,
        "needs": ["Arm Ethos-U core driver: ethosu_reserve_driver, ethosu_invoke_v3, ethosu_release_driver"],
    }, indent=2) + "\n", encoding="utf-8")

    print(f"model      {tflite.name}")
    print(f"input      {info['input_shape']}")
    print(f"classes    {', '.join(labels)}{' (raw scores, softmax in the application)' if logits else ''}")
    print(f"size       {flash / 1024:.0f} KB flash, {layout['arena'] / 1024:.0f} KB working memory")
    print("operators  all on the NPU, no TensorFlow Lite Micro")
    if args.source_only:
        print(f"source     {src_dir / 'model.c'} and {inc_dir / 'model.h'}")
    else:
        print(f"library    {lib_dir / 'libmodel.a'} and {inc_dir / 'model.h'}")


if __name__ == "__main__":
    main()
