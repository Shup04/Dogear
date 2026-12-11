from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dogear.panel import _date_range, _folder_uri


class PanelTests(unittest.TestCase):
    def test_archive_folder_is_still_inside_workspace_on_click(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "school"
            folder = root / "Lab #2"
            folder.mkdir(parents=True)
            self.assertEqual(_folder_uri(root, folder), folder.as_uri())
            folder.rmdir()
            with self.assertRaises(ValueError):
                _folder_uri(root, folder)
            folder.symlink_to(Path(temp), target_is_directory=True)
            with self.assertRaises(ValueError):
                _folder_uri(root, folder)

    def test_week_spanning_new_year_shows_both_years(self):
        text = _date_range({"start": "2026-12-29", "end": "2027-01-04"})
        self.assertIn("2026", text)
        self.assertIn("2027", text)
