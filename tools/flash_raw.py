#!/usr/bin/env python3
"""Flash the NuMaker-GestureAI-M55M1 through its USB bootloader on macOS.

Why this exists: the board's bootloader shows up as a USB drive. Windows mounts
it and you drag the .bin onto it. On macOS that fails: macOS "repairs" the drive
and mounts it, and about 6 seconds later the board drops off USB (seen on macOS
15.8). So this script tells macOS not to mount this one drive while it runs, and
writes the firmware to the same place a file copy would land.

Start this script first, then put the board in bootloader mode: hold User, tap
Reset, release User. A drive that macOS mounted before the script ran is not used:
the script asks for the buttons once more.

How the bootloader drive is laid out (Nuvoton's ISP_MSC reference bootloader):
  sectors 0..47   emulated FAT12 boot sector, FATs and root directory
  sectors 48..    the chip's 2 MB application flash, byte for byte

Safety: the script only writes to a disk that
  1. hangs off a USB device with Nuvoton's vendor id,
  2. is exactly 2 MB + 48 sectors in size, and
  3. has the expected boot sector.
Anything else and it stops without writing. Every other disk mounts as usual.

Usage:
  tools/flash_raw.py --check                   find the board, write nothing
  sudo tools/flash_raw.py build/firmware.bin   flash
"""
import argparse
import ctypes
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
DISK_VENDOR = b"nuvoton"                  # the drive's vendor name as macOS reports it, in lower case
MOUNT_DECISION_SECONDS = 3               # macOS asks about mounting 1 to 2 s after the drive appears

BUTTONS = "hold User, tap Reset, release User"


class MountHold:
    """While this object lives, macOS does not mount the board's bootloader drive.

    macOS asks every program that registered with Disk Arbitration before it mounts a
    disk. This one answers "no" for a Nuvoton disk of exactly the bootloader drive's
    size, and "yes" for everything else. Nothing is stored on the Mac.
    """

    _NOT_PERMITTED = 0xF8DA0008           # kDAReturnNotPermitted
    _UTF8 = 0x08000100                    # kCFStringEncodingUTF8
    _SINT64 = 4                           # kCFNumberSInt64Type

    def __init__(self):
        self.refused = set()              # BSD names of the drives this object kept unmounted
        self.active = False
        try:
            self._start()
            self.active = True
        except (OSError, AttributeError, ValueError) as error:
            print(f"Note: could not ask macOS to leave the drive unmounted ({error}).")

    def _start(self):
        p = ctypes.c_void_p
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        da = ctypes.CDLL("/System/Library/Frameworks/DiskArbitration.framework/DiskArbitration")
        libsystem = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        self._callback_type = ctypes.CFUNCTYPE(p, p, p)

        for function, result, arguments in (
            (cf.CFDictionaryGetValue, p, [p, p]),
            (cf.CFGetTypeID, ctypes.c_ulong, [p]),
            (cf.CFStringGetTypeID, ctypes.c_ulong, []),
            (cf.CFNumberGetTypeID, ctypes.c_ulong, []),
            (cf.CFStringGetCString, ctypes.c_bool, [p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]),
            (cf.CFNumberGetValue, ctypes.c_bool, [p, ctypes.c_long, p]),
            (cf.CFStringCreateWithCString, p, [p, ctypes.c_char_p, ctypes.c_uint32]),
            (cf.CFRelease, None, [p]),
            (da.DASessionCreate, p, [p]),
            (da.DASessionSetDispatchQueue, None, [p, p]),
            (da.DARegisterDiskMountApprovalCallback, None, [p, p, self._callback_type, p]),
            (da.DADiskCopyDescription, p, [p]),
            (da.DADiskGetBSDName, ctypes.c_char_p, [p]),
            (da.DADissenterCreate, p, [p, ctypes.c_uint32, p]),
            (libsystem.dispatch_queue_create, p, [ctypes.c_char_p, p]),
        ):
            function.restype = result
            function.argtypes = arguments

        self._cf, self._da = cf, da
        self._key_size = p.in_dll(da, "kDADiskDescriptionMediaSizeKey")
        self._key_vendor = p.in_dll(da, "kDADiskDescriptionDeviceVendorKey")
        self._reason = cf.CFStringCreateWithCString(None, b"Board bootloader drive: left unmounted.", self._UTF8)
        self._callback = self._callback_type(self._approve)      # kept alive with this object
        self._session = da.DASessionCreate(None)
        if not self._session:
            raise OSError("no Disk Arbitration session")
        da.DARegisterDiskMountApprovalCallback(self._session, None, self._callback, None)
        # The answers are given on a queue of their own, so the main thread is free to wait and write.
        da.DASessionSetDispatchQueue(self._session, libsystem.dispatch_queue_create(b"flash_raw.mount_hold", None))

    def _approve(self, disk, _context):
        """Called by macOS before a mount. Returns a refusal for the bootloader drive, else nothing."""
        try:
            cf, da = self._cf, self._da
            description = da.DADiskCopyDescription(disk)
            if not description:
                return None
            try:
                size = ctypes.c_int64(0)
                number = cf.CFDictionaryGetValue(description, self._key_size)
                if number and cf.CFGetTypeID(number) == cf.CFNumberGetTypeID():
                    cf.CFNumberGetValue(number, self._SINT64, ctypes.byref(size))
                vendor = ctypes.create_string_buffer(64)
                text = cf.CFDictionaryGetValue(description, self._key_vendor)
                if text and cf.CFGetTypeID(text) == cf.CFStringGetTypeID():
                    cf.CFStringGetCString(text, vendor, len(vendor), self._UTF8)
            finally:
                cf.CFRelease(description)
            if size.value != DISK_BYTES or DISK_VENDOR not in vendor.value.lower():
                return None
            self.refused.add((da.DADiskGetBSDName(disk) or b"").decode())
            return da.DADissenterCreate(None, self._NOT_PERMITTED, self._reason)
        except Exception:                 # never keep another disk from mounting because of a bug here
            return None


def find_media(node, inside_nuvoton=False):
    """Walk the USB registry tree and yield (bsd_name, size) below Nuvoton devices."""
    if node.get("idVendor") == NUVOTON_VID:
        inside_nuvoton = True
    if inside_nuvoton and node.get("Whole") and "BSD Name" in node:
        yield node["BSD Name"], node.get("Size")
    for child in node.get("IORegistryEntryChildren", []):
        yield from find_media(child, inside_nuvoton)


def locate():
    """The bootloader drives on USB right now, as (bsd_name, size)."""
    out = subprocess.run(["/usr/sbin/ioreg", "-r", "-c", "IOUSBHostDevice", "-l", "-w0", "-a"],
                         capture_output=True, check=True).stdout
    if not out.strip():
        return []
    found = []
    for root in plistlib.loads(out):
        found.extend(find_media(root))
    return [(name, size) for name, size in found if size == DISK_BYTES]


def mount_point(bsd):
    """Where macOS mounted the drive: a path, "" when it is not mounted, None when the drive is gone."""
    result = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", f"/dev/{bsd}"], capture_output=True)
    if result.returncode != 0:
        return None
    try:
        return plistlib.loads(result.stdout).get("MountPoint", "")
    except plistlib.InvalidFileException:
        return None


def wait_for_board(seconds, hold):
    """Wait for one bootloader drive that macOS left unmounted. Returns its (bsd_name, size)."""
    here_before = {name for name, _ in locate()}
    print(f"Waiting for the board's bootloader drive. Now: {BUTTONS}.", end="", flush=True)
    deadline = time.time() + seconds
    told = set()
    while True:
        matches = locate()
        if len(matches) > 1:
            print()
            sys.exit(f"Expected one bootloader drive, found {len(matches)}. Unplug the others.")
        if matches:
            name = matches[0][0]
            # Give macOS time to ask about the mount, so the answer is known before anything is written.
            decided = time.time() + MOUNT_DECISION_SECONDS
            while time.time() < decided and name not in hold.refused:
                time.sleep(0.1)
            where = mount_point(name)
            if where == "" and locate() == matches:
                print(" found.")
                return matches[0]
            if where and name not in here_before and hold.active:
                print()
                sys.exit(f"macOS mounted the drive at {where}, although this tool asked it not to. "
                         "The board drops off USB a few seconds after that. Nothing was written.")
            if where and name not in told:
                told.add(name)
                print(f"\nmacOS has already mounted this drive, so the board is about to leave. "
                      f"Once more: {BUTTONS}.", end="", flush=True)
        else:
            # Gone. The next drive is a new one, even under the same name, and the hold covers it.
            here_before.clear()
            told.clear()
            hold.refused.clear()
        if time.time() > deadline:
            print()
            sys.exit("Timed out. The board is not in bootloader mode.")
        print(".", end="", flush=True)
        time.sleep(0.5)


def image_problem(image: bytes):
    """Why these bytes cannot be an application image for the chip's flash, or None when they can.

    A firmware starts with its stack pointer and its reset address. tools/flash_win.py makes the
    same check before it copies a file to the bootloader's drive.
    """
    if not 0 < len(image) <= APROM_BYTES:
        return f"Firmware is {len(image)} bytes. It must fit in {APROM_BYTES} bytes of flash."
    stack, reset = (int.from_bytes(image[i:i + 4], "little") for i in (0, 4))
    if not (0x20000000 <= stack < 0x20400000 and 0x00100000 <= reset < 0x00300000):
        return f"This does not look like an M55M1 application image (stack {stack:#x}, reset {reset:#x})."
    return None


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
    ap.add_argument("--wait", type=int, default=120, help="seconds to wait for the board")
    args = ap.parse_args()

    image = None
    if not args.check:
        if args.firmware is None:
            sys.exit("Give the firmware .bin to flash, or use --check.")
        image = args.firmware.read_bytes()
        problem = image_problem(image)
        if problem:
            sys.exit(problem)
        if os.geteuid() != 0:
            sys.exit("Writing to the drive needs admin rights. Run again with sudo.")

    hold = MountHold()                    # from here until the script ends
    bsd, size = wait_for_board(args.wait, hold)
    raw = f"/dev/r{bsd}"
    print(f"Board bootloader: {raw}, {size} bytes, Nuvoton USB device.")

    if args.check:
        print("Check only. Nothing was written.")
        return

    image += b"\xff" * (-len(image) % SECTOR)
    try:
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
    except OSError as error:
        print()
        sys.exit(f"The drive stopped answering ({error.strerror}). The firmware on the board is not complete. "
                 f"Run this again, then: {BUTTONS}.")
    print(f"\nWrote {len(image)} bytes to the application flash. Tap Reset on the board to start it.")


if __name__ == "__main__":
    main()
