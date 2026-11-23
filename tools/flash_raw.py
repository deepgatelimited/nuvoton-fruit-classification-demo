#!/usr/bin/env python3
"""Flash the NuMaker-GestureAI-M55M1 through its USB bootloader on macOS.

Why this exists: the board's bootloader shows up as a USB drive. Windows mounts
it and you drag the .bin onto it. macOS refuses to mount it ("no file system"),
so this script writes the firmware to the same place a file copy would land.

How the bootloader drive is laid out (Nuvoton's ISP_MSC reference bootloader):
  sectors 0..47   emulated FAT12 boot sector, FATs and root directory
  sectors 48..    the chip's 2 MB application flash, byte for byte

Safety: the script only writes to a disk that
  1. hangs off a USB device with Nuvoton's vendor id,
  2. is exactly 2 MB + 48 sectors in size, and
  3. has the expected boot sector.
Anything else and it stops without writing.

Put the board in bootloader mode first: hold User, tap Reset, release User.

Usage:
  tools/flash_raw.py --check                   find the board, write nothing
  sudo tools/flash_raw.py build/firmware.bin   flash
"""
import argparse
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

NUVOTON_VID = 0x0416
SECTOR = 512
DATA_START_SECTOR = 48                    # 2 reserved + 2 x 7 FAT + 32 root directory
APROM_BYTES = 2 * 1024 * 1024
DISK_BYTES = APROM_BYTES + DATA_START_SECTOR * SECTOR


def find_media(node, inside_nuvoton=False):
    """Walk the USB registry tree and yield (bsd_name, size) below Nuvoton devices."""
    if node.get("idVendor") == NUVOTON_VID:
        inside_nuvoton = True
    if inside_nuvoton and node.get("Whole") and "BSD Name" in node:
        yield node["BSD Name"], node.get("Size")
    for child in node.get("IORegistryEntryChildren", []):
        yield from find_media(child, inside_nuvoton)


def locate():
    out = subprocess.run(["/usr/sbin/ioreg", "-r", "-c", "IOUSBHostDevice", "-l", "-w0", "-a"],
                         capture_output=True, check=True).stdout
    if not out.strip():
        return []
    found = []
    for root in plistlib.loads(out):
        found.extend(find_media(root))
    return found


def wait_for_board(seconds):
    print("Looking for the board's bootloader drive (hold User, tap Reset, release User)", end="", flush=True)
    deadline = time.time() + seconds
    while True:
        matches = [(name, size) for name, size in locate() if size == DISK_BYTES]
        if matches:
            print(" found.")
            return matches
        if time.time() > deadline:
            print()
            sys.exit("Timed out. The board is not in bootloader mode.")
        print(".", end="", flush=True)
        time.sleep(0.5)


def check_boot_sector(sector0: bytes):
    le16 = lambda off: int.from_bytes(sector0[off:off + 2], "little")
    expected = {
        "bytes per sector": (le16(11), SECTOR),
        "reserved sectors": (le16(14), 2),
        "number of FATs": (sector0[16], 2),
        "root entries": (le16(17), 512),
        "total sectors": (le16(19), DISK_BYTES // SECTOR),
        "sectors per FAT": (le16(22), 7),
        "signature": (sector0[510:512], b"\x55\xaa"),
    }
    bad = {k: v for k, v in expected.items() if v[0] != v[1]}
    if bad:
        for name, (got, want) in bad.items():
            print(f"  {name}: found {got!r}, expected {want!r}")
        sys.exit("The boot sector does not match the known bootloader layout. Nothing was written.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("firmware", nargs="?", type=Path, help="firmware .bin linked at 0x00100000")
    ap.add_argument("--check", action="store_true", help="only find the board, write nothing")
    ap.add_argument("--wait", type=int, default=60, help="seconds to wait for the board")
    args = ap.parse_args()

    matches = wait_for_board(args.wait)
    if len(matches) != 1:
        sys.exit(f"Expected one bootloader drive, found {len(matches)}. Unplug the others.")
    bsd, size = matches[0]
    raw = f"/dev/r{bsd}"
    print(f"Board bootloader: {raw}, {size} bytes, Nuvoton USB device.")

    if args.check:
        print("Check only. Nothing was written.")
        return
    if args.firmware is None:
        sys.exit("Give the firmware .bin to flash, or use --check.")

    image = args.firmware.read_bytes()
    if not 0 < len(image) <= APROM_BYTES:
        sys.exit(f"Firmware is {len(image)} bytes. It must fit in {APROM_BYTES} bytes of flash.")
    stack, reset = (int.from_bytes(image[i:i + 4], "little") for i in (0, 4))
    if not (0x20000000 <= stack < 0x20400000 and 0x00100000 <= reset < 0x00300000):
        sys.exit(f"This does not look like an M55M1 application image (stack {stack:#x}, reset {reset:#x}).")
    if os.geteuid() != 0:
        sys.exit("Writing to the drive needs admin rights. Run again with sudo.")

    image += b"\xff" * (-len(image) % SECTOR)
    fd = os.open(raw, os.O_RDWR)
    try:
        check_boot_sector(os.pread(fd, SECTOR, 0))
        chunk = 8 * SECTOR
        offset = DATA_START_SECTOR * SECTOR
        for i in range(0, len(image), chunk):
            os.pwrite(fd, image[i:i + chunk], offset + i)
            print(f"\rWriting {min(i + chunk, len(image)) * 100 // len(image)}%", end="", flush=True)
        os.fsync(fd)
    finally:
        os.close(fd)
    print(f"\nWrote {len(image)} bytes to the application flash. Tap Reset on the board to start it.")


if __name__ == "__main__":
    main()
