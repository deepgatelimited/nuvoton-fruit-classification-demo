#!/usr/bin/env python3
"""Turn a quantized .tflite model into the C++ files the firmware compiles.

Steps:
  1. Compile the model for the Ethos-U55 (256 MAC) with Vela.
  2. Write firmware/generated/demo_model.cpp: the compiled model, the class names
     and the list of operators the firmware must register.
  3. Write firmware/generated/demo_model.hpp: sizes and settings for main.cpp.

Usage (./board deploy runs this, then builds and flashes):
  tools/gen_model.py model.tflite
  tools/gen_model.py model.tflite --labels empty,pizza,croissant

A model downloaded from DeepGate comes with <name>.model_spec.json next to it.
The class names are read from there, so --labels is only needed without it.
"""
import argparse
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

from ethosu.vela.tflite.BuiltinOperator import BuiltinOperator
from ethosu.vela.tflite.Model import Model

ROOT = Path(__file__).resolve().parent.parent
GENERATED_DIR = ROOT / "firmware" / "generated"
VELA_INI = ROOT / "tools" / "vela.ini"
SYSTEM_CONFIG = "Ethos_U55_High_End_Embedded"

# Largest channels-first input the firmware has a scratch buffer for (see PHOTO_W, PHOTO_H in main.cpp).
MAX_PLANAR_PIXELS = 160 * 120
MAX_LABEL = 48              # characters of a class name: it is printed to the user and to agents

# TensorFlow Lite Micro registration call for each operator we may meet.
# Anything Vela maps to the NPU shows up as the single custom "ethos-u" operator.
BUILTIN_TO_TFLM = {
    "ADD": "AddAdd",
    "AVERAGE_POOL_2D": "AddAveragePool2D",
    "CONCATENATION": "AddConcatenation",
    "CONV_2D": "AddConv2D",
    "DEPTHWISE_CONV_2D": "AddDepthwiseConv2D",
    "DEQUANTIZE": "AddDequantize",
    "FULLY_CONNECTED": "AddFullyConnected",
    "HARD_SWISH": "AddHardSwish",
    "LOGISTIC": "AddLogistic",
    "MAX_POOL_2D": "AddMaxPool2D",
    "MEAN": "AddMean",
    "MUL": "AddMul",
    "PAD": "AddPad",
    "QUANTIZE": "AddQuantize",
    "RELU": "AddRelu",
    "RELU6": "AddRelu6",
    "RESHAPE": "AddReshape",
    "SOFTMAX": "AddSoftmax",
    "SQUEEZE": "AddSqueeze",
    "TRANSPOSE": "AddTranspose",
}
CUSTOM_TO_TFLM = {"ethos-u": "AddEthosU"}
BUILTIN_NAMES = {v: k for k, v in vars(BuiltinOperator).items() if k.isupper()}


def run_vela(tflite: Path, out_dir: Path) -> tuple[Path, Path]:
    # Vela as a module of this Python, not through its launcher script: the launcher holds the
    # folder's full path and stops working when the folder is moved or renamed.
    cmd = [
        sys.executable, "-m", "ethosu.vela", str(tflite),
        "--accelerator-config=ethos-u55-256",
        "--optimise=Performance",
        f"--config={VELA_INI}",
        "--memory-mode=Shared_Sram",
        f"--system-config={SYSTEM_CONFIG}",
        f"--output-dir={out_dir}",
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    compiled = out_dir / f"{tflite.stem}_vela.tflite"
    summary = out_dir / f"{tflite.stem}_summary_{SYSTEM_CONFIG}.csv"
    return compiled, summary


def read_model(path: Path, need_calls: bool = True):
    buf = path.read_bytes()
    model = Model.GetRootAsModel(buf, 0)
    graph = model.Subgraphs(0)

    calls, names, cpu_ops, npu_ops = [], [], 0, 0
    for i in range(graph.OperatorsLength()):
        code = model.OperatorCodes(graph.Operators(i).OpcodeIndex())
        builtin = max(code.BuiltinCode(), code.DeprecatedBuiltinCode())
        name = BUILTIN_NAMES.get(builtin, str(builtin))
        if name == "CUSTOM":
            custom = code.CustomCode().decode()
            call = CUSTOM_TO_TFLM.get(custom)
            npu_ops += 1
        else:
            custom = None
            call = BUILTIN_TO_TFLM.get(name)
            cpu_ops += 1
        names.append(custom or name)
        if call is None and need_calls:
            sys.exit(f"Operator {custom or name} has no TensorFlow Lite Micro mapping in gen_model.py")
        if call is not None and call not in calls:
            calls.append(call)

    def shape(tensor_index):
        t = graph.Tensors(tensor_index)
        return [t.Shape(j) for j in range(t.ShapeLength())]

    return {
        "bytes": buf,
        "calls": calls,
        "names": names,
        "cpu_ops": cpu_ops,
        "npu_ops": npu_ops,
        "opcode_count": model.OperatorCodesLength(),
        "input_shape": shape(graph.Inputs(0)),
        "output_shape": shape(graph.Outputs(0)),
    }


def arena_bytes(summary: Path) -> int:
    with summary.open() as f:
        row = next(csv.DictReader(f))
    sram = float(row["sram_memory_used"]) * 1024
    # Same headroom rule as Nuvoton's generator: 20 percent, rounded up to 1 KB.
    return (int(sram * 1.2) + 1024) & ~1023


def c_array(data: bytes) -> str:
    lines = []
    for i in range(0, len(data), 16):
        lines.append("    " + ", ".join(f"0x{b:02x}" for b in data[i:i + 16]) + ",")
    return "\n".join(lines)


def write_files(info, labels, arena, source_name, logits):
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    banner = f"/* Generated by tools/gen_model.py from {source_name}. Do not edit. */\n"

    (GENERATED_DIR / "demo_model.hpp").write_text(
        banner
        + "#ifndef GENERATED_DEMO_MODEL_HPP\n#define GENERATED_DEMO_MODEL_HPP\n\n"
        + "/* Tensor arena size: what Vela reports for this model, plus 20 percent. */\n"
        + f"#define ACTIVATION_BUF_SZ ({arena})\n\n"
        + "/* 1: the model outputs raw scores and the firmware applies softmax. */\n"
        + f"#define MODEL_OUTPUT_IS_LOGITS {1 if logits else 0}\n\n"
        + f"#define MODEL_CLASS_COUNT {len(labels)}\n\n"
        + "#include <cstddef>\n#include <cstdint>\n\n"
        + '#include "Model.hpp"\n\n'
        + "extern const char *const g_modelLabels[MODEL_CLASS_COUNT];\n\n"
        + "const uint8_t *GetModelData();\n"
        + "size_t GetModelSize();\n\n"
        + "/* The model, with the TensorFlow Lite Micro operators it needs. */\n"
        + "class DemoModel : public arm::app::Model\n{\nprotected:\n"
        + "    const tflite::MicroOpResolver &GetOpResolver() override;\n"
        + "    bool EnlistOperations() override;\n\n"
        + "private:\n"
        + f"    tflite::MicroMutableOpResolver<{max(info['opcode_count'], 1)}> m_opResolver;\n"
        + "};\n\n"
        + "#endif /* GENERATED_DEMO_MODEL_HPP */\n"
    )

    label_lines = "\n".join(f"    {json.dumps(label)}," for label in labels)
    enlist = "\n".join(f"    this->m_opResolver.{c}();" for c in info["calls"])
    (GENERATED_DIR / "demo_model.cpp").write_text(
        banner
        + '#include "demo_model.hpp"\n#include "BufAttributes.hpp"\n\n'
        + "const char *const g_modelLabels[MODEL_CLASS_COUNT] =\n{\n"
        + label_lines
        + "\n};\n\n"
        + "const tflite::MicroOpResolver &DemoModel::GetOpResolver()\n"
        + "{\n    return this->m_opResolver;\n}\n\n"
        + "bool DemoModel::EnlistOperations()\n{\n"
        + enlist
        + "\n    return true;\n}\n\n"
        + "static const uint8_t s_modelData[] MODEL_TFLITE_ATTRIBUTE =\n{\n"
        + c_array(info["bytes"])
        + "\n};\n\n"
        + "const uint8_t *GetModelData()\n{\n    return s_modelData;\n}\n\n"
        + "size_t GetModelSize()\n{\n    return sizeof(s_modelData);\n}\n"
    )


def read_labels(tflite: Path, given: str | None) -> list[str]:
    """Class names in model output order: from --labels, else from DeepGate's model spec."""
    if given:
        labels = [s.strip() for s in given.split(",") if s.strip()]
    else:
        spec = tflite.with_name(tflite.stem + ".model_spec.json")
        if not spec.exists():
            sys.exit(f"No class names. Pass --labels a,b,c or put {spec.name} next to the model.")
        labels = json.loads(spec.read_text())["postprocessing"]["labels"]
    for label in labels:
        if "," in label or not label.isprintable() or len(label) > MAX_LABEL:
            sys.exit(f"Class name {label[:60]!r} is not supported: no commas or control characters, "
                     f"{MAX_LABEL} characters at most.")
    return labels


def check_input(shape: list[int]):
    """Stop here, with a clear message, on a model the firmware cannot feed."""
    if len(shape) != 4 or shape[0] != 1:
        sys.exit(f"Model input {shape} is not supported. Expected one image: [1, rows, cols, channels] "
                 "or [1, channels, rows, cols].")
    planar = shape[1] <= 4 < shape[3]
    channels = shape[1] if planar else shape[3]
    if planar and (channels != 3 or shape[2] * shape[3] > MAX_PLANAR_PIXELS):
        sys.exit(f"Model input {shape} is not supported. A channels-first model must be RGB "
                 f"and at most {MAX_PLANAR_PIXELS} pixels (160 x 120).")
    if not planar and channels not in (1, 3):
        sys.exit(f"Model input {shape} is not supported. Expected 1 or 3 channels.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tflite", type=Path, help="quantized int8 .tflite model")
    ap.add_argument("--labels", help="comma separated class names, in model output order "
                                     "(default: read from <model>.model_spec.json)")
    args = ap.parse_args()

    tflite = args.tflite.resolve()
    if not tflite.exists():
        sys.exit(f"No model at {args.tflite}")
    labels = read_labels(tflite, args.labels)

    # A model that does not end in softmax outputs raw scores. The firmware then applies softmax.
    logits = read_model(tflite, need_calls=False)["names"][-1] != "SOFTMAX"

    work = ROOT / "build" / "vela"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    compiled, summary = run_vela(tflite, work)
    info = read_model(compiled)
    check_input(info["input_shape"])
    classes = info["output_shape"][-1]
    if classes != len(labels):
        sys.exit(f"The model has {classes} outputs but {len(labels)} class names were given.")

    arena = arena_bytes(summary)
    write_files(info, labels, arena, tflite.name, logits)

    total = info["cpu_ops"] + info["npu_ops"]
    print(f"model      {tflite.name}")
    print(f"input      {info['input_shape']}")
    print(f"classes    {', '.join(labels)}{' (raw scores, softmax in firmware)' if logits else ''}")
    print(f"size       {len(info['bytes']) / 1024:.0f} KB flash, {arena / 1024:.0f} KB tensor arena")
    print(f"operators  {total} after Vela: {info['npu_ops']} NPU block(s), {info['cpu_ops']} on the CPU")
    if info["cpu_ops"]:
        cpu = [n for n in info["names"] if n != "ethos-u"]
        print(f"on the CPU {', '.join(cpu)}")


if __name__ == "__main__":
    main()
