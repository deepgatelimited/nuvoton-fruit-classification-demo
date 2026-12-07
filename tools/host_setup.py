#!/usr/bin/env python3
"""Install what the demo needs and check the machine. Safe to run again.

Installs into this folder only: .venv/ (Python tools) and third_party/ (Nuvoton's board package).
The compiler, CMake and Ninja are checked but not installed.

./board setup runs this with whatever Python the machine has, before .venv exists. So:
standard library only, and no syntax newer than Python 3.8.
"""
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from board import ROOT, remove_tree, this_system, venv_python  # noqa: E402

BSP_URL = "https://github.com/OpenNuvoton/M55M1BSP.git"
BSP_TAG = "V3.01.005"
BSP_COMMIT = "adb58c8527521738a2423f39d61e092241d0da52"    # what that tag pointed to when this demo was tested

GCC_MAJOR = 13                  # the oldest Arm GNU toolchain the firmware is built with
# ethos-u-vela 5.2.0 comes ready-made for these Python versions. On a newer one it is built from
# source, which needs a C compiler for this computer. Best first.
VELA_PYTHONS = [(3, 13), (3, 12), (3, 11), (3, 10)]

# What really starts Vela. Importing the package alone is not enough: its compiled part is loaded
# only by the compiler itself. A fresh Windows lacks the Microsoft library that part needs.
VELA_STARTS = "import ethosu.vela.vela"
VC_RUNTIME = "the Microsoft Visual C++ Redistributable (winget install Microsoft.VCRedist.2015+.x64)"

ARM_DOWNLOAD = "https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads"
HINTS = {
    "macos": {
        "arm-none-eabi-gcc": "Arm GNU toolchain, version 13 or newer (brew install --cask gcc-arm-embedded)",
        "cmake": "version 3.20 or newer (brew install cmake)",
        "ninja": "brew install ninja",
        "git": "needed to fetch Nuvoton's board package",
        "python": "brew install python@3.13",
    },
    "windows": {
        "arm-none-eabi-gcc": "Arm GNU toolchain, version 13 or newer (winget install Arm.GnuArmEmbeddedToolchain, "
                             f"or Arm's installer from {ARM_DOWNLOAD}). Put its bin folder on the PATH, "
                             "then open a new terminal",
        "cmake": "version 3.20 or newer (winget install Kitware.CMake, then open a new terminal)",
        "ninja": "winget install Ninja-build.Ninja, then open a new terminal",
        "git": "needed to fetch Nuvoton's board package (winget install Git.Git, then open a new terminal)",
        "python": "winget install Python.Python.3.13, then open a new terminal",
    },
    "linux": {
        "arm-none-eabi-gcc": "Arm GNU toolchain, version 13 or newer (your package manager, for example "
                             f"apt install gcc-arm-none-eabi, or Arm's download from {ARM_DOWNLOAD})",
        "cmake": "version 3.20 or newer (your package manager, for example apt install cmake)",
        "ninja": "your package manager, for example apt install ninja-build",
        "git": "needed to fetch Nuvoton's board package (your package manager, for example apt install git)",
        "python": "your package manager, for example apt install python3.13 python3.13-venv",
    },
}

# Windows tools stop at 260 characters for a whole file name. The longest name in Nuvoton's
# package has 183 below this folder, plus the separator.
WINDOWS_PATH_LIMIT = 260
LONGEST_BELOW = 184
SHORT_FOLDER = "C:\\m55m1-vision-demo"


def say(kind, text):
    """One line of the report. The guide tells agents to look for ok, MISSING and todo."""
    print(f"{kind:<9}{text}", flush=True)


def quiet(command):
    """Run a command without showing its output. Returns its exit code, or 1 when it cannot start."""
    try:
        return subprocess.call(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return 1


def answer(command):
    """What a command prints, or None when it fails or cannot start."""
    try:
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              universal_newlines=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def gcc_major(text):
    """The major version in what arm-none-eabi-gcc -dumpversion prints, or None."""
    first = (text or "").strip().split(".")[0]
    return int(first) if first.isdigit() else None


def compiler_problem(dumpversion):
    """Why this compiler will not do, from its -dumpversion answer. None when it will."""
    major = gcc_major(dumpversion)
    if major is None:
        return "it is installed but does not run"
    if major < GCC_MAJOR:
        return f"version {dumpversion.strip()} is too old"
    return None


def path_warnings(root, system):
    """What to tell the user about the folder the demo sits in. Only Windows is picky about it."""
    if system != "windows":
        return []
    warnings = []
    if len(root) + LONGEST_BELOW > WINDOWS_PATH_LIMIT:
        warnings.append(f"this folder's path has {len(root)} characters. Some Windows tools stop at "
                        f"{WINDOWS_PATH_LIMIT} for a whole file name, and files below it need up to "
                        f"{LONGEST_BELOW} more. A short path is safer, for example {SHORT_FOLDER}")
    if not root.isascii():
        warnings.append("this folder's path has characters outside plain English letters. The Arm compiler "
                        f"may not find files there. A plain path is safer, for example {SHORT_FOLDER}")
    if "onedrive" in root.lower():
        warnings.append("this folder is inside OneDrive, which would sync the 600 MB download and every "
                        f"build. A folder outside it is safer, for example {SHORT_FOLDER}")
    return warnings


def fits_vela(version):
    return VELA_PYTHONS[-1] <= tuple(version[:2]) <= VELA_PYTHONS[0]


def python_version(command):
    """(major, minor) of a Python command that really runs, or None.

    On a fresh Windows the name "python" only points to the Microsoft Store. That one does not count.
    """
    out = answer(command + ["-c", "import sys; print(sys.version_info[0], sys.version_info[1])"])
    parts = (out or "").split()
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None
    return int(parts[0]), int(parts[1])


def other_pythons(system):
    """Commands of other Pythons to try when the running one does not fit Vela, best first.

    Last come the plain names: the Python first on the PATH may be another one than the one that
    started this tool, for example behind Windows' py launcher.
    """
    if system == "windows":
        return [["py", f"-{major}.{minor}"] for major, minor in VELA_PYTHONS] + [["python"], ["python3"]]
    return [[f"python{major}.{minor}"] for major, minor in VELA_PYTHONS] + [["python3"], ["python"]]


def choose_python(running, others, system):
    """Which Python makes the new .venv: (command, None), or (None, why none will do).

    running: (major, minor) of this interpreter, whose command is "this".
    others:  (command, version) of the other Pythons that really run, best first.

    A Python newer than 3.13 is the last choice. Vela is then built from source: that works
    on macOS and Linux, as it did before. On Windows it is not tried.
    """
    if fits_vela(running):
        return "this", None
    for command, version in others:
        if fits_vela(version):
            return command, None
    if tuple(running[:2]) < VELA_PYTHONS[-1]:
        return None, "too old"
    if system == "windows":
        return None, "too new"
    return "this", None


def make_venv(root, system):
    """Create .venv with a Python that fits Vela. Returns None, or (what to tell the user, whether
    the setup must stop here)."""
    target = os.path.join(root, ".venv")
    was_there = os.path.lexists(target)

    def clean_up():
        """Remove what a failed attempt left. A .venv folder that was there before is not ours to delete."""
        if not was_there:
            remove_tree(target)

    newest = "{}.{}".format(*VELA_PYTHONS[0])
    if shutil.which("uv") and quiet(["uv", "venv", "--quiet", "--python", newest, target]) == 0:
        return None
    clean_up()
    running = tuple(sys.version_info[:2])
    others = []
    if not fits_vela(running):
        for command in other_pythons(system):
            version = python_version(command)
            if version:
                others.append((command, version))
    command, problem = choose_python(running, others, system)
    this = "{}.{}".format(*running)
    if problem == "too new":
        return (f"Python 3.10 to 3.13: this computer has Python {this} only. Arm's Vela compiler "
                "(ethos-u-vela 5.2.0) comes ready-made for Windows up to Python 3.13 "
                f"({HINTS[system]['python']}). Then run ./board setup again."), True
    if problem:
        return f"Python 3.10 to 3.13: this computer has Python {this} only ({HINTS[system]['python']})", False
    command = [sys.executable] if command == "this" else command
    if quiet(command + ["-m", "venv", target]) != 0:
        clean_up()
        return f".venv: {' '.join(command)} -m venv .venv failed. Run it by hand to see why", False
    return None


def install_tools(root, python):
    """Install requirements.txt into .venv. True when it worked. What pip prints is shown."""
    requirements = os.path.join(root, "requirements.txt")
    if shutil.which("uv"):
        command = ["uv", "pip", "install", "--quiet", "--python", python, "-r", requirements]
    else:
        command = [python, "-m", "pip", "install", "--quiet", "-r", requirements]
    try:
        return subprocess.call(command) == 0
    except OSError:
        return False


def vela_error(python):
    """Why Arm's Vela compiler does not start with this Python: the last line it prints.
    None when it starts."""
    try:
        done = subprocess.run([python, "-c", VELA_STARTS], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              universal_newlines=True, errors="replace", timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        return str(error) or "it could not be started"
    if done.returncode == 0:
        return None
    lines = [line.strip() for line in (done.stderr or "").splitlines() if line.strip()]
    return lines[-1] if lines else f"exit code {done.returncode}"


def vela_hint(error, system):
    """What to tell the user when Vela does not start.

    Python's own words "DLL load failed" stay English on every Windows. What follows them is
    Windows' message, in the user's language.
    """
    if system == "windows" and "DLL load failed" in error:
        return ("Vela, Arm's model compiler, does not start: a Windows library is missing. Install "
                f"{VC_RUNTIME}. Its installer asks for administrator rights. Then run ./board setup again.")
    return (f"Vela, Arm's model compiler, does not start in .venv: {error}. "
            "Delete .venv and run ./board setup again.")


def python_tools(root, system):
    """The Python tools in .venv: make it, check it, fill it, and see that Vela starts.

    Returns "ok", "missing" (the setup goes on and lists what else is missing) or "stop".
    """
    python = venv_python(root, system)
    if not os.path.isfile(python):
        problem = make_venv(root, system)
        if problem:
            say("MISSING", problem[0])
            return "stop" if problem[1] else "missing"
    version = python_version([python])
    if version is None or version < (3, 10):
        say("MISSING", "Python 3.10 or newer in .venv. Delete .venv and run this again with a newer python3.")
        return "missing"
    if quiet([python, "-c", "import ethosu.vela, serial, PIL"]) == 0:
        done = "Python tools in .venv"               # a .venv that works is accepted, whatever its Python
    else:
        if system == "windows" and not fits_vela(version):
            say("MISSING", "Python 3.10 to 3.13 in .venv: it has Python {}.{}. Arm's Vela compiler "
                           "(ethos-u-vela 5.2.0) comes ready-made for Windows up to Python 3.13. Delete .venv "
                           "({}). Then run ./board setup again.".format(version[0], version[1],
                                                                        HINTS[system]["python"]))
            return "stop"
        say("...", "installing the Python tools. This takes about 3 minutes.")
        if not install_tools(root, python):
            say("MISSING", "Python tools in .venv: the install failed. The lines above say why.")
            return "stop"
        done = "Python tools installed in .venv"
    error = vela_error(python)
    if error:
        say("MISSING", vela_hint(error, system))
        return "missing"
    say("ok", done)
    return "ok"


def fetch_board_package(root):
    """Fetch Nuvoton's M55M1 board package (about 600 MB). It is not committed to this repo.

    Returns None when third_party/M55M1BSP is there afterwards, else what went wrong.
    """
    third_party = os.path.join(root, "third_party")
    final = os.path.join(third_party, "M55M1BSP")
    partial = final + ".partial"
    os.makedirs(third_party, exist_ok=True)
    if os.path.isdir(final):
        return None
    # Clone into a temporary folder and move it when complete, so an interrupted download leaves
    # nothing half done. Windows needs long paths switched on for this package. Line endings stay
    # as Nuvoton committed them.
    remove_tree(partial)
    clone = ["git", "clone", "-c", "core.longpaths=true", "-c", "core.autocrlf=false",
             "--depth", "1", "--branch", BSP_TAG, BSP_URL, partial]
    if quiet(clone) != 0:
        return "the download failed. Check the network and run ./board setup again."
    got = (answer(["git", "-C", partial, "rev-parse", "HEAD"]) or "").strip()
    if not got:
        remove_tree(partial)
        return "the download failed. Check the network and run ./board setup again."
    if got != BSP_COMMIT:
        remove_tree(partial)
        return f"the tag {BSP_TAG} now points to {got}, not to the tested {BSP_COMMIT}. Nothing was installed."
    for _ in range(5):
        try:
            os.rename(partial, final)
            return None
        except OSError:             # on Windows a virus scanner may still hold a file of the new folder
            time.sleep(2)
    return "the download is complete, but its folder could not be renamed. Run ./board setup again."


def main():
    root, system = ROOT, this_system()
    missing = False

    for warning in path_warnings(root, system):
        say("todo", warning)

    for program in ("arm-none-eabi-gcc", "cmake", "ninja", "git"):
        hint = HINTS[system][program]
        found = shutil.which(program)
        if found is None:
            say("MISSING", f"{program}: {hint}")
            missing = True
            continue
        if program == "arm-none-eabi-gcc":
            problem = compiler_problem(answer([found, "-dumpversion"]))
            if problem:
                say("MISSING", f"{program}: {problem}. {hint}")
                missing = True
                continue
        say("ok", program)

    result = python_tools(root, system)
    if result == "stop":
        return 1
    missing = missing or result == "missing"

    # Nuvoton's board package
    if not os.path.isdir(os.path.join(root, "third_party", "M55M1BSP")):
        say("...", "downloading Nuvoton's board package, about 600 MB. This takes a few minutes.")
    problem = fetch_board_package(root)
    if problem:
        say("MISSING", f"third_party/M55M1BSP: {problem}")
        return 1
    say("ok", "third_party/M55M1BSP")

    # DeepGate CLI: needed to train, not to build
    dg = shutil.which("dg")
    if dg:
        version = (answer([dg, "version"]) or "").splitlines()
        say("ok", f"dg ({version[0] if version else ''})")
    else:
        say("todo", "dg, the DeepGate CLI with its MCP server, is not installed. "
                    "It is needed to train a model: https://app.deepgate.ai/docs/cli")

    # What is still needed before the first build
    if os.path.isfile(os.path.join(root, "firmware", "generated", "demo_model.cpp")):
        say("ok", "model in firmware/generated")
    else:
        say("todo", "no model yet: ./board deploy MODEL.tflite")

    if missing:
        print("Setup is incomplete. Install what is marked MISSING and run ./board setup again.")
        return 1
    print("Setup complete. Next: ./board info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
