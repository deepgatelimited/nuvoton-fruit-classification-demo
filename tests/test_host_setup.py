"""The setup: what it accepts, what it asks for, and which Python it picks for the tools.

Run:  .venv/bin/python -m unittest discover -s tests
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import host_setup  # noqa: E402

SYSTEMS = ("macos", "linux", "windows")
PY_313 = (["py", "-3.13"], (3, 13))
PY_311 = (["py", "-3.11"], (3, 11))


class Report(unittest.TestCase):
    def test_the_lines_keep_the_form_the_guide_tells_agents_to_look_for(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            host_setup.say("ok", "cmake")
            host_setup.say("MISSING", "ninja: brew install ninja")
            host_setup.say("todo", "no model yet: ./board deploy MODEL.tflite")
            host_setup.say("...", "installing the Python tools. This takes about 3 minutes.")
        self.assertEqual(out.getvalue().splitlines(), [
            "ok       cmake",
            "MISSING  ninja: brew install ninja",
            "todo     no model yet: ./board deploy MODEL.tflite",
            "...      installing the Python tools. This takes about 3 minutes.",
        ])

    def test_every_system_has_a_hint_for_everything_the_setup_checks(self):
        for system in SYSTEMS:
            for program in ("arm-none-eabi-gcc", "cmake", "ninja", "git", "python"):
                self.assertTrue(host_setup.HINTS[system][program], (system, program))

    def test_the_hints_of_macos_are_the_ones_it_always_gave(self):
        hints = host_setup.HINTS["macos"]
        self.assertEqual(hints["arm-none-eabi-gcc"],
                         "Arm GNU toolchain, version 13 or newer (brew install --cask gcc-arm-embedded)")
        self.assertEqual(hints["cmake"], "version 3.20 or newer (brew install cmake)")
        self.assertEqual(hints["ninja"], "brew install ninja")
        self.assertEqual(hints["git"], "needed to fetch Nuvoton's board package")

    def test_only_macos_is_pointed_to_homebrew(self):
        for system in ("linux", "windows"):
            for hint in host_setup.HINTS[system].values():
                self.assertNotIn("brew", hint)


class Compiler(unittest.TestCase):
    def test_version_13_and_newer_will_do(self):
        for answer in ("13.3.1\n", "13.2.1", "14.3.1\r\n", "15"):
            self.assertIsNone(host_setup.compiler_problem(answer), answer)

    def test_an_older_compiler_is_named_with_its_version(self):
        self.assertEqual(host_setup.compiler_problem("10.3.1\n"), "version 10.3.1 is too old")
        self.assertEqual(host_setup.compiler_problem("12.2.1"), "version 12.2.1 is too old")

    def test_a_compiler_that_gives_no_version_does_not_count_as_installed(self):
        for answer in (None, "", "command not found"):
            self.assertEqual(host_setup.compiler_problem(answer), "it is installed but does not run")


class PythonForTheTools(unittest.TestCase):
    def test_the_running_python_is_used_when_vela_comes_ready_made_for_it(self):
        for version in ((3, 10), (3, 11), (3, 12), (3, 13)):
            for system in SYSTEMS:
                self.assertEqual(host_setup.choose_python(version, [PY_313], system), ("this", None))

    def test_beside_a_python_that_is_too_new_or_too_old_another_one_is_taken(self):
        for running in ((3, 14), (3, 15), (3, 9)):
            self.assertEqual(host_setup.choose_python(running, [PY_313, PY_311], "windows"), (["py", "-3.13"], None))
            self.assertEqual(host_setup.choose_python(running, [PY_311], "macos"), (["py", "-3.11"], None))

    def test_with_python_3_14_alone_windows_stops_and_the_others_go_on_and_build_vela(self):
        self.assertEqual(host_setup.choose_python((3, 14), [], "windows"), (None, "too new"))
        self.assertEqual(host_setup.choose_python((3, 14), [(["py", "-3.9"], (3, 9))], "windows"), (None, "too new"))
        for system in ("macos", "linux"):
            self.assertEqual(host_setup.choose_python((3, 14), [], system), ("this", None))

    def test_a_python_older_than_3_10_alone_will_not_do_anywhere(self):
        for system in SYSTEMS:
            self.assertEqual(host_setup.choose_python((3, 9), [], system), (None, "too old"))

    def test_the_other_pythons_are_looked_for_from_3_13_down_to_3_10_then_by_their_plain_names(self):
        self.assertEqual(host_setup.other_pythons("windows"),
                         [["py", "-3.13"], ["py", "-3.12"], ["py", "-3.11"], ["py", "-3.10"], ["python"], ["python3"]])
        for system in ("macos", "linux"):
            self.assertEqual(host_setup.other_pythons(system),
                             [["python3.13"], ["python3.12"], ["python3.11"], ["python3.10"], ["python3"], ["python"]])

    def test_a_python_must_really_run_to_count(self):
        self.assertEqual(host_setup.python_version([sys.executable]), tuple(sys.version_info[:2]))
        self.assertIsNone(host_setup.python_version(["no-such-python-anywhere"]))
        # Like the "python" of a fresh Windows: it starts, says something else and fails.
        self.assertIsNone(host_setup.python_version([sys.executable, "-c", "import sys; sys.exit(9)", "--"]))


class MakeVenv(unittest.TestCase):
    """A computer whose only Python is 3.14, and without uv. Nothing is really started."""

    def make(self, system):
        started = []

        def record(command):
            started.append(command)
            return 0

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(host_setup.shutil, "which", return_value=None), \
                mock.patch.object(host_setup, "python_version", return_value=None), \
                mock.patch.object(host_setup.sys, "version_info", (3, 14, 0, "final", 0)), \
                mock.patch.object(host_setup, "quiet", side_effect=record):
            return host_setup.make_venv(tmp, system), started, os.path.join(tmp, ".venv")

    def test_windows_stops_with_the_reason_and_what_to_install(self):
        (message, stop_here), started, venv = self.make("windows")
        self.assertTrue(stop_here)
        self.assertEqual(started, [], "no venv is made from a Python that cannot take the tools")
        for part in ("Python 3.14 only", "ethos-u-vela 5.2.0", "up to Python 3.13",
                     "winget install Python.Python.3.13"):
            self.assertIn(part, message)

    def test_macos_and_linux_go_on_with_it_as_before(self):
        for system in ("macos", "linux"):
            problem, started, venv = self.make(system)
            self.assertIsNone(problem)
            self.assertEqual(started, [[sys.executable, "-m", "venv", venv]])


class FolderPath(unittest.TestCase):
    def test_windows_is_told_about_a_long_path(self):
        long_path = "C:\\Users\\thomas\\Documents\\" + "x" * 60
        warnings = host_setup.path_warnings(long_path, "windows")
        self.assertEqual(len(warnings), 1)
        self.assertIn(f"has {len(long_path)} characters", warnings[0])

    def test_windows_is_told_about_letters_the_compiler_may_not_handle(self):
        warnings = host_setup.path_warnings("C:\\Users\\J\u00fcrgen\\demo", "windows")
        self.assertEqual(len(warnings), 1)
        self.assertIn("plain", warnings[0])

    def test_a_short_plain_path_and_every_path_on_macos_and_linux_pass_in_silence(self):
        self.assertEqual(host_setup.path_warnings("C:\\m55m1-vision-demo", "windows"), [])
        for system in ("macos", "linux"):
            self.assertEqual(host_setup.path_warnings("/Users/J\u00fcrgen/" + "x" * 300, system), [])


class BoardPackage(unittest.TestCase):
    def test_a_package_that_is_there_is_left_alone_and_needs_no_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp, "third_party", "M55M1BSP")
            package.mkdir(parents=True)
            (package / "marker").write_text("as downloaded")
            self.assertIsNone(host_setup.fetch_board_package(tmp))
            self.assertEqual((package / "marker").read_text(), "as downloaded")

    def test_the_package_is_pinned_to_the_commit_the_demo_was_tested_with(self):
        self.assertEqual(host_setup.BSP_TAG, "V3.01.005")
        self.assertEqual(host_setup.BSP_COMMIT, "adb58c8527521738a2423f39d61e092241d0da52")


if __name__ == "__main__":
    unittest.main()
