#!/usr/bin/env python3
"""Live view and photo recorder. The board has no display, so the laptop shows the result.

  ./board view              then open http://127.0.0.1:8790
  ./board record            then open http://127.0.0.1:8790/record

It reads the board over the USB serial link and serves two pages:

  /         the camera picture, the class the model sees, and how long one inference takes
  /record   the recorder: name a class, press Record, and the board camera fills dataset/<class>/.
            It keeps a photo only while nothing moves, see tools/stillness.py.

While tools/link.py needs the board (to capture photos or flash), it claims the
serial port and this program lets go of it until the tool is done.
"""
import argparse
import collections
import io
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import serial

sys.path.insert(0, str(Path(__file__).resolve().parent))
from link import Link, decode_image, find_port_or_none, parse_result, port_is_claimed  # noqa: E402
from pack_dataset import (CLASS_NAME, CLASS_NAME_RULE, EXTENSIONS, MIN_CLASSES, MIN_PER_CLASS,  # noqa: E402
                          clean_class_name, highest_photo_number)
from stillness import Gate  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "demo" / "view.html"
RECORDER = ROOT / "demo" / "record.html"
LABELS = ROOT / "demo" / "labels.json"
ASSETS = ROOT / "demo" / "assets"
DATASET = ROOT / "dataset"
TRASH = ROOT / "build" / "trash"

PHOTO_NAME = re.compile(r"[A-Za-z0-9_-]{1,48}\.(png|jpg|jpeg)")
ASSET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}\.(css|svg|woff2)")
ASSET_KINDS = {"css": "text/css; charset=utf-8", "svg": "image/svg+xml", "woff2": "font/woff2"}
PHOTO_INTERVAL = 0.25       # seconds between two photos the board is asked for while recording
MAX_PHOTOS = 1000           # per press of Record; also where a recording that runs until Stop ends
RGB888 = 3                  # bytes per pixel of a training photo; the live preview has 2
MAX_BODY = 4096             # bytes of a request body; the page sends a few dozen
# How a closed browser tab shows up while a stream is written. Windows reports it as "aborted".
GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
IN_USE = "A program has a file of this class open. Close it and try again."


def asset_file(name: str) -> Path | None:
    """The style sheet, the logo or a font of the pages: a file directly in demo/assets/, or None."""
    if not ASSET_NAME.fullmatch(name) or not (ASSETS / name).is_file():
        return None
    return ASSETS / name


def photos_in(folder: Path) -> list[Path]:
    return sorted(f for f in folder.iterdir() if f.suffix.lower() in EXTENSIONS)


def dataset_summary() -> dict:
    """The classes in dataset/, and what DeepGate still needs before it can train on them."""
    classes = []
    if DATASET.is_dir():
        for folder in sorted(p for p in DATASET.iterdir() if p.is_dir()):
            photos = photos_in(folder)
            if photos:
                classes.append({"name": folder.name, "count": len(photos), "latest": photos[-1].name})
    missing = []
    if len(classes) < MIN_CLASSES:
        missing.append(f"at least {MIN_CLASSES} classes")
    short = [c["name"] for c in classes if c["count"] < MIN_PER_CLASS]
    if short:
        missing.append(f"at least {MIN_PER_CLASS} photos for {', '.join(short)}")
    return {"classes": classes, "missing": missing, "min_per_class": MIN_PER_CLASS}


class State:
    """What the page shows. Written by the board reader, read by the web handlers."""

    def __init__(self):
        self.lock = threading.Condition()
        self.online = False
        self.info = {}
        self.results = collections.deque(maxlen=12)      # recent results, for a steady label
        self.times = collections.deque(maxlen=60)        # (time, frame number), for the rate
        self.jpeg = None
        self.jpeg_seq = 0
        self.record = None          # the recording in progress, see start_recording()
        self.last_record = None     # how the previous one ended, for the page

    def snapshot(self) -> dict:
        with self.lock:
            results = list(self.results)
            times = list(self.times)
            online, info = self.online, dict(self.info)
            record = dict(self.record) if self.record else None
            last = self.last_record
        out = {"online": online, "build": info.get("build"), "labels": info.get("labels", [])}
        if record:
            out["recording"] = {k: record[k] for k in ("label", "taken", "total", "moving")}
        if last:
            out["last_record"] = last
        if not online or not results:
            return out
        # Show the label most of the recent frames agree on, so the page does not flicker.
        counts = collections.Counter(r["label"] for r in results)
        label = counts.most_common(1)[0][0]
        scores = [r["score"] for r in results if r["label"] == label]
        out.update(label=label, score=sum(scores) / len(scores), infer_ms=results[-1]["infer_ms"])
        if len(times) >= 2 and times[-1][0] > times[0][0]:
            out["rate"] = (times[-1][1] - times[0][1]) / (times[-1][0] - times[0][0])
        return out


    def start_recording(self, label: str, count: int | None, only_still: bool = True) -> str | None:
        """Start saving training photos to dataset/<label>/. Returns the reason when it cannot.

        It adds to the photos the class already has. Without a count it runs until it is stopped.

        With only_still, photos taken while something moves are left out: no hand in the dataset.
        """
        with self.lock:
            if not self.online:
                return "The board is offline."
            if self.record:
                return "A recording is already running."
            folder = DATASET / label
            folder.mkdir(parents=True, exist_ok=True)
            self.record = {"label": label, "folder": folder, "number": highest_photo_number(folder),
                           "taken": 0, "total": count, "next": 0.0, "asked": None,
                           "gate": Gate() if only_still else None, "moving": False}
            self.last_record = None
        return None

    def stop_recording(self, reason: str):
        with self.lock:
            if self.record:
                self.last_record = {"label": self.record["label"], "taken": self.record["taken"],
                                    "total": self.record["total"], "ended": reason}
                self.record = None

    def photo_due(self, now: float) -> bool:
        """True when the board should be asked for the next training photo."""
        with self.lock:
            r = self.record
            if not r or now < r["next"]:
                return False
            if r["asked"] is not None and now - r["asked"] < 1.0:     # still waiting for the last one
                return False
            r["asked"], r["next"] = now, now + PHOTO_INTERVAL
            return True

    def photo_arrived(self, image):
        with self.lock:
            r = self.record
            if not r or r["asked"] is None:
                return
            r["asked"] = None
            gate = r["gate"]
            keep = gate.offer(image, time.time()) if gate else True
            r["moving"] = bool(gate and gate.moving)
            if not keep:
                return
            r["number"] += 1
            image.save(r["folder"] / f"{r['label']}_{r['number']:04d}.png")
            r["taken"] += 1
            done = r["taken"] >= (r["total"] or MAX_PHOTOS)
        if done:
            self.stop_recording("done")


def read_board(state: State, port: str | None, fps: float):
    """Keep a link to the board alive. Survives unplugging, flashing and the port lock."""
    while True:
        if port_is_claimed() or (port is None and find_port_or_none() is None):
            with state.lock:
                state.online = False
            time.sleep(0.3)
            continue
        try:
            link = Link(port)
            info = link.info(or_exit=False)
            if info is None:
                link.close()
                time.sleep(0.5)
                continue
            with state.lock:
                state.online, state.info = True, info
                state.results.clear()
                state.times.clear()
            next_frame = 0.0
            while not port_is_claimed():
                now = time.time()
                if now >= next_frame:
                    link.send(b"p")
                    next_frame = now + 1.0 / fps
                if state.photo_due(now):
                    link.send(b"c")
                for kind, payload in link.packets(0.02):
                    if kind == "R":
                        result = parse_result(payload)
                        with state.lock:
                            state.results.append(result)
                            state.times.append((time.time(), result["frame"]))
                    elif kind == "I" and payload[4] == RGB888:
                        state.photo_arrived(decode_image(payload))
                    elif kind == "I":
                        buf = io.BytesIO()
                        decode_image(payload).save(buf, "JPEG", quality=85)
                        with state.lock:
                            state.jpeg = buf.getvalue()
                            state.jpeg_seq += 1
                            state.lock.notify_all()
            link.close()
        except (serial.SerialException, OSError):
            pass
        except Exception as err:    # a damaged packet must not end the reader: connect again
            print(f"board reader: {err!r}", file=sys.stderr, flush=True)
        # A recording in progress waits here: it goes on when the board is back, for example after
        # another ./board command has used the port. The page shows the board as offline meanwhile.
        with state.lock:
            state.online = False
        time.sleep(0.3)


class PageServer(ThreadingHTTPServer):
    """The web server of the two pages.

    Python's web server asks the system to reuse its address. On Windows that lets a second
    server listen on the same port, and "already running" would never be noticed. So there the
    port is taken for this server alone. Sharing the port is switched off on every system.
    """
    allow_reuse_address = os.name != "nt"
    allow_reuse_port = False
    daemon_threads = True


def make_handler(state: State, http_port: int):
    # The page is for this computer only. Requests that name another host, or come from
    # another web page, are refused.
    hosts = {f"127.0.0.1:{http_port}", f"localhost:{http_port}"}
    origins = {f"http://{h}" for h in hosts}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):       # keep the terminal quiet
            pass

        def do_GET(self):
            if self.headers.get("Host") not in hosts:
                self.reply(403, "text/plain", b"forbidden")
                return
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                self.reply(200, "text/html; charset=utf-8", PAGE.read_bytes())
            elif path == "/record":
                self.reply(200, "text/html; charset=utf-8", RECORDER.read_bytes())
            elif path == "/labels.json":
                self.reply(200, "application/json", LABELS.read_bytes())
            elif path.startswith("/assets/"):
                asset = asset_file(path[len("/assets/"):])
                if asset:
                    self.reply(200, ASSET_KINDS[asset.suffix[1:]], asset.read_bytes())
                else:
                    self.reply(404, "text/plain", b"not found")
            elif path == "/api/dataset":
                self.reply_json(200, dataset_summary())
            elif path.startswith("/api/photos/"):
                self.photos(path[len("/api/photos/"):])
            elif path.startswith("/api/photo/"):
                self.photo(path[len("/api/photo/"):])
            elif path == "/events":
                self.events()
            elif path == "/camera.mjpg":
                self.camera()
            else:
                self.reply(404, "text/plain", b"not found")

        def do_POST(self):
            if (self.headers.get("Host") not in hosts or self.headers.get("Origin") not in origins
                    or self.headers.get("Content-Type") != "application/json"):
                self.reply(403, "text/plain", b"forbidden")
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}") if 0 <= length <= MAX_BODY else None
            except ValueError:
                body = None
            if not isinstance(body, dict):
                self.reply_json(400, {"error": "Not a JSON object."})
                return
            label = clean_class_name(str(body.get("label", "")))
            if self.path == "/api/stop":
                state.stop_recording("stopped")
                self.reply_json(200, {})
            elif label is None:
                self.reply_json(400, {"error": CLASS_NAME_RULE})
            elif self.path == "/api/record":
                try:
                    count = int(body.get("count", 40))
                except (TypeError, ValueError):
                    count = 0
                if not 0 <= count <= MAX_PHOTOS:
                    self.reply_json(400, {"error": f"Take up to {MAX_PHOTOS} photos at a time, or 0 to record until Stop."})
                    return
                problem = state.start_recording(label, count or None, only_still=body.get("only_still") is not False)
                self.reply_json(409 if problem else 200, {"error": problem} if problem else {"label": label})
            elif self.path == "/api/remove":
                self.remove(label)
            elif self.path == "/api/remove-photo":
                self.remove_photo(label, str(body.get("photo", "")))
            else:
                self.reply(404, "text/plain", b"not found")

        def remove(self, label):
            """Take a class out of the dataset. It moves to build/trash/, so nothing is lost."""
            folder = DATASET / label
            with state.lock:
                busy = bool(state.record and state.record["label"] == label)
            if busy:
                self.reply_json(409, {"error": "This class is being recorded."})
            elif not folder.is_dir():
                self.reply_json(404, {"error": "No such class."})
            else:
                TRASH.mkdir(parents=True, exist_ok=True)
                target = TRASH / f"{label}-{time.strftime('%Y%m%d-%H%M%S')}"
                try:
                    shutil.move(str(folder), str(target))
                except PermissionError:     # Windows does not move a file that a program has open
                    self.reply_json(409, {"error": IN_USE})
                    return
                self.reply_json(200, {"moved_to": str(target.relative_to(ROOT))})

        def remove_photo(self, label, name):
            """Take one photo out of a class. It moves to build/trash/<class>-photos/."""
            folder = DATASET / label
            if not PHOTO_NAME.fullmatch(name) or not (folder / name).is_file():
                self.reply_json(404, {"error": "No such photo."})
                return
            trash = TRASH / f"{label}-photos"
            trash.mkdir(parents=True, exist_ok=True)
            target = trash / name
            if target.exists():
                target = trash / f"{target.stem}-{time.strftime('%Y%m%d-%H%M%S')}{target.suffix}"
            try:
                shutil.move(str(folder / name), str(target))
            except PermissionError:
                self.reply_json(409, {"error": IN_USE})
                return
            self.reply_json(200, {"moved_to": str(target.relative_to(ROOT))})

        def photos(self, label):
            if not CLASS_NAME.fullmatch(label) or not (DATASET / label).is_dir():
                self.reply_json(404, {"error": "No such class."})
                return
            self.reply_json(200, {"photos": [f.name for f in photos_in(DATASET / label)]})

        def photo(self, rest):
            label, _, name = rest.partition("/")
            if not CLASS_NAME.fullmatch(label) or not PHOTO_NAME.fullmatch(name) or not (DATASET / label / name).is_file():
                self.reply(404, "text/plain", b"not found")
                return
            kind = "image/png" if name.lower().endswith(".png") else "image/jpeg"
            self.reply(200, kind, (DATASET / label / name).read_bytes())

        def reply_json(self, code, data):
            self.reply(code, "application/json", json.dumps(data).encode())

        def guard_headers(self):
            """Keep other web pages from framing these pages or embedding their pictures."""
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("X-Content-Type-Options", "nosniff")

        def reply(self, code, kind, body):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.guard_headers()
            self.end_headers()
            self.wfile.write(body)

        def events(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.guard_headers()
            self.end_headers()
            try:
                while True:
                    self.wfile.write(f"data: {json.dumps(state.snapshot())}\n\n".encode())
                    self.wfile.flush()
                    time.sleep(0.1)
            except GONE:
                pass

        def camera(self):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.guard_headers()
            self.end_headers()
            seen = -1
            try:
                while True:
                    with state.lock:
                        state.lock.wait_for(lambda: state.jpeg_seq != seen, timeout=1.0)
                        jpeg, seq = state.jpeg, state.jpeg_seq
                    if jpeg is None or seq == seen:
                        continue
                    seen = seq
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                     + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                    self.wfile.flush()
            except GONE:
                pass

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="serial port, found automatically when omitted")
    ap.add_argument("--http", type=int, default=int(os.environ.get("PORT", 8790)),
                    help="port of the local web page (default: $PORT or 8790)")
    ap.add_argument("--fps", type=float, default=10, help="camera pictures per second on the page")
    ap.add_argument("--record", action="store_true", help="point to the recorder page instead of the live view")
    args = ap.parse_args()

    url = f"http://127.0.0.1:{args.http}"
    shown, name = (url + "/record", "The recorder") if args.record else (url, "The live view")
    try:
        server = PageServer(("127.0.0.1", args.http), make_handler(state := State(), args.http))
    except OSError:
        # The port is taken. Most likely the live view is already running.
        try:
            with urllib.request.urlopen(url + "/labels.json", timeout=2):
                print(f"{name} is already running. Open {shown}")
                return
        except Exception:
            sys.exit(f"Port {args.http} is in use by another program. Try: ./board view --http {args.http + 1}")
    threading.Thread(target=read_board, args=(state, args.port, args.fps), daemon=True).start()
    print(f"{name} is on {shown}  (Ctrl-C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
