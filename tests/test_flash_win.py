"""The first flash on Windows: which drive the tool takes for the board, and how it writes.

The drives here are made up, so the decisions are checked on any system. What Windows
itself answers is not tested here.

Run:  .venv/bin/python -m unittest discover -s tests
"""
import contextlib
import ctypes
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import flash_raw  # noqa: E402
import flash_win  # noqa: E402
from flash_win import Drive  # noqa: E402

REMOVABLE, FIXED = 2, 3
# The bootloader's drive as Nuvoton's sample lays it out: 2048 clusters of 2 sectors of 512 bytes.
BOARD = Drive("E:\\", REMOVABLE, "FAT", 512, 2, 2048)
USB_STICK = Drive("F:\\", REMOVABLE, "FAT32", 512, 64, 977000)
DISK = Drive("C:\\", FIXED, "NTFS", 512, 8, 62000000)


def firmware(size=4096):
    return (0x20100000).to_bytes(4, "little") + (0x00100401).to_bytes(4, "little") + bytes(range(256)) * (size // 256)


class DriveFacts(unittest.TestCase):
    def test_the_bootloader_drive_fits(self):
        self.assertIsNone(flash_win.drive_problem(BOARD))

    def test_the_cluster_size_does_not_matter_as_long_as_they_add_up_to_2_mb(self):
        for per_cluster, clusters in ((1, 4096), (4, 1024), (8, 512)):
            drive = BOARD._replace(sectors_per_cluster=per_cluster, clusters=clusters)
            self.assertIsNone(flash_win.drive_problem(drive))

    def test_a_drive_of_another_size_is_refused(self):
        for clusters in (2047, 2049, 4096, 0):
            self.assertIn("bytes of clusters", flash_win.drive_problem(BOARD._replace(clusters=clusters)))
        self.assertIn("bytes of clusters", flash_win.drive_problem(USB_STICK))

    def test_2_mb_in_sectors_of_another_size_is_refused(self):
        drive = BOARD._replace(bytes_per_sector=4096, sectors_per_cluster=1, clusters=512)
        self.assertIn("sectors", flash_win.drive_problem(drive))

    def test_another_file_system_is_refused(self):
        for file_system in ("NTFS", "exFAT", "UDF", "", None):
            self.assertIn("not FAT", flash_win.drive_problem(BOARD._replace(file_system=file_system)), file_system)

    def test_a_drive_that_is_not_removable_is_refused(self):
        self.assertIn("removable", flash_win.drive_problem(BOARD._replace(kind=FIXED)))
        self.assertIn("removable", flash_win.drive_problem(DISK))

    def test_the_name_of_the_drive_is_not_among_the_facts(self):
        self.assertNotIn("label", Drive._fields)


class PickDrive(unittest.TestCase):
    def test_the_one_drive_that_fits_is_taken_among_others(self):
        self.assertEqual(flash_win.pick_drive([DISK, BOARD, USB_STICK]), (BOARD, None))

    def test_no_drive_fits_yet(self):
        self.assertEqual(flash_win.pick_drive([DISK, USB_STICK]), (None, None))
        self.assertEqual(flash_win.pick_drive([]), (None, None))

    def test_two_drives_that_fit_are_both_left_alone(self):
        drive, problem = flash_win.pick_drive([BOARD, DISK, BOARD._replace(root="G:\\")])
        self.assertIsNone(drive)
        self.assertEqual(problem, "Expected one bootloader drive, found 2: E:\\, G:\\. Unplug the others.")


class RootFolder(unittest.TestCase):
    def test_a_fresh_bootloader_drive_shows_only_windows_own_folder(self):
        self.assertEqual(flash_win.unexpected_files(["System Volume Information"]), [])
        self.assertEqual(flash_win.unexpected_files(["SYSTEM VOLUME INFORMATION"]), [])
        self.assertEqual(flash_win.unexpected_files([]), [])

    def test_a_file_from_an_earlier_copy_is_noticed(self):
        self.assertEqual(flash_win.unexpected_files(["System Volume Information", "firmware.bin"]), ["firmware.bin"])
        self.assertEqual(flash_win.unexpected_files(["notes.txt", "a.bin"]), ["a.bin", "notes.txt"])


class FakeKernel:
    """Answers as Windows' kernel32 would, for made-up drives: letter -> (type, file system, numbers).

    The numbers come in the order of GetDiskFreeSpaceW: sectors per cluster, bytes per sector,
    free clusters, all clusters. A drive without a file system is one that is not ready.
    """

    def __init__(self, drives):
        self.drives = drives
        self.asked = []

    def GetLogicalDrives(self):
        return sum(1 << (ord(letter) - ord("A")) for letter in self.drives)

    def GetDriveTypeW(self, root):
        return self.drives[root[0]][0]

    def GetVolumeInformationW(self, root, _name, _name_size, _serial, _longest, _flags, file_system, _size):
        self.asked.append(root)
        if self.drives[root[0]][1] is None:
            return 0
        file_system.value = self.drives[root[0]][1]
        return 1

    def GetDiskFreeSpaceW(self, root, *references):
        for reference, number in zip(references, self.drives[root[0]][2]):
            reference._obj.value = number
        return 1


class AskingWindows(unittest.TestCase):
    """The code that asks Windows, run against a stand-in. It never ran on a real Windows yet."""

    def test_the_answers_of_windows_end_up_in_the_right_facts(self):
        kernel = FakeKernel({"C": (FIXED, "NTFS", (8, 512, 5, 62000000)),
                             "D": (REMOVABLE, None, None),                      # a card reader without a card
                             "E": (REMOVABLE, "FAT", (2, 512, 2048, 2048)),
                             "Z": (4, "NTFS", (8, 512, 5, 100))})               # a network drive
        self.assertEqual(flash_win.removable_drives(kernel), [BOARD])
        self.assertEqual(kernel.asked, ["D:\\", "E:\\"], "only removable drives are asked for more")

    def test_the_calls_into_windows_are_declared_and_error_boxes_are_switched_off(self):
        with mock.patch.object(ctypes, "WinDLL", create=True) as load:
            kernel = flash_win.open_kernel()
        load.assert_called_once_with("kernel32", use_last_error=True)
        kernel.SetErrorMode.assert_called_once_with(flash_win.NO_ERROR_BOXES)
        self.assertEqual(len(kernel.GetVolumeInformationW.argtypes), 8)
        self.assertEqual(len(kernel.GetDiskFreeSpaceW.argtypes), 5)
        self.assertEqual(len(kernel.GetDriveTypeW.argtypes), 1)


class Waiting(unittest.TestCase):
    def wait(self, rounds, seconds=120):
        """Run the wait against a list of answers, one per look. Returns (drive or exit message, looks used)."""
        answers = iter(rounds)
        looks = []

        def look():
            looks.append(1)
            return next(answers)

        with mock.patch.object(flash_win.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
            try:
                return flash_win.wait_for_board(seconds, look), len(looks)
            except SystemExit as stop:
                return str(stop), len(looks)

    def test_the_drive_is_taken_once_windows_gave_the_same_facts_twice(self):
        half_read = BOARD._replace(clusters=0)
        self.assertEqual(self.wait([[DISK], [DISK, half_read], [DISK, BOARD], [DISK, BOARD]]), (BOARD, 4))

    def test_two_drives_that_fit_stop_the_tool_before_anything_is_written(self):
        result, looks = self.wait([[BOARD, BOARD._replace(root="G:\\")]])
        self.assertIn("Expected one bootloader drive, found 2", result)
        self.assertIn("Nothing was written", result)

    def test_without_the_buttons_it_gives_up_after_the_wait(self):
        result, looks = self.wait([[DISK, USB_STICK]] * 3, seconds=-1)
        self.assertEqual(result, "Timed out. The board is not in bootloader mode.")


class Writing(unittest.TestCase):
    def test_the_file_is_firmware_bin_written_in_8_kb_pieces_in_order(self):
        image = firmware(20480)[:20000]
        steps = []
        with tempfile.TemporaryDirectory() as drive:
            flash_win.write_firmware(drive, image, steps.append)
            self.assertEqual([p.name for p in Path(drive).iterdir()], ["firmware.bin"])
            self.assertEqual(Path(drive, "firmware.bin").read_bytes(), image)
        self.assertEqual(steps, [40, 81, 100])

    def test_one_piece_is_one_flash_page_of_the_chip(self):
        self.assertEqual(flash_win.PIECE, 8 * 1024)
        self.assertEqual(flash_raw.APROM_BYTES % flash_win.PIECE, 0)


class FirmwareCheck(unittest.TestCase):
    """The check both first-flash tools make before they write, on macOS and on Windows."""

    def test_a_real_image_is_accepted_up_to_the_size_of_the_flash(self):
        self.assertIsNone(flash_raw.image_problem(firmware()))
        self.assertIsNone(flash_raw.image_problem(firmware()[:8] + bytes(flash_raw.APROM_BYTES - 8)))

    def test_the_firmware_built_in_this_repo_is_accepted(self):
        built = ROOT / "build" / "firmware.bin"
        if not built.exists():
            self.skipTest("no build/firmware.bin here")
        self.assertIsNone(flash_raw.image_problem(built.read_bytes()))

    def test_any_other_file_is_refused(self):
        for name, data in {"a text file": b"hello, this is not a firmware\n" * 40,
                           "a model": b"\x1c\x00\x00\x00TFL3" + bytes(4000),
                           "an empty file": b"",
                           "zeros": bytes(4096),
                           "more than the flash holds": firmware()[:8] + bytes(flash_raw.APROM_BYTES)}.items():
            self.assertIsNotNone(flash_raw.image_problem(data), name)

    def test_on_another_system_the_tool_checks_the_file_and_then_says_it_is_for_windows(self):
        if sys.platform == "win32":
            self.skipTest("on Windows the tool goes on to look for the drive")
        with tempfile.TemporaryDirectory() as tmp:
            good, bad = Path(tmp, "firmware.bin"), Path(tmp, "notes.bin")
            good.write_bytes(firmware())
            bad.write_bytes(b"not a firmware" * 100)
            for path, expected in ((bad, "does not look like an M55M1 application image"),
                                   (Path(tmp, "missing.bin"), "No firmware at"),
                                   (good, "This tool is for Windows")):
                with mock.patch.object(sys, "argv", ["flash_win.py", str(path)]), self.assertRaises(SystemExit) as stop:
                    flash_win.main()
                self.assertIn(expected, str(stop.exception.code), path.name)


if __name__ == "__main__":
    unittest.main()
