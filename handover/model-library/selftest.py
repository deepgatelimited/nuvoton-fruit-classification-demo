#!/usr/bin/env python3
"""Check that the generator works on this machine.

Runs gen_model_lib.py on the example model and compares the result with
example/expected_manifest.json. The last line is PASS or FAIL.

  python selftest.py
  python selftest.py --cc arm-zephyr-eabi-gcc --ar arm-zephyr-eabi-ar
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / "example" / "person_detect.tflite"
EXPECTED = HERE / "example" / "expected_manifest.json"
EXAMPLE_LABELS = "no_person,person"

# These must come out the same on every machine.
SAME = ["flash_bytes", "arena_bytes", "input_shape", "output_shape", "labels", "output_is_logits"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cc", default="arm-none-eabi-gcc", help="C compiler (default: arm-none-eabi-gcc)")
    ap.add_argument("--ar", default="arm-none-eabi-ar", help="archiver (default: arm-none-eabi-ar)")
    args = ap.parse_args()

    results = []

    def check(name: str, ok: bool, detail: str = ""):
        print(f"{'ok  ' if ok else 'FAIL'}  {name}" + (f": {detail}" if detail and not ok else ""))
        results.append(ok)

    have_compiler = shutil.which(args.cc) is not None

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out"
        cmd = [sys.executable, str(HERE / "gen_model_lib.py"), str(EXAMPLE), "--labels", EXAMPLE_LABELS,
               "--out", str(out), "--cc", args.cc, "--ar", args.ar]
        if not have_compiler:
            cmd.append("--source-only")
        run = subprocess.run(cmd, capture_output=True, text=True)
        check("generator runs", run.returncode == 0, (run.stdout + run.stderr).strip()[-800:])

        if run.returncode == 0:
            got = json.loads((out / "manifest.json").read_text())
            want = json.loads(EXPECTED.read_text())
            for key in SAME:
                check(f"manifest {key}", got.get(key) == want[key], f"got {got.get(key)}, expected {want[key]}")
            check("model.h written", (out / "hard" / "include" / "model.h").exists())
            check("model.c written", (out / "src" / "model.c").exists())
            if have_compiler:
                check("libmodel.a built", (out / "hard" / "lib" / "libmodel.a").exists())

    if not have_compiler:
        print(f"note  no compiler named {args.cc} on this machine. Source checked, library not compiled.")
    print("PASS" if all(results) else "FAIL")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
