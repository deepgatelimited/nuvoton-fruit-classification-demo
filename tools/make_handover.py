#!/usr/bin/env python3
"""Pack the model library generator for the platform team.

Output: build/handover/m55m1-model-library/ and the same folder as a zip.

The files in the repo stay the single source:
  tools/gen_model_lib.py, tools/vela.ini   the generator and its Vela settings
  handover/model-library/                  README, self test and the example model

Standard library only.
"""
import os
import shutil
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from board import ROOT, remove_tree, this_system  # noqa: E402

NAME = "m55m1-model-library"
LEFT_OUT = (".DS_Store", "__pycache__")


def pack(root):
    """Fill build/handover/ and return the zip's path."""
    out = os.path.join(root, "build", "handover")
    folder = os.path.join(out, NAME)
    archive = folder + ".zip"

    remove_tree(folder)
    if os.path.exists(archive):
        os.remove(archive)
    os.makedirs(out, exist_ok=True)
    shutil.copytree(os.path.join(root, "handover", "model-library"), folder,
                    ignore=shutil.ignore_patterns(*LEFT_OUT))
    for name in ("gen_model_lib.py", "vela.ini"):
        shutil.copy(os.path.join(root, "tools", name), folder)

    # The zip holds the folder itself, so it unpacks to m55m1-model-library/.
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(folder, NAME)
        for here, folders, files in os.walk(folder):
            folders.sort()
            for name in sorted(folders) + sorted(files):
                path = os.path.join(here, name)
                z.write(path, NAME + "/" + os.path.relpath(path, folder).replace(os.sep, "/"))
    return archive


def check_command(system):
    """The self test, started from the repo's folder with the Python that has the tools.

    A plain "python" has none of them on a fresh machine. Forward slashes: PowerShell and Git Bash
    both take them.
    """
    python = ".venv/Scripts/python.exe" if system == "windows" else ".venv/bin/python"
    return f"{python} build/handover/{NAME}/selftest.py"


def main():
    archive = pack(ROOT)
    print(f"wrote build/handover/{NAME}.zip, {os.path.getsize(archive) // 1024} KB")
    print(f"check it with: {check_command(this_system())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
