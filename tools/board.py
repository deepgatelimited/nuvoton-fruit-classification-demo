#!/usr/bin/env python3
"""One entry point for the demo, on macOS, Linux and Windows.

The starters find a Python and run this file: ./board on macOS and Linux, board.cmd on
Windows. This file reads the command and starts the tools behind it, one after the other.
It stops at the first that fails and returns its exit code. On macOS and Linux the last
tool takes this process's place, see replace_with().

Standard library only, and no syntax newer than Python 3.8: ./board setup must start with
whatever Python the machine has, before .venv exists.
"""
import os
import shutil
import signal
import stat
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

USAGE = """\
Usage: ./board <command>

  setup                     install what is missing and check the machine (safe to repeat)

  info                      what the board runs: build, model input, classes
  watch [--seconds N]       print live results (add --summary for one line)
  snap FILE [--preview]     save one camera picture
  view                      live result page on http://127.0.0.1:8790

  record                    photo recorder page on http://127.0.0.1:8790/record
  capture CLASS [--count N] the same from the terminal: photos from the board camera to dataset/CLASS/
  pack                      check dataset/ and zip it for DeepGate: build/dataset.zip
  deploy MODEL.tflite       compile for the NPU, build, flash over USB, check the result
                            (add --cpu-only to leave the NPU out and measure what it gains)
  deploy-lib MODEL.tflite   the same, with the model as a library: libmodel.a and model.h
  deploy-lib FOLDER         build, flash and check a model library that already exists
                            (add --no-flash to deploy or deploy-lib to stop after the build: no board needed)

  handover                  pack the model library generator for the platform team: build/handover/

  build                     build the firmware only
  flash                     send build/firmware.bin to the board over USB
  recover                   flash through the USB bootloader ({recover_needs})"""

RECOVER_NEEDS = {
    "macos": "needs buttons and the Mac password",
    "windows": "needs buttons",
    "linux": "macOS and Windows only",
}

LINK_COMMANDS = ("info", "watch", "snap", "capture", "flash")


def this_system():
    """"windows", "macos" or "linux": the three kinds of system the tools tell apart."""
    if os.name == "nt":
        return "windows"
    return "macos" if sys.platform == "darwin" else "linux"


def venv_python(root, system):
    """Where the Python of .venv is. Windows keeps it in another folder, under another name."""
    if system == "windows":
        return os.path.join(root, ".venv", "Scripts", "python.exe")
    return os.path.join(root, ".venv", "bin", "python")


def cmake_path(path, system):
    """A path in the form CMake wants on its command line: forward slashes, also on Windows.

    CMake reads a backslash in a -D value as the start of an escape.
    """
    return path.replace("\\", "/") if system == "windows" else path


def remove_tree(path):
    """Delete a folder with everything in it. A folder that is not there is fine.

    Git marks its pack files read-only, and Windows refuses to delete a read-only file. So a
    file that cannot be deleted is made writable and tried once more.
    """
    def make_writable_and_retry(function, target, _problem):
        os.chmod(target, stat.S_IWRITE)
        function(target)

    if not os.path.lexists(path):
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=make_writable_and_retry)
    else:
        shutil.rmtree(path, onerror=make_writable_and_retry)


def usage(system):
    return USAGE.format(recover_needs=RECOVER_NEEDS[system])


def without_no_flash(args):
    """Take --no-flash out of the arguments, wherever it stands. Returns (the rest, whether it was there)."""
    rest = [a for a in args if a != "--no-flash"]
    return rest, len(rest) != len(args)


class Stop(Exception):
    """Nothing is started: a message for the user and the exit code."""

    def __init__(self, message, code):
        super().__init__(message)
        self.message = message
        self.code = code


def plan(command, args, root=ROOT, system=None, this_python=None):
    """What one ./board command does: (lines to print first, child commands to run in order).

    Nothing is started here, so a test can read the plan of any system on any system. Raises
    Stop when there is nothing to run.
    """
    system = system or this_system()
    python = venv_python(root, system)

    def tool(name):
        return os.path.join(root, "tools", name)

    def need_setup():
        if not os.path.isfile(python) or (system != "windows" and not os.access(python, os.X_OK)):
            raise Stop("Not set up yet. Run: ./board setup", 1)

    if command in ("help", "-h", "--help"):
        raise Stop(usage(system), 0)

    if command == "setup":
        # The one command that runs before .venv exists: it uses the Python that runs this file.
        return [], [[this_python or sys.executable, tool("host_setup.py")] + args]

    if command == "recover":
        if system == "linux":
            raise Stop("There is no tool for the first flash on this system. "
                       "AGENTS.md, \"The first flash\", says what is known about the bootloader's drive.", 1)
        need_setup()
        firmware = args[0] if args else os.path.join(root, "build", "firmware.bin")
        if not os.path.isfile(firmware):
            raise Stop(f"No firmware at {firmware}. Run ./board build first.", 1)
        if system == "windows":
            return [], [[python, tool("flash_win.py"), firmware]]
        # -I -S: as root, load nothing but the standard library. Not the packages installed in .venv.
        return (["First your Mac password. After that this waits for the board, and you press the buttons."],
                [["sudo", python, "-I", "-S", tool("flash_raw.py"), firmware]])

    simple = {
        "view": [tool("view.py")],
        "record": [tool("view.py"), "--record"],
        "pack": [tool("pack_dataset.py")],
        "build": [tool("build.py")],
        "handover": [tool("make_handover.py")],
    }
    for name in LINK_COMMANDS:
        simple[name] = [tool("link.py"), name]
    if command in simple:
        need_setup()
        return [], [[python] + simple[command] + args]

    flash_and_check = [[python, tool("link.py"), "flash"],
                       [python, tool("link.py"), "watch", "--seconds", "3", "--summary"]]

    if command == "deploy":
        need_setup()
        args, no_flash = without_no_flash(args)
        if not args:
            raise Stop("Usage: ./board deploy MODEL.tflite [--labels a,b,c] [--cpu-only] [--no-flash]", 2)
        commands = [[python, tool("gen_model.py")] + args,
                    [python, tool("build.py"), "-DMODEL_PACKAGE="]]
        return [], commands if no_flash else commands + flash_and_check

    if command == "deploy-lib":
        need_setup()
        args, no_flash = without_no_flash(args)
        if not args:
            raise Stop("Usage: ./board deploy-lib MODEL.tflite [--labels a,b,c] [--no-flash]"
                       "   or   ./board deploy-lib FOLDER [--no-flash]", 2)
        commands = []
        if os.path.isdir(args[0]):
            # A model library that already exists: lib/libmodel.a and include/model.h, at its root or under hard/.
            package = os.path.abspath(args[0])
            if not os.path.isfile(os.path.join(package, "lib", "libmodel.a")):
                package = os.path.join(package, "hard")
            if not (os.path.isfile(os.path.join(package, "lib", "libmodel.a"))
                    and os.path.isfile(os.path.join(package, "include", "model.h"))):
                raise Stop(f"No model library in {args[0]}. Expected lib/libmodel.a and include/model.h, "
                           "at its root or under hard/.", 1)
        else:
            library = os.path.join(root, "build", "model_library")
            commands.append([python, tool("gen_model_lib.py")] + args + ["--out", library])
            package = os.path.join(library, "hard")
        commands.append([python, tool("build.py"), "-DMODEL_PACKAGE=" + cmake_path(package, system)])
        return [], commands if no_flash else commands + flash_and_check

    raise Stop(f"Unknown command: {command}\n{usage(system)}", 2)


def run(command):
    """Start one child, wait for it and return its exit code.

    Ctrl-C reaches the child by itself, so this side only keeps waiting for it. A request to
    end this process is passed on to the child: stopping ./board view from outside must also
    stop the page server behind it.
    """
    children = []

    def keep_waiting(_signal, _frame):
        pass

    def pass_on(number, _frame):
        if not children:
            sys.exit(128 + number)
        try:
            children[0].send_signal(number)
        except OSError:
            pass                    # the child has just ended by itself

    handlers = {signal.SIGINT: keep_waiting}
    for name in ("SIGTERM", "SIGHUP"):      # Windows has no SIGHUP
        if hasattr(signal, name):
            handlers[getattr(signal, name)] = pass_on
    before = {number: signal.signal(number, handler) for number, handler in handlers.items()}
    try:
        try:
            children.append(subprocess.Popen(command))
        except OSError as error:
            print(f"Could not start {command[0]}: {error.strerror or error}", flush=True)
            return 127
        code = children[0].wait()
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    # A child ended by a signal reports minus its number. A shell shows that as 128 plus the number.
    return 128 - code if code < 0 else code


def replace_with(command):
    """Let a tool take this process's place. Returns only when the tool could not start.

    ./board then is the tool: whatever stops ./board stops the tool, also a signal that cannot
    be passed on. It was like this when ./board was a shell script, and a page server must not
    stay behind when its ./board view is stopped. Windows cannot do this: there the tool is a
    child, see run().
    """
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        os.execvp(command[0], command)
    except OSError as error:
        print(f"Could not start {command[0]}: {error.strerror or error}", flush=True)
    return 127


def main(argv=None):
    if sys.version_info < (3, 8):
        print("Python 3.8 or newer is needed to start. This is Python {}.{}.".format(*sys.version_info[:2]))
        return 1
    argv = sys.argv[1:] if argv is None else argv
    command, args = (argv[0], argv[1:]) if argv else ("help", [])
    try:
        lines, commands = plan(command, args)
    except Stop as stop:
        print(stop.message, flush=True)
        return stop.code
    for line in lines:
        print(line, flush=True)
    for position, child in enumerate(commands):
        if position == len(commands) - 1 and os.name != "nt":
            return replace_with(child)
        code = run(child)
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
