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
