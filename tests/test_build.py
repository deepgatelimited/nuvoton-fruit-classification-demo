"""The build tool and the handover packer: the parts that differ between the systems.

Run:  .venv/bin/python -m unittest discover -s tests
"""
import ntpath
import os
import posixpath
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402
import make_handover  # noqa: E402

CACHE = """# This is the CMakeCache file.
CMAKE_GENERATOR:INTERNAL=Ninja
CMAKE_HOME_DIRECTORY:INTERNAL={}
CMAKE_INSTALL_SO_NO_EXE:INTERNAL=0
"""


class CMakeCache(unittest.TestCase):
    def test_on_windows_the_cache_of_this_folder_is_kept_although_cmake_writes_other_slashes(self):
        cache = CACHE.format("C:/Users/someone/m55m1-vision-demo/firmware")
        for source in ("C:\\Users\\someone\\m55m1-vision-demo\\firmware",
                       "c:\\users\\Someone\\m55m1-vision-demo\\firmware",       # Windows ignores case
                       "C:\\Users\\someone\\m55m1-vision-demo\\tools\\..\\firmware"):
            self.assertFalse(build.cache_is_stale(cache, source, ntpath), source)

    def test_on_windows_the_cache_of_a_moved_or_copied_folder_is_dropped(self):
        cache = CACHE.format("C:/Users/someone/m55m1-vision-demo/firmware")
        for source in ("C:\\Users\\someone\\copy\\firmware", "D:\\Users\\someone\\m55m1-vision-demo\\firmware"):
            self.assertTrue(build.cache_is_stale(cache, source, ntpath), source)

    def test_on_macos_and_linux_the_text_decides_as_before(self):
        cache = CACHE.format("/home/me/m55m1-vision-demo/firmware")
        self.assertFalse(build.cache_is_stale(cache, "/home/me/m55m1-vision-demo/firmware", posixpath))
        self.assertTrue(build.cache_is_stale(cache, "/home/me/renamed/firmware", posixpath))
        self.assertTrue(build.cache_is_stale(cache, "/home/me/M55M1-vision-demo/firmware", posixpath))

    def test_a_cache_that_names_no_folder_is_dropped(self):
        self.assertTrue(build.cache_is_stale("CMAKE_GENERATOR:INTERNAL=Ninja\n", "/home/me/firmware", posixpath))
        self.assertIsNone(build.cached_source_folder(""))

    def test_the_same_folder_reached_through_a_link_keeps_its_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp) / "real" / "firmware"
            real.mkdir(parents=True)
            try:
                (Path(tmp) / "shortcut").symlink_to(Path(tmp) / "real")
            except (OSError, NotImplementedError) as error:
                self.skipTest(f"this system cannot make a link here: {error}")
            self.assertFalse(build.cache_is_stale(CACHE.format(real), str(Path(tmp) / "shortcut" / "firmware")))


class ErrorExcerpt(unittest.TestCase):
    def test_a_line_that_names_a_problem_is_shown_with_the_four_lines_after_it(self):
        log = "\n".join(["[1/9] Building", "main.cpp:3: error: no such thing", "a", "b", "c", "d", "e", "f"])
        self.assertEqual(build.error_excerpt(log), ["main.cpp:3: error: no such thing", "a", "b", "c", "d"])

    def test_problems_far_apart_are_separated_as_grep_does_and_close_ones_run_on(self):
        lines = [f"line {n}" for n in range(30)]
        lines[2], lines[4], lines[20] = "FAILED: main.cpp.obj", "undefined reference to `x'", "CMake Error at x"
        self.assertEqual(build.error_excerpt("\n".join(lines)),
                         lines[2:9] + ["--"] + lines[20:25])

    def test_a_long_list_of_problems_is_cut_at_60_lines(self):
        self.assertEqual(len(build.error_excerpt("\n".join(["error"] * 200))), 60)

    def test_without_such_a_line_the_end_of_the_log_is_shown(self):
        lines = [f"line {n}" for n in range(100)]
        self.assertEqual(build.error_excerpt("\n".join(lines)), lines[-30:])
        self.assertEqual(build.error_excerpt(""), [])


class BuildStamp(unittest.TestCase):
    def test_every_build_leaves_its_id_for_the_firmware_and_for_the_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            build.write_build_id(tmp, "20261207-101500")
            header = Path(tmp, "firmware", "generated", "build_id.h").read_bytes()
            self.assertEqual(header, b'/* Written by tools/build.py on every build. */\n'
                                     b'#define BUILD_ID "20261207-101500"\n')
            self.assertEqual(Path(tmp, "build", "build_id.txt").read_bytes(), b"20261207-101500\n")


class Handover(unittest.TestCase):
    def test_the_pack_holds_the_folder_the_generator_and_its_settings_and_no_leftovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "handover", "model-library")
            (source / "example").mkdir(parents=True)
            (source / "README.md").write_text("read me")
            (source / "example" / "model.tflite").write_bytes(b"\x00" * 100)
            (source / ".DS_Store").write_text("left by the Finder")
            (source / "example" / "__pycache__").mkdir()
            (source / "example" / "__pycache__" / "x.pyc").write_text("left by Python")
            Path(tmp, "tools").mkdir()
            for name in ("gen_model_lib.py", "vela.ini"):
                Path(tmp, "tools", name).write_text(name)

            for _ in range(2):          # a second run replaces the first
                archive = make_handover.pack(tmp)
            self.assertEqual(Path(archive), Path(tmp, "build", "handover", "m55m1-model-library.zip"))
            folder = Path(tmp, "build", "handover", "m55m1-model-library")
            files = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))
            self.assertEqual(files, ["README.md", "example", "example/model.tflite", "gen_model_lib.py", "vela.ini"])
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(sorted(z.namelist()), [
                    "m55m1-model-library/",
                    "m55m1-model-library/README.md",
                    "m55m1-model-library/example/",
                    "m55m1-model-library/example/model.tflite",
                    "m55m1-model-library/gen_model_lib.py",
                    "m55m1-model-library/vela.ini",
                ])
                self.assertEqual(z.read("m55m1-model-library/vela.ini"), b"vela.ini")

    def test_the_check_it_names_uses_the_python_that_has_the_tools(self):
        # A plain "python" has no numpy on a fresh machine: seen in the first Windows test.
        script = "build/handover/m55m1-model-library/selftest.py"
        self.assertEqual(make_handover.check_command("windows"), ".venv/Scripts/python.exe " + script)
        for system in ("macos", "linux"):
            self.assertEqual(make_handover.check_command(system), ".venv/bin/python " + script)
        self.assertTrue((ROOT / "handover" / "model-library" / "selftest.py").is_file())


if __name__ == "__main__":
    unittest.main()
