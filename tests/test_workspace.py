from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dogear.records import add_course
from dogear.workspace import (
    CATALOG, check_file, edit_catalog, ensure_course_dirs, init_workspace, read_catalog,
)


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.root = self.temp / "School"

    def test_init_is_private_and_can_be_repeated(self):
        with self.assertRaises(FileNotFoundError):
            read_catalog(self.root)
        self.assertFalse(self.root.exists())
        init_workspace(self.root)
        with edit_catalog(self.root) as (data, _):
            course = add_course(data, "Winter 2027", "PHYS 101")
        init_workspace(self.root)
        self.assertEqual(read_catalog(self.root)["courses"], [course])
        self.assertTrue((self.root / course["path"] / "Resources").is_dir())
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.root / CATALOG).stat().st_mode & 0o777, 0o600)

    def test_concurrent_and_aborted_edits(self):
        init_workspace(self.root)

        def add(index):
            with edit_catalog(self.root) as (data, _):
                add_course(data, "Winter 2027", f"C{index}")

        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(add, range(8)))
        before = (self.root / CATALOG).read_bytes()
        self.assertEqual(len(read_catalog(self.root)["courses"]), 8)
        with self.assertRaises(RuntimeError):
            with edit_catalog(self.root) as (data, _):
                data["courses"].clear()
                raise RuntimeError("cancel")
        with self.assertRaises(ValueError):
            with edit_catalog(self.root) as (data, _):
                data["version"] = 2
        self.assertEqual((self.root / CATALOG).read_bytes(), before)

    def test_invalid_catalog_is_preserved(self):
        init_workspace(self.root)
        catalog = self.root / CATALOG
        catalog.write_text("{")
        with self.assertRaises(ValueError):
            init_workspace(self.root)
        self.assertEqual(catalog.read_text(), "{")

    def test_rejects_sources_and_enclosing_git_repos(self):
        with self.assertRaises(ValueError):
            init_workspace(Path(__file__).resolve().parents[1] / "school")
        (self.temp / ".git").mkdir()
        (self.temp / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
        with self.assertRaises(ValueError):
            init_workspace(self.root)
        self.assertFalse(self.root.exists())
        init_workspace(self.temp)
        self.assertTrue((self.temp / CATALOG).exists())

    def test_separate_source_checkout_is_recognized(self):
        (self.temp / "dogear").mkdir()
        (self.temp / "dogear" / "workspace.py").touch()
        project = self.temp / "pyproject.toml"
        project.write_text('[project]\nname = "dogear-school"\n')
        with self.assertRaises(ValueError):
            init_workspace(self.temp)
        self.assertFalse((self.temp / CATALOG).exists())
        project.write_text('[project]\nname = "schoolwork"\n')
        init_workspace(self.temp)
        self.assertTrue((self.temp / CATALOG).exists())

    def test_symlinks_and_traversal_cannot_escape(self):
        init_workspace(self.root)
        outside = self.temp / "outside"
        outside.mkdir()
        (outside / "page").touch()
        (self.root / "fall").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError):
            ensure_course_dirs(self.root, {"path": "fall/CS"})
        self.assertFalse((outside / "CS").exists())
        with self.assertRaises(OSError):
            check_file(self.root, "fall/page")
        with self.assertRaises(ValueError):
            check_file(self.root, "../outside/page")
        (self.root / "page").symlink_to(outside / "page")
        with self.assertRaises(ValueError):
            check_file(self.root, "page")

    def test_course_dirs_can_be_recreated_and_file_registered(self):
        init_workspace(self.root)
        course = {"path": "Winter 2027/PHYS 101"}
        ensure_course_dirs(self.root, course)
        ensure_course_dirs(self.root, course)
        parent = self.root / course["path"]
        self.assertEqual({p.name for p in parent.iterdir()}, {"Resources", "Work", "Notes"})
        assignment = parent / "Work" / "lab.md"
        assignment.write_text("measurement")
        self.assertEqual(check_file(self.root, assignment.relative_to(self.root)), assignment)
