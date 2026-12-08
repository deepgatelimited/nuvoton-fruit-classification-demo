#!/usr/bin/env python3
"""Talk to the demo board over its USB serial link.

  ./board info                          build, model input size and class names
  ./board watch                         print live results
  ./board snap photo.png                save one colour photo from the board camera
  ./board capture pizza --count 40      save training photos to dataset/pizza/
  ./board flash                         send build/firmware.bin to the board; it flashes itself

The packet format is described in firmware/app/usb_link.h.
"""
import argparse
import os
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path

import serial
from serial.tools import list_ports
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pack_dataset import CLASS_NAME_RULE, clean_class_name, highest_photo_number  # noqa: E402

NUVOTON_VID = 0x0416
DEMO_PID = 0xB002                   # this demo's firmware, see firmware/vendor/Device/VCOM/vcom_serial.h
MAGIC = b"DGLK"
ROOT = Path(__file__).resolve().parent.parent

# Only one program can hold the board's serial port. A tool that needs it writes its process id
# to this file. Every live view (tools/view.py) then lets go of the port, whichever folder it was
# started from. The file sits in the user's temporary folder for that reason.
LOCK_FILE = Path(tempfile.gettempdir()) / "m55m1-demo-link.lock"
LOCK_TRIES = 10                     # Windows refuses to change a file in the instant another program
LOCK_TRY_SECONDS = 0.05             # has it open. The live view reads the lock file many times a second.
UPDATE_MAX_BYTES = 640 * 1024       # the firmware's limit for an update over USB (firmware/app/self_update.c)


def with_patience(action):
    """Run a change to the lock file. Refused by Windows because of a reader: try again for half a second."""
    for _ in range(LOCK_TRIES - 1):
        try:
            return action()
        except PermissionError:
            time.sleep(LOCK_TRY_SECONDS)
    return action()


def write_lock(text: str):
    """Put this text in the lock file. Never through a link another user may have planted."""
    no_follow = getattr(os, "O_NOFOLLOW", 0)        # Windows has no such flag: look before opening there
    if not no_follow and LOCK_FILE.is_symlink():
        raise OSError(f"{LOCK_FILE} is a link, not a file. Remove it and try again.")
    fd = os.open(LOCK_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | no_follow, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def claim_port():
    """Write this process into the lock file. Every live view then lets go of the serial port."""
    with_patience(lambda: write_lock(f"{os.getpid()}\n"))


def release_port():
    """Give the port back: remove the lock file. Where it cannot be removed, empty it.

    An empty lock file claims nothing, see port_is_claimed(). A lock that can be neither removed
    nor emptied is left: its claim ends with this process.
    """
    try:
        with_patience(lambda: LOCK_FILE.unlink(missing_ok=True))
    except OSError:
        try:
            with_patience(lambda: write_lock(""))
        except OSError:
            pass


def process_alive(pid: int) -> bool:
    """True while a process with this id exists.

    On Windows os.kill would end that process, whatever the signal, so the system is asked instead.
    The Windows branch is written from the documentation. It ran in the first Windows test, in
    December 2026: a live view stepped aside for ./board info and went on afterwards.
    """
    if pid <= 0:            # not a process. To os.kill such a number means a whole group of them
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        query_limited, still_active = 0x1000, 259
        kernel = ctypes.WinDLL("kernel32")
        # Declared, so a handle is not cut to 32 bits on its way in and out.
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, wintypes.LPDWORD]
        kernel.GetExitCodeProcess.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(query_limited, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == still_active
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)     # signal 0 only checks that the process exists
        return True
    except OSError:
        return False


def firmware_problem(image: bytes) -> str | None:
    """Why this file cannot be an application image for the M55M1, or None when it can.

    A firmware starts with its stack pointer and its reset address. The same check guards the
    recovery path in tools/flash_raw.py. Without it, any file sent by mistake would replace the
    running firmware, and the board would need the buttons and ./board recover again.
    """
    if not 8 <= len(image) <= UPDATE_MAX_BYTES:
        return f"it is {len(image)} bytes; a firmware for the update over USB has up to {UPDATE_MAX_BYTES // 1024} KB"
    stack, reset = (int.from_bytes(image[i:i + 4], "little") for i in (0, 4))
    if not (0x20000000 <= stack < 0x20400000 and 0x00100000 <= reset < 0x00300000):
        return f"it does not start like an M55M1 firmware (stack {stack:#x}, reset {reset:#x})"
    return None


def port_is_claimed() -> bool:
    """True while a tool holds the port. A claim left behind by a killed tool does not count.

    Neither does a lock file that is empty or cannot be read: a tool that could not remove its
    lock on Windows empties it instead.
    """
    try:
        return process_alive(int(LOCK_FILE.read_text().strip()))
    except (OSError, ValueError):
        return False


def board_ports(ports=None) -> list[str]:
    """The serial ports of boards that run this demo's firmware.

    Vendor and product id must both match: other Nuvoton devices on the same computer, a debug
    probe or another board, are not ours.
    """
    if ports is None:
        ports = list_ports.comports()
    return [p.device for p in ports if p.vid == NUVOTON_VID and p.pid == DEMO_PID]


def find_port_or_none():
    ports = board_ports()
    return ports[0] if len(ports) == 1 else None


def find_port() -> str:
    ports = board_ports()
    if not ports:
        sys.exit("Board not found. Is it plugged in and running the demo firmware?")
    if len(ports) > 1:
        sys.exit(f"More than one Nuvoton serial port found: {', '.join(ports)}")
    return ports[0]


class Link:
    def __init__(self, port: str | None = None):
        self.ser = serial.Serial(port or find_port(), 115200, timeout=0.05)
        self.buf = bytearray()

    def close(self):
        self.ser.close()

    def send(self, command: bytes):
        self.ser.write(command)
        self.ser.flush()

    def packets(self, seconds: float):
        """Yield (type, payload) until the time is up."""
        deadline = time.time() + seconds
        while True:
            # Hand out everything already received before waiting for more.
            while True:
                start = self.buf.find(MAGIC)
                if start < 0:
                    del self.buf[:max(0, len(self.buf) - 3)]
                    break
                if start:
                    del self.buf[:start]
                if len(self.buf) < 12:
                    break
                kind = chr(self.buf[4])
                length = struct.unpack_from("<I", self.buf, 8)[0]
                if length > 4_000_000:          # corrupt header, skip this magic
                    del self.buf[:4]
                    continue
                if len(self.buf) < 12 + length:
                    break
                payload = bytes(self.buf[12:12 + length])
                del self.buf[:12 + length]
                yield kind, payload
            if time.time() >= deadline:
                return
            self.buf += self.ser.read(max(1, self.ser.in_waiting))

    def wait_for_any(self, kinds: str, seconds: float = 3.0):
        """First packet whose type is one of the given letters, as (type, payload)."""
        for k, payload in self.packets(seconds):
            if k in kinds:
                return k, payload
        return None, None

    def wait_for(self, kind: str, seconds: float = 3.0):
        for k, payload in self.packets(seconds):
            if k == kind:
                return payload
        return None

    def info(self, or_exit: bool = True):
        """What the board runs. None (or exit) when it does not answer or stopped on an error."""
        self.send(b"n")
        kind, payload = self.wait_for_any("NE")
        if kind != "N":
            if or_exit and kind == "E":
                sys.exit(f"The firmware stopped with an error: {payload.decode(errors='replace')}\n"
                         "The board still accepts updates: ./board deploy MODEL.tflite, or ./board build and ./board flash")
            if or_exit:
                sys.exit("The board did not answer. Is the firmware running?")
            return None
        # "build=<id> w=<cols> h=<rows> c=<channels> labels=<a>,<b>": the labels come last and may hold spaces.
        head, _, labels = payload.decode().partition(" labels=")
        fields = dict(part.split("=", 1) for part in head.split(" "))
        return {
            "build": fields.get("build", "unknown"),
            "width": int(fields["w"]),
            "height": int(fields["h"]),
            "channels": int(fields["c"]),
            "labels": labels.split(","),
        }

    def frame(self, model_view: bool = False, preview: bool = False) -> Image.Image:
        """One camera frame: a colour training photo, what the model sees, or a full size preview."""
        self.send(b"p" if preview else b"f" if model_view else b"c")
        payload = self.wait_for("I")
        if payload is None:
            sys.exit("No frame arrived from the board.")
        return decode_image(payload)


def decode_image(payload: bytes) -> Image.Image:
    """Image packet payload to a picture. Channel count 1 is grey, 2 is RGB565, 3 is RGB888."""
    width, height, channels = struct.unpack_from("<HHB", payload, 0)
    pixels = payload[8:8 + width * height * channels]
    if channels == 2:
        return Image.frombytes("RGB", (width, height), pixels, "raw", "BGR;16")
    return Image.frombytes("L" if channels == 1 else "RGB", (width, height), pixels)


def parse_result(payload: bytes) -> dict:
    index, classes, score, infer_us, frame_no = struct.unpack_from("<HHfII", payload, 0)
    return {
        "label": payload[16:].decode(errors="replace"),
        "index": index,
        "classes": classes,
        "score": score,
        "infer_ms": infer_us / 1000,
        "frame": frame_no,
    }


def cmd_info(link, args):
    info = link.info()
    print(f"firmware     build {info['build']}")
    print(f"model input  {info['width']} x {info['height']}, {info['channels']} channel(s)")
    print(f"classes      {', '.join(info['labels'])}")


def cmd_watch(link, args):
    link.send(b"n")     # any command tells the board a host is reading
    results = [parse_result(payload) for kind, payload in link.packets(args.seconds) if kind == "R"]
    if not results:
        sys.exit("No results arrived.")
    if args.summary:
        # The class most results agree on, as one line.
        counts = {}
        for r in results:
            counts[r["label"]] = counts.get(r["label"], 0) + 1
        label = max(counts, key=counts.get)
        scores = [r["score"] for r in results if r["label"] == label]
        print(f"sees {label} at {sum(scores) / len(scores) * 100:.0f}% "
              f"({counts[label]} of {len(results)} results), "
              f"{results[-1]['infer_ms']:.1f} ms per inference, "
              f"{len(results) / args.seconds:.0f} results per second")
        return
    for r in results:
        print(f"{r['label']:<16} {r['score'] * 100:5.1f}%   {r['infer_ms']:6.2f} ms   frame {r['frame']}")
    print(f"{len(results)} results in {args.seconds:.0f} s")


def cmd_snap(link, args):
    image = link.frame(model_view=args.model_view, preview=args.preview)
    if args.scale > 1:
        image = image.resize((image.width * args.scale, image.height * args.scale), Image.NEAREST)
    args.file.parent.mkdir(parents=True, exist_ok=True)
    image.save(args.file)
    print(f"saved {args.file} ({image.width} x {image.height})")


def cmd_capture(link, args):
    label = clean_class_name(args.label)
    if label is None:
        sys.exit(CLASS_NAME_RULE)
    folder = args.out / label
    folder.mkdir(parents=True, exist_ok=True)
    start = highest_photo_number(folder)
    for i in range(args.count):
        image = link.frame()
        image.save(folder / f"{label}_{start + i + 1:04d}.png")
        if sys.stdout.isatty():
            print(f"\r{label}: {i + 1}/{args.count}", end="", flush=True)
        time.sleep(args.interval)
    if sys.stdout.isatty():
        print()
    print(f"saved {args.count} photos to {folder} ({start + args.count} in total)")


def wait_for_port(seconds: float, present: bool = True) -> bool:
    """Wait until the board's serial port is there (or, with present=False, gone)."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if bool(board_ports()) == present:
            return True
        time.sleep(0.2)
    return False


def board_answers(link, seconds: float) -> bool:
    """True once the firmware answers an info request. A firmware that stopped on an error
    answers with an error packet and still accepts an update."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        link.send(b"n")
        if link.wait_for_any("NE", 1.0)[0] is not None:
            return True
    return False


def send_image(link, image: bytes, crc: int):
    """Transfer the image. Returns None when the board accepted it, or the reason it did not."""
    link.send(b"U" + struct.pack("<II", len(image), crc))
    kind, payload = link.wait_for_any("UE", 5)
    if kind == "E":
        return f"refused: {payload.decode()}"
    if kind != "U" or not payload.startswith(b"ready"):
        return "no answer to the update request"
    # The board reports its USB packet size. Send less than that per write: a short write always
    # travels as one USB packet. The Mac sometimes splits a full size write in two (seen: 384 + 128
    # bytes), and the board loses the second part when it arrives right behind the first.
    chunk = max(1, struct.unpack_from("<I", payload, 5)[0] // 2)

    sent = 0
    while sent < len(image):
        n = min(chunk, len(image) - sent)
        link.send(image[sent:sent + n])
        # The Mac may split one write into several USB packets. The board acknowledges each one
        # with its running total, so wait until the total covers this chunk.
        while True:
            kind, payload = link.wait_for_any("AE", 5)
            if kind == "E":
                return f"stopped after {sent} of {len(image)} bytes: {payload.decode()}"
            if kind != "A" or struct.unpack("<I", payload)[0] > sent + n:
                return f"lost contact after {sent} of {len(image)} bytes"
            if struct.unpack("<I", payload)[0] == sent + n:
                break
        sent += n
        if sys.stdout.isatty():     # a progress line only helps a person watching
            print(f"\rsending {sent * 100 // len(image)}%", end="", flush=True)
    if sys.stdout.isatty():
        print()

    # The board checks the CRC, says "flashing" and restarts. If it restarts before we
    # read that last message, the serial port just disappears, which is also fine.
    try:
        kind, payload = link.wait_for_any("UE", 10)
    except (serial.SerialException, OSError):
        return None
    if kind == "E":
        return f"image rejected: {payload.decode()}"
    return None


def cmd_flash(link, args):
    """Send a new firmware to the running firmware. It checks it, flashes itself and restarts."""
    if not args.firmware.exists():
        sys.exit(f"No firmware at {args.firmware}. Run ./board build first.")
    image = args.firmware.read_bytes()
    problem = firmware_problem(image)
    if problem:
        sys.exit(f"Not sent: {args.firmware.name} is not a firmware for this board, {problem}.")
    image += b"\xff" * (-len(image) % 4)
    crc = zlib.crc32(image) & 0xFFFFFFFF
    started = time.time()

    for attempt in range(1, 4):
        if not board_answers(link, 12):
            sys.exit("The board does not answer. Its firmware is too old or stuck.\n"
                     "Use the manual way once: run ./board recover, then hold User, tap Reset, release User")
        problem = send_image(link, image, crc)
        if problem is None:
            break
        print(f"attempt {attempt}: {problem}. The old firmware is still running.")
    else:
        sys.exit("The update failed three times. Nothing was changed on the board.")

    print("image accepted, the board is flashing itself")
    try:
        link.close()
    except Exception:
        pass

    # The board keeps its USB port for a few seconds while it rewrites its flash, then restarts.
    wait_for_port(30, present=False)
    if not wait_for_port(40):
        sys.exit("The board did not come back. Recover with: ./board recover, then hold User, tap Reset, release User")
    info = None
    for _ in range(5):
        time.sleep(0.5)
        try:
            info = Link(args.port).info()
            break
        except (serial.SerialException, OSError):
            continue
    if info is None:
        sys.exit("The board came back but does not answer. Check it with: ./board info")
    stamp = ROOT / "build" / "build_id.txt"
    expected = stamp.read_text().strip() if stamp.exists() else None
    took = time.time() - started
    if expected and info["build"] != expected and args.firmware == ROOT / "build" / "firmware.bin":
        sys.exit(f"The board runs build {info['build']}, expected {expected}.")
    print(f"done in {took:.0f} s. The board now runs build {info['build']}.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="serial port, found automatically when omitted")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("info").set_defaults(run=cmd_info)

    p = sub.add_parser("watch")
    p.add_argument("--seconds", type=float, default=10)
    p.add_argument("--summary", action="store_true", help="print one line instead of every result")
    p.set_defaults(run=cmd_watch)

    p = sub.add_parser("snap")
    p.add_argument("file", type=Path)
    p.add_argument("--scale", type=int, default=1, help="enlarge the saved image by this factor")
    p.add_argument("--model-view", action="store_true", help="save the frame exactly as the model sees it")
    p.add_argument("--preview", action="store_true", help="save the full size camera frame")
    p.set_defaults(run=cmd_snap)

    p = sub.add_parser("capture")
    p.add_argument("label", help="class name, also the folder name")
    p.add_argument("--count", type=int, default=40)
    p.add_argument("--interval", type=float, default=0.25, help="seconds between photos")
    p.add_argument("--out", type=Path, default=ROOT / "dataset")
    p.set_defaults(run=cmd_capture)

    p = sub.add_parser("flash")
    p.add_argument("firmware", nargs="?", type=Path, default=ROOT / "build" / "firmware.bin")
    p.set_defaults(run=cmd_flash)

    args = ap.parse_args()

    # Ask the live view, if it is running, to let go of the serial port while we work.
    claim_port()
    time.sleep(0.6)
    link = None
    try:
        link = Link(args.port)
        args.run(link, args)
    except serial.SerialException:
        sys.exit("The serial port is busy, or the board was unplugged.\n"
                 "Only one program can talk to the board at a time. Close the other one "
                 "(another ./board command, a serial monitor) and try again.\n"
                 "Run by an AI agent? Its sandbox may block the port as well: "
                 "run this command outside the sandbox.")
    finally:
        try:
            if link is not None:
                link.close()
        except Exception:
            pass
        release_port()


if __name__ == "__main__":
    main()
