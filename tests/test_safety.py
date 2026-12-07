"""Guards that keep the tools from harming the person who runs them.

Run:  .venv/bin/python -m unittest discover -s tests
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import gen_model_lib  # noqa: E402
import link  # noqa: E402
import view  # noqa: E402
from pack_dataset import clean_class_name, highest_photo_number  # noqa: E402
from view import asset_file  # noqa: E402


def firmware(stack=0x20100000, reset=0x00100401, size=4096):
    """The first bytes of a real application image: stack pointer, reset address, then code."""
    return stack.to_bytes(4, "little") + reset.to_bytes(4, "little") + bytes(size - 8)


def plant_link(test, link_path, target):
    """Make a link to the target. Where the system does not allow that, skip the test:
    Windows keeps links for administrators unless its developer mode is on."""
    try:
        link_path.symlink_to(target)
    except (OSError, NotImplementedError) as error:
        test.skipTest(f"this system cannot make a link here: {error}")


def use_lock(test, path):
    """Point the tools at a lock file of the test's own, until the test ends."""
    original, link.LOCK_FILE = link.LOCK_FILE, path
    test.addCleanup(setattr, link, "LOCK_FILE", original)


class ClassNames(unittest.TestCase):
    def test_a_typed_name_is_stored_in_lower_case_with_underscores(self):
        self.assertEqual(clean_class_name("  Red Apple "), "red_apple")

    def test_a_name_that_would_leave_the_dataset_folder_is_refused(self):
        for name in ("../../x", "/tmp/x", "a/b", "..", "", "x" * 33, "ap\x00ple", ".hidden", "a\\b"):
            self.assertIsNone(clean_class_name(name), name)

    def test_line_breaks_and_spaces_never_reach_a_folder_name(self):
        self.assertEqual(clean_class_name("apple\n"), "apple")
        self.assertEqual(clean_class_name("red\napple"), "red_apple")


class PhotoNumbers(unittest.TestCase):
    def test_new_photos_count_on_from_the_highest_number_so_none_is_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for n in (1, 2, 40):                # 3 to 39 were taken out on the recorder page
                (folder / f"apple_{n:04d}.png").touch()
            self.assertEqual(highest_photo_number(folder), 40)

    def test_an_empty_class_starts_at_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(highest_photo_number(Path(tmp)), 0)


class FirmwareCheck(unittest.TestCase):
    def test_a_real_image_is_accepted(self):
        self.assertIsNone(link.firmware_problem(firmware()))

    def test_the_firmware_built_in_this_repo_is_accepted(self):
        built = ROOT / "build" / "firmware.bin"
        if not built.exists():
            self.skipTest("no build/firmware.bin here")
        self.assertIsNone(link.firmware_problem(built.read_bytes()))

    def test_any_other_file_is_refused_before_it_is_sent(self):
        for name, data in {"a text file": b"hello, this is not a firmware\n" * 40,
                           "a model": b"\x1c\x00\x00\x00TFL3" + bytes(4000),
                           "an empty file": b"",
                           "zeros": bytes(4096)}.items():
            self.assertIsNotNone(link.firmware_problem(data), name)

    def test_an_image_too_big_for_the_update_over_usb_is_refused(self):
        self.assertIsNotNone(link.firmware_problem(firmware(size=link.UPDATE_MAX_BYTES + 4)))


class ModelLibraryOutput(unittest.TestCase):
    def test_only_the_tools_own_files_are_cleared_from_the_output_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "src").mkdir()
            (out / "src" / "model.c").write_text("old")
            (out / gen_model_lib.FLOAT_ABI / "lib").mkdir(parents=True)
            (out / "manifest.json").write_text("{}")
            (out / "my_notes.txt").write_text("keep me")
            (out / "other_project").mkdir()
            (out / "other_project" / "main.c").write_text("keep me too")
            gen_model_lib.clear_outputs(out)
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["my_notes.txt", "other_project"])
            self.assertEqual((out / "other_project" / "main.c").read_text(), "keep me too")

    def test_a_class_name_longer_than_the_limit_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "m.tflite"
            with self.assertRaises(SystemExit):
                gen_model_lib.read_labels(model, "ok," + "x" * (gen_model_lib.MAX_LABEL + 1), None)
            self.assertEqual(gen_model_lib.read_labels(model, "empty,person", None), ["empty", "person"])


class PortLock(unittest.TestCase):
    def test_the_lock_is_not_written_through_a_planted_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            victim = Path(tmp) / "victim.txt"
            victim.write_text("important")
            lock = Path(tmp) / "lock"
            plant_link(self, lock, victim)
            original, link.LOCK_FILE = link.LOCK_FILE, lock
            try:
                with self.assertRaises(OSError):
                    link.claim_port()
            finally:
                link.LOCK_FILE = original
            self.assertEqual(victim.read_text(), "important")

    def test_a_system_without_the_no_follow_flag_still_refuses_a_planted_link(self):
        flag = getattr(os, "O_NOFOLLOW", None)      # Windows has none to begin with
        with tempfile.TemporaryDirectory() as tmp:
            victim = Path(tmp) / "victim.txt"
            victim.write_text("important")
            planted, plain = Path(tmp) / "planted", Path(tmp) / "plain"
            plant_link(self, planted, victim)
            original = link.LOCK_FILE
            if flag is not None:
                del os.O_NOFOLLOW   # as on Windows
            try:
                link.LOCK_FILE = planted
                with self.assertRaises(OSError):
                    link.claim_port()
                link.LOCK_FILE = plain
                link.claim_port()
                self.assertEqual(plain.read_text().strip(), str(os.getpid()))
            finally:
                if flag is not None:
                    os.O_NOFOLLOW = flag
                link.LOCK_FILE = original
            self.assertEqual(victim.read_text(), "important")

    def test_a_claim_counts_only_while_its_process_lives(self):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        with tempfile.TemporaryDirectory() as tmp:
            original, link.LOCK_FILE = link.LOCK_FILE, Path(tmp) / "lock"
            try:
                self.assertFalse(link.port_is_claimed(), "no lock file, no claim")
                link.claim_port()
                self.assertTrue(link.port_is_claimed(), "this process holds the claim")
                link.LOCK_FILE.write_text(f"{gone.pid}\n")
                self.assertFalse(link.port_is_claimed(), "a claim left by an ended tool does not count")
                link.LOCK_FILE.write_text("not a number\n")
                self.assertFalse(link.port_is_claimed())
            finally:
                link.LOCK_FILE = original

    def test_the_windows_way_of_asking_for_a_process_keeps_a_wide_handle_whole(self):
        # That branch never ran on a real Windows. Here it runs against a stand-in for kernel32.
        from ctypes import wintypes
        wide_handle = 0x100000001               # does not fit in 32 bits
        kernel = mock.MagicMock()
        kernel.OpenProcess.return_value = wide_handle

        def still_running(_handle, code):
            code._obj.value = 259
            return 1

        kernel.GetExitCodeProcess.side_effect = still_running
        with mock.patch.object(link.os, "name", "nt"), mock.patch("ctypes.WinDLL", create=True, return_value=kernel):
            self.assertTrue(link.process_alive(4242))
            kernel.OpenProcess.return_value = 0     # Windows knows no such process
            self.assertFalse(link.process_alive(4243))
        self.assertIs(kernel.OpenProcess.restype, wintypes.HANDLE)
        self.assertEqual(kernel.GetExitCodeProcess.argtypes[0], wintypes.HANDLE)
        kernel.CloseHandle.assert_called_once_with(wide_handle)

    def test_an_empty_lock_file_claims_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            use_lock(self, Path(tmp) / "lock")
            link.LOCK_FILE.write_text("")
            self.assertFalse(link.port_is_claimed())
            link.LOCK_FILE.write_text("0\n")        # to the system, process 0 is this whole group
            self.assertFalse(link.port_is_claimed())

    def test_a_lock_file_that_cannot_be_read_claims_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            use_lock(self, Path(tmp) / "lock")
            link.claim_port()
            with mock.patch.object(Path, "read_text", side_effect=PermissionError("in use")):
                self.assertFalse(link.port_is_claimed())

    def test_the_release_removes_the_lock_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            use_lock(self, Path(tmp) / "lock")
            link.claim_port()
            link.release_port()
            self.assertFalse(link.LOCK_FILE.exists())
            link.release_port()                     # nothing to remove is fine too

    def test_a_lock_that_cannot_be_deleted_is_emptied_instead(self):
        # Windows refuses to delete a file while another program has it open.
        with tempfile.TemporaryDirectory() as tmp:
            use_lock(self, Path(tmp) / "lock")
            link.claim_port()
            self.assertTrue(link.port_is_claimed())
            with mock.patch.object(Path, "unlink", side_effect=PermissionError("in use")), \
                    mock.patch.object(link.time, "sleep"):
                link.release_port()
            self.assertEqual(link.LOCK_FILE.read_text(), "")
            self.assertFalse(link.port_is_claimed())

    def test_a_lock_that_can_be_neither_deleted_nor_emptied_does_not_stop_the_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            use_lock(self, Path(tmp) / "lock")
            link.claim_port()
            with mock.patch.object(Path, "unlink", side_effect=PermissionError("in use")), \
                    mock.patch.object(link, "write_lock", side_effect=PermissionError("in use")), \
                    mock.patch.object(link.time, "sleep"):
                link.release_port()

    def test_a_claim_waits_for_a_reader_to_let_go_of_the_lock_file(self):
        real_open, refusals = os.open, [PermissionError("in use"), PermissionError("in use")]

        def busy_at_first(*args, **kwargs):
            if refusals:
                raise refusals.pop()
            return real_open(*args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            use_lock(self, Path(tmp) / "lock")
            with mock.patch.object(link.os, "open", side_effect=busy_at_first), \
                    mock.patch.object(link.time, "sleep"):
                link.claim_port()
            self.assertEqual(refusals, [])
            self.assertTrue(link.port_is_claimed())


class FindTheBoard(unittest.TestCase):
    def test_only_the_demo_firmware_counts_among_nuvoton_devices(self):
        ports = [SimpleNamespace(device="COM3", vid=0x0416, pid=0xB002),     # this demo's firmware
                 SimpleNamespace(device="COM4", vid=0x0416, pid=0x5200),     # another Nuvoton device
                 SimpleNamespace(device="COM5", vid=0x0416, pid=0x0470),     # the board's bootloader
                 SimpleNamespace(device="COM6", vid=0x0483, pid=0xB002),     # another maker
                 SimpleNamespace(device="COM1", vid=None, pid=None)]         # a port that is not on USB
        self.assertEqual(link.board_ports(ports), ["COM3"])
        self.assertEqual(link.board_ports([]), [])

    def test_the_ids_are_the_ones_the_firmware_announces(self):
        header = (ROOT / "firmware" / "vendor" / "Device" / "VCOM" / "vcom_serial.h").read_text(encoding="utf-8")
        self.assertIn(f"#define USBD_VID        0x{link.NUVOTON_VID:04X}", header)
        self.assertIn(f"#define USBD_PID        0x{link.DEMO_PID:04X}", header)


class PageAssets(unittest.TestCase):
    def test_the_pages_get_their_style_sheet_logo_and_fonts(self):
        for name in ("style.css", "logo.svg", "InterVariable.woff2", "JetBrainsMono-Medium.woff2"):
            self.assertEqual(asset_file(name), ROOT / "demo" / "assets" / name, name)

    def test_nothing_outside_the_assets_folder_is_served(self):
        for name in ("../view.html", "../../LICENSE", "/etc/passwd", "a/style.css", "..", "", "style.css/",
                     "Inter-OFL.txt", ".style.css", "style.css\x00", "%2e%2e/view.html"):
            self.assertIsNone(asset_file(name), name)


class PageServer(unittest.TestCase):
    def test_a_second_server_cannot_take_the_port_so_already_running_is_noticed(self):
        # Windows would let two servers share a port that both asked to reuse.
        handler = view.make_handler(view.State(), 0)
        first = view.PageServer(("127.0.0.1", 0), handler)      # port 0: any free port
        try:
            with self.assertRaises(OSError):
                view.PageServer(first.server_address, handler).server_close()
        finally:
            first.server_close()


if __name__ == "__main__":
    unittest.main()
