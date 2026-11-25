"""Guards that keep the tools from harming the person who runs them.

Run:  .venv/bin/python -m unittest discover -s tests
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import gen_model_lib  # noqa: E402
import link  # noqa: E402
from pack_dataset import clean_class_name, highest_photo_number  # noqa: E402
from view import asset_file  # noqa: E402


def firmware(stack=0x20100000, reset=0x00100401, size=4096):
    """The first bytes of a real application image: stack pointer, reset address, then code."""
    return stack.to_bytes(4, "little") + reset.to_bytes(4, "little") + bytes(size - 8)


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
            lock.symlink_to(victim)
            original, link.LOCK_FILE = link.LOCK_FILE, lock
            try:
                with self.assertRaises(OSError):
                    link.claim_port()
            finally:
                link.LOCK_FILE = original
            self.assertEqual(victim.read_text(), "important")

    def test_a_system_without_the_no_follow_flag_still_refuses_a_planted_link(self):
        flag = os.O_NOFOLLOW
        with tempfile.TemporaryDirectory() as tmp:
            victim = Path(tmp) / "victim.txt"
            victim.write_text("important")
            planted, plain = Path(tmp) / "planted", Path(tmp) / "plain"
            planted.symlink_to(victim)
            original = link.LOCK_FILE
            del os.O_NOFOLLOW       # as on Windows
            try:
                link.LOCK_FILE = planted
                with self.assertRaises(OSError):
                    link.claim_port()
                link.LOCK_FILE = plain
                link.claim_port()
                self.assertEqual(plain.read_text().strip(), str(os.getpid()))
            finally:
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


class PageAssets(unittest.TestCase):
    def test_the_pages_get_their_style_sheet_logo_and_fonts(self):
        for name in ("style.css", "logo.svg", "InterVariable.woff2", "JetBrainsMono-Medium.woff2"):
            self.assertEqual(asset_file(name), ROOT / "demo" / "assets" / name, name)

    def test_nothing_outside_the_assets_folder_is_served(self):
        for name in ("../view.html", "../../LICENSE", "/etc/passwd", "a/style.css", "..", "", "style.css/",
                     "Inter-OFL.txt", ".style.css", "style.css\x00", "%2e%2e/view.html"):
            self.assertIsNone(asset_file(name), name)


if __name__ == "__main__":
    unittest.main()
