from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dogear.brief import date_range, folder_uri


class PanelTests(unittest.TestCase):
    def test_archive_folder_is_still_inside_workspace_on_click(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "school"
            folder = root / "Lab #2"
            folder.mkdir(parents=True)
            self.assertEqual(folder_uri(root, folder), folder.as_uri())
            folder.rmdir()
            with self.assertRaises(ValueError):
                folder_uri(root, folder)
            folder.symlink_to(Path(temp), target_is_directory=True)
            with self.assertRaises(ValueError):
                folder_uri(root, folder)

    def test_week_spanning_new_year_shows_both_years(self):
        text = date_range({"start": "2026-12-29", "end": "2027-01-04"})
        self.assertIn("2026", text)
        self.assertIn("2027", text)
