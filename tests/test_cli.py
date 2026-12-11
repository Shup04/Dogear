from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dogear.cli import main


class PlannerWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name)
        self.root = self.parent / "School"
        self.command("init")
        self.command("course", "Winter 2027", "PHYS 101")

    def command(self, *args, expected=0):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = main(["--workspace", str(self.root), *args])
        self.assertEqual(code, expected, errors.getvalue())
        return output.getvalue().strip()

    def test_working_copy_references_and_agenda(self):
        original = self.parent / "Lab.md"
        original.write_text("# Instructions\n")
        source_id = self.command("add", "PHYS 101", "resource", "Worksheet", "--file", str(original))
        work_id = self.command("add", "PHYS 101", "assignment", "Lab", "--due", "2027-01-22T23:59-08:00")
        self.command("link", "Lab", "Worksheet", "--at", "Question 3")
        source = json.loads(self.command("show", source_id, "--json"))
        self.assertEqual(source["referenced_by"][0]["item"]["id"], work_id)
        template = self.root / source["item"]["path"]
        self.command("attach", work_id, str(template))
        work = json.loads(self.command("show", work_id, "--json"))
        self.assertEqual(work["references"], [{"item": source["item"], "locator": "Question 3"}])
        self.assertIn("Question 3", self.command("show", "Lab"))
        draft = self.root / work["item"]["path"]
        draft.write_text("My work")
        self.assertEqual(template.read_text(), original.read_text())
        self.command("due", "Lab", "2027-01-25T12:00-08:00")
        self.assertEqual(json.loads(self.command("agenda", "--json"))[0]["due"], "2027-01-25T12:00-08:00")
        self.assertIn("Lab", json.loads(self.command("waybar"))["text"])
        self.command("status", "Lab", "done")
        self.assertEqual(json.loads(self.command("waybar"))["class"], "empty")
        self.assertEqual(len(json.loads(self.command("graph"))["links"]), 1)
        self.command("unlink", "Lab", "Worksheet", "--at", "Question 3")
        self.assertEqual(json.loads(self.command("graph"))["links"], [])

    def test_week_can_still_be_filtered_to_upcoming_only(self):
        self.command("add", "PHYS 101", "assignment", "Past lab", "--due", "2020-10-20T10:00Z")
        self.assertEqual(json.loads(self.command("waybar", "--week"))["class"], "overdue")
        upcoming = json.loads(self.command("waybar", "--week", "--upcoming"))
        self.assertEqual(upcoming["class"], "empty")
        self.assertNotIn("Past lab", upcoming["tooltip"])

    def test_assignment_and_archive_desktop_actions(self):
        draft = self.parent / "Experiment #2.txt"
        draft.write_text("Draft")
        item = self.command("add", "PHYS 101", "assignment", "Experiment", "--file", str(draft))
        work = self.root / "Winter 2027" / "PHYS 101" / "Work"
        with patch("dogear.desktop.which", side_effect=lambda app: f"/bin/{app}"), \
                patch("dogear.desktop.subprocess.Popen") as launch:
            for folder, terminal_args, file_args in [
                (work, ["terminal", item], ["folder", item]),
                (self.root, ["terminal"], ["archive"]),
                (self.root / "Moodle", ["terminal"], ["archive"]),
            ]:
                folder.mkdir(exist_ok=True)
                self.command("open", *terminal_args)
                self.assertEqual(launch.call_args.args[0], ["/bin/kitty", "--directory", str(folder)])
                self.command("open", *file_args)
                self.assertEqual(launch.call_args.args[0], ["/bin/nautilus", folder.as_uri()])
            launch.reset_mock()
            self.command("open", "folder", expected=1)
            self.command("open", "archive", item, expected=1)
            self.command("open", "terminal", "../outside", expected=1)
            launch.assert_not_called()

    def test_missing_desktop_programs_and_archive_outside_workspace(self):
        with patch("dogear.desktop.which", return_value=None), patch("dogear.desktop.subprocess.Popen") as launch:
            self.command("open", "terminal", expected=1)
            launch.assert_not_called()
            self.command("open", "archive")
            self.assertEqual(launch.call_args.args[0], ["xdg-open", self.root.as_uri()])
            launch.reset_mock()
            (self.root / "Moodle").symlink_to(self.parent, target_is_directory=True)
            self.command("open", "archive", expected=1)
            self.command("open", "terminal", expected=1)
            launch.assert_not_called()

    def test_failed_import_save_keeps_files_and_catalog_consistent(self):
        file = self.parent / "lecture.md"
        file.write_text("Notes")
        destination = self.root / "Winter 2027/PHYS 101/Notes/lecture.md"
        with patch("dogear.workspace.os.replace", side_effect=OSError("cannot replace catalog")):
            self.command("add", "PHYS 101", "note", "Lecture", "--file", str(file), expected=1)
        self.assertFalse(destination.exists())
        self.assertEqual(json.loads(self.command("graph"))["items"], [])

        root_stat = self.root.stat()
        flush = os.fsync

        def fail_after_catalog_replace(fd):
            if os.path.samestat(os.fstat(fd), root_stat):
                raise OSError("cannot flush directory")
            flush(fd)

        with patch("dogear.workspace.os.fsync", side_effect=fail_after_catalog_replace):
            self.command("add", "PHYS 101", "note", "Lecture", "--file", str(file), expected=1)
        self.assertTrue(destination.is_file())
        self.assertEqual(json.loads(self.command("show", "Lecture", "--json"))["item"]["path"],
                         destination.relative_to(self.root).as_posix())

    def test_waybar_distinguishes_unavailable_workspace_from_empty_agenda(self):
        self.root = self.parent / "missing"
        self.assertEqual(json.loads(self.command("waybar"))["class"], "error")
        self.assertFalse(self.root.exists())
