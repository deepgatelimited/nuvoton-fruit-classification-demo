#!/usr/bin/env python3
"""Build the firmware. Output: build/firmware.elf and build/firmware.bin

The full compiler output goes to build/build.log. It is shown only when the build fails.

  tools/build.py [-DNAME=VALUE ...]     extra arguments go to CMake's configure step

Standard library only.
"""
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from board import ROOT, cmake_path, remove_tree, this_system  # noqa: E402

PROBLEM_LINE = re.compile(r"error|Error|undefined reference|FAILED")


def write_build_id(root, build_id):
    """Stamp the build, so the host can check which firmware the board runs."""
    generated = os.path.join(root, "firmware", "generated")
    os.makedirs(generated, exist_ok=True)
    os.makedirs(os.path.join(root, "build"), exist_ok=True)
    with open(os.path.join(generated, "build_id.h"), "w", encoding="utf-8", newline="\n") as f:
        f.write(f'/* Written by tools/build.py on every build. */\n#define BUILD_ID "{build_id}"\n')
    with open(os.path.join(root, "build", "build_id.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{build_id}\n")


def cached_source_folder(cache_text):
    """The source folder a CMakeCache.txt was made for, or None when it does not say."""
    for line in cache_text.splitlines():
        name, _, value = line.partition("=")
        if name == "CMAKE_HOME_DIRECTORY:INTERNAL":
            return value
    return None


def same_folder(one, other, paths=os.path):
    """True when two paths name the same folder.

    The text alone does not tell: CMake writes forward slashes on Windows, Windows ignores
    upper and lower case, and a folder can be reached through a link.
    """
    def resolved(path):
        return paths.normcase(paths.normpath(paths.realpath(path)))
    return resolved(one) == resolved(other)


def cache_is_stale(cache_text, source_folder, paths=os.path):
    """True when the CMake cache belongs to another folder than the one being built now.

    CMake remembers the folder it was first run in, and refuses to go on after a move, a
    rename or a copy of this folder.
    """
    cached = cached_source_folder(cache_text)
    return cached is None or not same_folder(cached, source_folder, paths)


def error_excerpt(log_text):
    """The part of a failed build's output worth showing: each line that names a problem with
    the four lines after it, 60 lines at most. Without such a line, the last 30 lines."""
    lines = log_text.splitlines()
    excerpt = []
    shown_until = -1                # index of the last line already in the excerpt
    for index, line in enumerate(lines):
        if not PROBLEM_LINE.search(line):
            continue
        if excerpt and index > shown_until + 1:
            excerpt.append("--")    # a gap, marked as grep marks it
        last = min(index + 4, len(lines) - 1)
        excerpt.extend(lines[max(index, shown_until + 1):last + 1])
        shown_until = max(shown_until, last)
    return excerpt[:60] if excerpt else lines[-30:]


def run_cmake(root, system, extra, log_path):
    """Configure, then build. Everything the tools print goes to the log. True when both worked."""
    source = os.path.join(root, "firmware")
    build = os.path.join(root, "build")
    toolchain = os.path.join(source, "cmake", "arm-none-eabi-m55.cmake")
    with open(log_path, "wb") as log:
        cmake = shutil.which("cmake")
        if cmake is None:
            log.write(b"cmake was not found. ./board setup says what is missing.\n")
            return False
        configure = [cmake, "-S", cmake_path(source, system), "-B", cmake_path(build, system), "-G", "Ninja",
                     "-DCMAKE_TOOLCHAIN_FILE=" + cmake_path(toolchain, system)] + extra
        for command in (configure, [cmake, "--build", cmake_path(build, system)]):
            log.flush()
            if subprocess.call(command, stdout=log, stderr=subprocess.STDOUT) != 0:
                return False
    return True


def main():
    root, system = ROOT, this_system()
    log_path = os.path.join(root, "build", "build.log")

    build_id = time.strftime("%Y%m%d-%H%M%S")
    write_build_id(root, build_id)

    # After a move, a rename or a copy of this folder, start CMake's cache fresh, so the build
    # needs no manual clean-up.
    cache = os.path.join(root, "build", "CMakeCache.txt")
    if os.path.isfile(cache):
        with open(cache, encoding="utf-8", errors="replace") as f:
            stale = cache_is_stale(f.read(), os.path.join(root, "firmware"))
        if stale:
            os.remove(cache)
            remove_tree(os.path.join(root, "build", "CMakeFiles"))

    if not run_cmake(root, system, sys.argv[1:], log_path):
        with open(log_path, encoding="utf-8", errors="replace") as f:
            excerpt = error_excerpt(f.read())
        # The compiler may print characters this terminal cannot show. They must not hide the error.
        encoding = sys.stdout.encoding or "utf-8"
        for line in excerpt:
            print(line.encode(encoding, errors="replace").decode(encoding))
        print("Build failed. Full output: build/build.log")
        return 1

    size = os.path.getsize(os.path.join(root, "build", "firmware.bin"))
    print(f"built build/firmware.bin, {size // 1024} KB, build id {build_id}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
