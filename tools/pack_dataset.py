#!/usr/bin/env python3
"""Check the training photos and zip them for DeepGate.

  tools/pack_dataset.py                 dataset/ -> build/dataset.zip

DeepGate expects a zip with one folder per class. It needs at least two classes
and at least 20 pictures per class.
"""
import argparse
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXTENSIONS = {".png", ".jpg", ".jpeg"}
MIN_CLASSES = 2
MIN_PER_CLASS = 20

# A class name is also a folder name and a label in the model.
CLASS_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
CLASS_NAME_RULE = "Use letters, digits, - and _ for the class name, 32 at most."


def clean_class_name(text: str) -> str | None:
    """A class name as typed, in the form it is stored. None when it cannot be one."""
    name = re.sub(r"\s+", "_", text.strip().lower())
    return name if CLASS_NAME.fullmatch(name) else None


def highest_photo_number(folder: Path) -> int:
    """The highest number in the folder's photo names, 0 for none. New photos count on from here, so a
    photo that was taken out never gets its name reused and nothing is overwritten."""
    numbers = [int(m.group(1)) for f in folder.iterdir() if (m := re.search(r"_(\d+)\.\w+$", f.name))]
    return max(numbers, default=0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", type=Path, default=ROOT / "dataset", help="folder with one sub folder per class")
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "dataset.zip")
    args = ap.parse_args()

    if not args.dataset.is_dir():
        sys.exit(f"No photos yet at {args.dataset}. Take some with: ./board capture CLASS")

    classes = {}
    for folder in sorted(p for p in args.dataset.iterdir() if p.is_dir()):
        photos = sorted(f for f in folder.iterdir() if f.suffix.lower() in EXTENSIONS)
        if photos:
            classes[folder.name] = photos

    problems = []
    if len(classes) < MIN_CLASSES:
        problems.append(f"found {len(classes)} class(es), DeepGate needs at least {MIN_CLASSES}")
    for name, photos in classes.items():
        print(f"{name:<16} {len(photos)} photos")
        if len(photos) < MIN_PER_CLASS:
            problems.append(f"class {name} has {len(photos)} photos, DeepGate needs at least {MIN_PER_CLASS}")
    if problems:
        sys.exit("Not packed: " + "; ".join(problems) + ".")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, photos in classes.items():
            for photo in photos:
                z.write(photo, f"{name}/{photo.name}")
    total = sum(len(p) for p in classes.values())
    print(f"packed {total} photos in {len(classes)} classes: {args.out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
