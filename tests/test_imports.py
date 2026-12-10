from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest

from dogear.imports import import_file
from dogear.workspace import ensure_course_dirs, init_workspace


class ImportTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.root = self.base / "School"
        self.course = {"path": "Winter/Math"}
        init_workspace(self.root)
        ensure_course_dirs(self.root, self.course)
        self.source = self.base / "Worksheet.pdf"
        self.source.write_bytes(b"original")
        self.resources = self.root / self.course["path"] / "Resources"

    def test_resource_and_writable_assignment_copies(self):
        with import_file(self.root, self.course, "resource", self.source) as resource:
            self.assertEqual(resource, "Winter/Math/Resources/Worksheet.pdf")
        with import_file(self.root, self.course, "assignment", self.root / resource) as work:
            self.assertEqual(work, "Winter/Math/Work/Worksheet.pdf")
        self.assertEqual(stat.S_IMODE((self.root / resource).stat().st_mode), 0o400)
        self.assertEqual(stat.S_IMODE((self.root / work).stat().st_mode), 0o600)
        (self.root / work).write_bytes(b"draft")
        self.assertEqual((self.root / resource).read_bytes(), b"original")

    def test_rollback_and_exclusive_creation(self):
        destination = self.resources / self.source.name
        with self.assertRaises(ValueError):
            with import_file(self.root, self.course, "resource", self.source):
                raise ValueError("registration failed")
        self.assertFalse(destination.exists())
        destination.write_bytes(b"previous")
        with self.assertRaises(FileExistsError):
            with import_file(self.root, self.course, "resource", self.source):
                self.fail("would overwrite a file")
        self.assertEqual(destination.read_bytes(), b"previous")

    def test_failed_registration_preserves_existing_nested_file(self):
        folder = self.resources / "Week 1"
        folder.mkdir()
        original = folder / self.source.name
        original.write_bytes(b"user file")
        original.chmod(0o640)
        with self.assertRaises(ValueError):
            with import_file(self.root, self.course, "resource", original) as path:
                self.assertEqual(self.root / path, original)
                raise ValueError("registration failed")
        self.assertEqual(original.read_bytes(), b"user file")
        self.assertEqual(stat.S_IMODE(original.stat().st_mode), 0o640)

    def test_rollback_preserves_concurrent_replacement(self):
        with self.assertRaises(ValueError):
            with import_file(self.root, self.course, "resource", self.source) as path:
                destination = self.root / path
                destination.unlink()
                destination.write_bytes(b"replacement")
                raise ValueError("registration failed")
        self.assertEqual(destination.read_bytes(), b"replacement")

    def test_symbolic_links_cannot_redirect_the_import(self):
        outside = self.base / "outside"
        outside.mkdir()
        self.resources.rmdir()
        self.resources.symlink_to(outside)
        with self.assertRaises(OSError):
            with import_file(self.root, self.course, "resource", self.source):
                self.fail("import followed a symbolic link")
        self.assertEqual(list(outside.iterdir()), [])
