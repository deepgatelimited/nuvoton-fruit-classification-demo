"""The entry point: which tools each ./board command starts, on each system.

Nothing is started here except in the last class. The plans are read, so the Windows ones
are checked on a Mac too.

Run:  .venv/bin/python -m unittest discover -s tests
"""
import contextlib
import io
import os
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import board  # noqa: E402

SYSTEMS = ("macos", "linux", "windows")
MODEL_ARGS = ["model.tflite", "--labels", "no person,person"]


class Plans(unittest.TestCase):
    """A folder that is set up: it has the Python of .venv, as each system names it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        for system in SYSTEMS:
            python = Path(board.venv_python(self.root, system))
            python.parent.mkdir(parents=True, exist_ok=True)
            python.touch()
            python.chmod(0o755)

    def tool(self, name):
        return os.path.join(self.root, "tools", name)

    def commands(self, command, args=(), system="macos"):
        lines, commands = board.plan(command, list(args), root=self.root, system=system)
        return commands

    def stop(self, command, args=(), system="macos"):
        with self.assertRaises(board.Stop) as caught:
            board.plan(command, list(args), root=self.root, system=system)
        return caught.exception


class VenvPython(unittest.TestCase):
    def test_windows_keeps_the_python_of_the_venv_in_another_place(self):
        self.assertEqual(board.venv_python("root", "windows"), os.path.join("root", ".venv", "Scripts", "python.exe"))
        for system in ("macos", "linux"):
            self.assertEqual(board.venv_python("root", system), os.path.join("root", ".venv", "bin", "python"))

    def test_this_machine_is_one_of_the_three_systems(self):
        self.assertIn(board.this_system(), SYSTEMS)


class OneToolCommands(Plans):
    def test_each_command_starts_its_tool_with_the_python_of_the_venv_and_the_arguments(self):
        tools = {
            "info": ["link.py", "info"],
            "watch": ["link.py", "watch"],
            "snap": ["link.py", "snap"],
            "capture": ["link.py", "capture"],
            "flash": ["link.py", "flash"],
            "view": ["view.py"],
            "record": ["view.py", "--record"],
            "pack": ["pack_dataset.py"],
            "build": ["build.py"],
            "handover": ["make_handover.py"],
        }
        for system in SYSTEMS:
            python = board.venv_python(self.root, system)
            for command, (tool, *fixed) in tools.items():
                expected = [[python, self.tool(tool)] + fixed + ["--some", "argument"]]
                self.assertEqual(self.commands(command, ["--some", "argument"], system), expected, (system, command))

    def test_setup_runs_with_the_python_that_started_board_py_because_there_is_no_venv_yet(self):
        with tempfile.TemporaryDirectory() as empty:
            for system in SYSTEMS:
                lines, commands = board.plan("setup", [], root=empty, system=system, this_python="python-here")
                self.assertEqual(commands, [["python-here", os.path.join(empty, "tools", "host_setup.py")]])
        self.assertEqual(board.plan("setup", [], root=self.root)[1][0][0], sys.executable)

    def test_every_other_command_asks_for_the_setup_first(self):
        with tempfile.TemporaryDirectory() as empty:
            for command in ("info", "watch", "snap", "capture", "flash", "view", "record", "pack", "build",
                            "deploy", "deploy-lib", "handover"):
                with self.assertRaises(board.Stop) as caught:
                    board.plan(command, list(MODEL_ARGS), root=empty, system="macos")
                self.assertEqual((caught.exception.message, caught.exception.code),
                                 ("Not set up yet. Run: ./board setup", 1), command)

    def test_the_tools_behind_the_commands_exist(self):
        for name in ("link.py", "view.py", "pack_dataset.py", "build.py", "make_handover.py", "host_setup.py",
                     "gen_model.py", "gen_model_lib.py", "flash_raw.py", "flash_win.py"):
            self.assertTrue((ROOT / "tools" / name).is_file(), name)


class Deploy(Plans):
    def flash_and_check(self, python):
        return [[python, self.tool("link.py"), "flash"],
                [python, self.tool("link.py"), "watch", "--seconds", "3", "--summary"]]

    def test_deploy_makes_the_model_files_builds_flashes_and_checks(self):
        for system in SYSTEMS:
            python = board.venv_python(self.root, system)
            self.assertEqual(self.commands("deploy", MODEL_ARGS + ["--cpu-only"], system),
                             [[python, self.tool("gen_model.py")] + MODEL_ARGS + ["--cpu-only"],
                              [python, self.tool("build.py"), "-DMODEL_PACKAGE="]] + self.flash_and_check(python))

    def test_no_flash_stops_after_the_build_wherever_it_stands_and_stays_out_of_the_generator(self):
        python = board.venv_python(self.root, "macos")
        build_only = [[python, self.tool("gen_model.py")] + MODEL_ARGS,
                      [python, self.tool("build.py"), "-DMODEL_PACKAGE="]]
        for position in range(len(MODEL_ARGS) + 1):
            args = MODEL_ARGS[:position] + ["--no-flash"] + MODEL_ARGS[position:]
            self.assertEqual(self.commands("deploy", args), build_only, args)

    def test_deploy_lib_makes_the_library_then_builds_with_it(self):
        for system in SYSTEMS:
            python = board.venv_python(self.root, system)
            library = os.path.join(self.root, "build", "model_library")
            package = board.cmake_path(os.path.join(library, "hard"), system)
            build_only = [[python, self.tool("gen_model_lib.py")] + MODEL_ARGS + ["--out", library],
                          [python, self.tool("build.py"), "-DMODEL_PACKAGE=" + package]]
            self.assertEqual(self.commands("deploy-lib", MODEL_ARGS, system), build_only + self.flash_and_check(python))
            self.assertEqual(self.commands("deploy-lib", ["--no-flash"] + MODEL_ARGS, system), build_only)
            self.assertEqual(self.commands("deploy-lib", MODEL_ARGS + ["--no-flash"], system), build_only)

    def test_deploy_lib_takes_a_library_that_exists_at_the_folders_root_or_under_hard(self):
        python = board.venv_python(self.root, "macos")
        for inside in ("", "hard"):
            with tempfile.TemporaryDirectory() as folder:
                package = os.path.join(folder, inside) if inside else folder
                for part, name in (("lib", "libmodel.a"), ("include", "model.h")):
                    os.makedirs(os.path.join(package, part))
                    Path(package, part, name).touch()
                build = [python, self.tool("build.py"), "-DMODEL_PACKAGE=" + os.path.abspath(package)]
                self.assertEqual(self.commands("deploy-lib", [folder]), [build] + self.flash_and_check(python))
                self.assertEqual(self.commands("deploy-lib", ["--no-flash", folder]), [build])

    def test_a_folder_without_a_library_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            stop = self.stop("deploy-lib", [folder])
            self.assertEqual(stop.code, 1)
            self.assertEqual(stop.message, f"No model library in {folder}. Expected lib/libmodel.a and "
                                           "include/model.h, at its root or under hard/.")

    def test_without_a_model_the_usage_is_shown(self):
        for command in ("deploy", "deploy-lib"):
            for args in ([], ["--no-flash"]):
                stop = self.stop(command, args)
                self.assertEqual(stop.code, 2)
                self.assertTrue(stop.message.startswith(f"Usage: ./board {command} "), stop.message)

    def test_cmake_gets_forward_slashes_on_windows(self):
        self.assertEqual(board.cmake_path("C:\\Users\\someone\\demo\\build\\model_library\\hard", "windows"),
                         "C:/Users/someone/demo/build/model_library/hard")
        self.assertEqual(board.cmake_path("/home/me/odd\\name", "linux"), "/home/me/odd\\name")


class Recover(Plans):
    def setUp(self):
        super().setUp()
        self.firmware = os.path.join(self.root, "build", "firmware.bin")
        os.makedirs(os.path.dirname(self.firmware))
        Path(self.firmware).touch()

    def test_on_macos_it_says_what_comes_then_asks_for_the_password(self):
        python = board.venv_python(self.root, "macos")
        lines, commands = board.plan("recover", [], root=self.root, system="macos")
        self.assertEqual(lines, ["First your Mac password. After that this waits for the board, "
                                 "and you press the buttons."])
        self.assertEqual(commands, [["sudo", python, "-I", "-S", self.tool("flash_raw.py"), self.firmware]])

    def test_on_windows_it_copies_the_file_without_admin_rights(self):
        python = board.venv_python(self.root, "windows")
        lines, commands = board.plan("recover", [], root=self.root, system="windows")
        self.assertEqual((lines, commands), ([], [[python, self.tool("flash_win.py"), self.firmware]]))

    def test_another_firmware_file_can_be_named(self):
        other = os.path.join(self.root, "other.bin")
        Path(other).touch()
        self.assertEqual(self.commands("recover", [other], "windows")[0][-1], other)

    def test_without_a_firmware_nothing_is_started(self):
        os.remove(self.firmware)
        for system in ("macos", "windows"):
            stop = self.stop("recover", [], system)
            self.assertEqual(stop.message, f"No firmware at {self.firmware}. Run ./board build first.")
            self.assertEqual(stop.code, 1)

    def test_on_linux_it_says_that_there_is_no_tool_and_points_to_the_guide(self):
        stop = self.stop("recover", [], "linux")
        self.assertEqual(stop.code, 1)
        self.assertIn("no tool for the first flash on this system", stop.message)
        self.assertIn("AGENTS.md", stop.message)


class HelpAndMistakes(Plans):
    def test_help_shows_every_command(self):
        for word in ("help", "-h", "--help"):
            stop = self.stop(word)
            self.assertEqual(stop.code, 0)
            for command in ("setup", "info", "watch", "snap", "view", "record", "capture", "pack", "deploy",
                            "deploy-lib", "handover", "build", "flash", "recover"):
                self.assertRegex(stop.message, rf"(?m)^  {command} ", command)
            self.assertIn("--no-flash", stop.message)

    def test_the_help_of_macos_reads_as_it_always_did_plus_the_new_switch(self):
        lines = board.usage("macos").splitlines()
        self.assertEqual(lines[0], "Usage: ./board <command>")
        self.assertEqual(lines[-1], "  recover                   flash through the USB bootloader "
                                    "(needs buttons and the Mac password)")
        self.assertNotIn("Mac password", board.usage("windows"))

    def test_an_unknown_command_gets_the_help_and_exit_code_2(self):
        stop = self.stop("nonsense")
        self.assertEqual(stop.code, 2)
        self.assertEqual(stop.message, "Unknown command: nonsense\n" + board.usage("macos"))

    def test_main_prints_and_returns_the_code_without_starting_anything(self):
        for argv, code, first_line in (([], 0, "Usage: ./board <command>"),
                                       (["help"], 0, "Usage: ./board <command>"),
                                       (["nonsense"], 2, "Unknown command: nonsense")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(board.main(argv), code)
            self.assertEqual(out.getvalue().splitlines()[0], first_line)


class Children(unittest.TestCase):
    def test_the_exit_code_of_the_child_is_returned(self):
        self.assertEqual(board.run([sys.executable, "-c", "import sys; sys.exit(3)"]), 3)
        self.assertEqual(board.run([sys.executable, "-c", "pass"]), 0)

    @unittest.skipIf(os.name == "nt", "Windows cannot replace a process: there the tool stays a child")
    def test_on_macos_and_linux_the_last_tool_takes_the_place_of_board(self):
        # The tool prints its own process id. It must be the id of the process that was started as board.
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import board; "
                "board.replace_with([sys.executable, '-c', 'import os; print(os.getpid())'])")
        started = subprocess.Popen([sys.executable, "-c", code, str(ROOT / "tools")], stdout=subprocess.PIPE,
                                   universal_newlines=True)
        printed, _ = started.communicate(timeout=30)
        self.assertEqual(int(printed), started.pid)
        self.assertEqual(started.returncode, 0)

    def test_a_tool_that_cannot_take_the_place_is_reported_not_raised(self):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(board.replace_with([os.path.join("no", "such", "program")]), 127)
        self.assertIn("Could not start", said.getvalue())

    def test_a_tool_that_cannot_be_started_is_reported_not_raised(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(board.run([os.path.join("no", "such", "program")]), 127)
        self.assertIn("Could not start", out.getvalue())

    @unittest.skipIf(os.name == "nt", "Windows ends a process without telling it")
    def test_ending_board_from_outside_also_ends_the_tool_behind_it(self):
        # ./board view runs until it is stopped. An agent stops it by ending the process it started.
        tool = "import os, time; print(os.getpid(), flush=True); time.sleep(60)"
        starter = ("import sys; sys.path.insert(0, sys.argv[1]); import board; "
                   "sys.exit(board.run([sys.executable, '-c', sys.argv[2]]))")
        parent = subprocess.Popen([sys.executable, "-c", starter, str(ROOT / "tools"), tool],
                                  stdout=subprocess.PIPE, text=True)
        try:
            tool_pid = int(parent.stdout.readline())
            parent.send_signal(signal.SIGTERM)
            self.assertEqual(parent.wait(timeout=20), 128 + signal.SIGTERM)
            with self.assertRaises(ProcessLookupError):
                os.kill(tool_pid, 0)
        finally:
            parent.kill()
            parent.stdout.close()
            parent.wait()


class RemoveTree(unittest.TestCase):
    def test_a_folder_with_read_only_files_is_removed_and_a_missing_one_is_fine(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "clone"
            (folder / "objects").mkdir(parents=True)
            pack = folder / "objects" / "pack-1.idx"
            pack.write_text("read-only, as git leaves it")
            pack.chmod(stat.S_IREAD)
            board.remove_tree(str(folder))
            self.assertFalse(folder.exists())
            board.remove_tree(str(folder))


if __name__ == "__main__":
    unittest.main()
