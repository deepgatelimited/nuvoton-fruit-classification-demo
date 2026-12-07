#!/usr/bin/env python3
"""Flash the NuMaker-GestureAI-M55M1 through its USB bootloader on Windows.

The board's bootloader shows up as a small USB drive. On Windows a plain file copy onto
that drive is Nuvoton's intended way: what is copied becomes the firmware. This tool makes
that copy, after it has made sure that the file is a firmware and the drive is the board.
It needs no admin rights.

Start this tool, then put the board in bootloader mode: hold User, tap Reset, release User.
Windows may say "There's a problem with this drive". Nuvoton's note calls that harmless:
close the message without a scan.

How the tool knows the drive. All of this must hold, for exactly one drive:
  1. Windows calls it a removable drive,
  2. its file system is FAT,
  3. it has exactly 2 MB of clusters in sectors of 512 bytes: the chip's application flash.
The volume label is not used: any drive can carry any name. A drive that already holds a
file is refused too, see unexpected_files().

How it writes. Nuvoton's sample bootloader erases a flash page when a write reaches the
page's 8 KB border, and answers every read with zeros. So the file goes out in 8 KB pieces,
in order, each one on the drive before the next starts, and the copy is not read back.
The proof is the board itself: tap Reset, then ./board info shows the new build id.

Written from Windows' documentation and from Nuvoton's sample bootloader in
third_party/M55M1BSP/SampleCode/ISP/ISP_MSC/. First run with the board in December 2026, on
Windows 11: the drive was found, 360448 bytes went out, and after Reset the board ran the new
build. The decisions are plain functions with tests in tests/.

Usage:
  tools/flash_win.py --check                 find the board, write nothing
  tools/flash_win.py build/firmware.bin      flash
"""
import argparse
import collections
import ctypes
import os
import shutil
import string
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flash_raw import APROM_BYTES, BUTTONS, SECTOR, image_problem  # noqa: E402

DRIVE_REMOVABLE = 2                     # GetDriveTypeW's answer for a drive that can be pulled out
NO_ERROR_BOXES = 0x0001                 # SEM_FAILCRITICALERRORS: an empty card reader gives an error, not a dialog
PIECE = 8 * 1024                        # one flash page of the chip
FILE_NAME = "firmware.bin"
WINDOWS_OWN = ("system volume information",)      # what a fresh bootloader drive shows, in lower case

# What Windows says about one drive. root is "E:\\", kind is GetDriveTypeW's number.
Drive = collections.namedtuple("Drive", "root kind file_system bytes_per_sector sectors_per_cluster clusters")


def drive_problem(drive):
    """Why this drive cannot be the board's bootloader drive, or None when its facts fit."""
    if drive.kind != DRIVE_REMOVABLE:
        return "it is not a removable drive"
    if not (drive.file_system or "").upper().startswith("FAT"):
        return f"its file system is {drive.file_system or 'unknown'}, not FAT"
    if drive.bytes_per_sector != SECTOR:
        return f"its sectors have {drive.bytes_per_sector} bytes, not {SECTOR}"
    size = drive.clusters * drive.sectors_per_cluster * drive.bytes_per_sector
    if size != APROM_BYTES:
        return f"it has {size} bytes of clusters, not the {APROM_BYTES} of the chip's flash"
    return None


def pick_drive(drives):
    """The bootloader drive among these: (drive, None). None fits: (None, None).

    Several fit: (None, what to tell the user). The tool then stops, because it cannot know
    which of them is the board.
    """
    fitting = [drive for drive in drives if drive_problem(drive) is None]
    if len(fitting) > 1:
        names = ", ".join(drive.root for drive in fitting)
        return None, f"Expected one bootloader drive, found {len(fitting)}: {names}. Unplug the others."
    return (fitting[0] if fitting else None), None


def unexpected_files(names):
    """What the drive's root holds besides Windows' own folder.

    A fresh bootloader drive shows nothing else. A file there means something was copied since
    the buttons were pressed. Windows would put a second copy behind the first, and the
    bootloader would write it to the wrong place in the flash.
    """
    return sorted(name for name in names if name.lower() not in WINDOWS_OWN)


def describe(drive):
    return (f"drive {drive.root} removable, {drive.file_system}, {drive.clusters} clusters of "
            f"{drive.sectors_per_cluster} x {drive.bytes_per_sector} bytes")


def write_firmware(folder, image, progress=None):
    """Copy the image to <folder>/firmware.bin in 8 KB pieces, each one on the drive before the next."""
    with open(os.path.join(folder, FILE_NAME), "wb") as f:
        for start in range(0, len(image), PIECE):
            f.write(image[start:start + PIECE])
            f.flush()
            os.fsync(f.fileno())
            if progress:
                progress(min(start + PIECE, len(image)) * 100 // len(image))


def open_kernel():
    """Windows' kernel32 with the argument types declared, so paths and numbers arrive whole."""
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    numbers = [wintypes.LPDWORD] * 4
    for function, result, arguments in (
        (kernel.SetErrorMode, wintypes.UINT, [wintypes.UINT]),
        (kernel.GetLogicalDrives, wintypes.DWORD, []),
        (kernel.GetDriveTypeW, wintypes.UINT, [wintypes.LPCWSTR]),
        (kernel.GetVolumeInformationW, wintypes.BOOL,
         [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD, wintypes.LPDWORD, wintypes.LPDWORD,
          wintypes.LPDWORD, wintypes.LPWSTR, wintypes.DWORD]),
        (kernel.GetDiskFreeSpaceW, wintypes.BOOL, [wintypes.LPCWSTR] + numbers),
    ):
        function.restype = result
        function.argtypes = arguments
    kernel.SetErrorMode(NO_ERROR_BOXES)
    return kernel


def removable_drives(kernel):
    """The facts of every removable drive Windows shows right now, as Drive tuples.

    Only removable drives are asked for more than their type: a network drive can take long
    to answer. A drive that is not ready yet is left out and seen on the next round.
    """
    from ctypes import wintypes
    drives = []
    present = kernel.GetLogicalDrives()
    for index, letter in enumerate(string.ascii_uppercase):
        if not present & (1 << index):
            continue
        root = f"{letter}:\\"
        kind = kernel.GetDriveTypeW(root)
        if kind != DRIVE_REMOVABLE:
            continue
        file_system = ctypes.create_unicode_buffer(64)
        if not kernel.GetVolumeInformationW(root, None, 0, None, None, None, file_system, len(file_system)):
            continue
        per_cluster, per_sector, free, clusters = (wintypes.DWORD() for _ in range(4))
        if not kernel.GetDiskFreeSpaceW(root, ctypes.byref(per_cluster), ctypes.byref(per_sector),
                                        ctypes.byref(free), ctypes.byref(clusters)):
            continue
        drives.append(Drive(root, kind, file_system.value, per_sector.value, per_cluster.value, clusters.value))
    return drives


def wait_for_board(seconds, look):
    """Wait for exactly one bootloader drive and return it. look() gives the drives of the moment."""
    print(f"Waiting for the board's bootloader drive. Now: {BUTTONS}.", end="", flush=True)
    deadline = time.time() + seconds
    seen, before = [], None
    while True:
        seen = look()
        drive, problem = pick_drive(seen)
        if problem:
            print()
            sys.exit(problem + " Nothing was written.")
        # Windows needs a moment to read a new drive. Use it once it gave the same facts twice.
        if drive is not None and drive == before:
            print(" found.")
            return drive
        before = drive
        if time.time() > deadline:
            print()
            for other in seen:
                if drive_problem(other):
                    print(f"  {describe(other)}: not used, {drive_problem(other)}.")
            sys.exit("Timed out. The board is not in bootloader mode.")
        print(".", end="", flush=True)
        time.sleep(0.5)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("firmware", nargs="?", type=Path, help="firmware .bin linked at 0x00100000")
    ap.add_argument("--check", action="store_true", help="only find the board, write nothing")
    ap.add_argument("--wait", type=int, default=120, help="seconds to wait for the board")
    args = ap.parse_args()

    image = None
    if not args.check:
        if args.firmware is None:
            sys.exit("Give the firmware .bin to flash, or use --check.")
        if not args.firmware.is_file():
            sys.exit(f"No firmware at {args.firmware}. Run ./board build first.")
        image = args.firmware.read_bytes()
        problem = image_problem(image)
        if problem:
            sys.exit(problem)
    if os.name != "nt":
        sys.exit("This tool is for Windows. On macOS the first flash is: ./board recover")

    kernel = open_kernel()
    print('Windows may say "There\'s a problem with this drive". That is harmless: close it without a scan.')
    drive = wait_for_board(args.wait, lambda: removable_drives(kernel))
    print(f"Board bootloader: {describe(drive)}.")

    try:
        extra = unexpected_files(os.listdir(drive.root))
        if extra:
            sys.exit(f"Drive {drive.root} already holds {', '.join(extra)}. A second copy would land in the "
                     f"wrong place in the flash. Nothing was written. Once more: {BUTTONS}. Then run this again.")
        # A fresh bootloader drive counts nothing as used, so the file starts at the flash's first
        # byte. Anything else is worth a line: it is the first thing to look at when the board does
        # not start afterwards.
        used = shutil.disk_usage(drive.root).used
        if used:
            print(f"Note: Windows counts {used} bytes on this drive as used. If the board does not start "
                  f"after Reset: {BUTTONS}, then run this again.")
        if args.check:
            print("Check only. Nothing was written.")
            return
        image += b"\xff" * (-len(image) % SECTOR)
        write_firmware(drive.root, image, lambda percent: print(f"\rWriting {percent}%", end="", flush=True))
    except OSError as error:
        print()
        sys.exit(f"The drive stopped answering ({error.strerror or error}). The firmware on the board is not complete. "
                 f"Run this again, then: {BUTTONS}.")
    print(f"\nWrote {len(image)} bytes to the application flash. Tap Reset on the board to start it.")


if __name__ == "__main__":
    main()
