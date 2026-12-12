from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dogear import archive, library, records
from dogear.moodle_merge import merge_snapshot
from dogear.workspace import edit_catalog, init_workspace, read_catalog


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "School"
        init_workspace(self.root)
        with edit_catalog(self.root) as (data, _):
            records.add_course(data, "Winter", "PHYS")
            records.add_course(data, "Spring", "LAB")
        init_workspace(self.root)
        self.notes = "Winter/PHYS/Notes"
        self.work = "Winter/PHYS/Work"
        self.resources = "Winter/PHYS/Resources"

    def test_index_includes_registered_and_loose_files(self):
        note = library.create(self.root, self.notes, "Lecture.md", "note", "# Notes")
        pdf = library.create(self.root, self.resources, "Slides.pdf", "resource", b"%PDF")
        image = library.create(self.root, self.notes, "Chart.png", "image", b"chart")
        loose = self.notes + "/My draft.txt"
        (self.root / loose).write_text("A draft")
        index = library.index(self.root)
        self.assertIn(self.notes, index["folders"])
        self.assertEqual(len(index["items"]), 2)
        files = {f["path"]: f for f in index["files"]}
        self.assertTrue(files[note["path"]]["writable"])
        self.assertTrue(files[loose]["writable"])
        self.assertNotIn("item", files[image["path"]])
        self.assertFalse(files[pdf["path"]]["writable"])
        self.assertEqual(files[note["path"]]["item"], note["item"])
        self.assertEqual(files[image["path"]]["size"], 5)
        with library.open_file(self.root, pdf["path"]) as stream:
            self.assertEqual(stream.read(), b"%PDF")
        with self.assertRaises(ValueError):
            library.save_text(self.root, pdf["path"], "changed", "")
        self.assertEqual((self.root / pdf["path"]).stat().st_mode & 0o777, 0o400)

    def test_include_external_file_without_copying_or_rewriting(self):
        name = self.notes + "/Review.md"
        path = self.root / name
        path.write_text("Existing material")
        before = path.stat()
        item = library.register(self.root, name)
        self.assertEqual(library.index(self.root)["files"][0]["item"], item["item"])
        self.assertEqual(path.stat(), before)
        with self.assertRaises(ValueError):
            library.register(self.root, name)
        with self.assertRaises(ValueError):
            library.register(self.root, self.resources + "/Moodle/Hidden/Copy.md")

    def test_draft_link_is_atomic_and_does_not_duplicate_the_deadline(self):
        due = "2027-01-22T23:59-08:00"
        source = library.create(self.root, self.work, "Question.pdf", "assignment", b"%PDF", due=due)
        result = library.create(self.root, self.work, "Solution.md", "assignment", draft_for=source["item"])
        data = read_catalog(self.root)
        self.assertEqual(data["links"], [{"source": result["item"], "target": source["item"], "locator": None}])
        self.assertEqual([i["due"] for i in data["items"]], [due, None])
        with self.assertRaises(ValueError):
            library.create(self.root, "Spring/LAB/Work", "Copy.md", "assignment", draft_for=source["item"])
        self.assertFalse((self.root / "Spring/LAB/Work/Copy.md").exists())
        self.assertEqual(read_catalog(self.root), data)

    def test_concurrent_saves_require_the_latest_version(self):
        path = library.create(self.root, self.work, "Lab.md", "assignment", "Step 1")["path"]
        initial = library.read_text(self.root, path)

        def update(value):
            try:
                return library.save_text(self.root, path, value, initial["version"])
            except library.Conflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(update, ["Step 2", "Step 3"]))
        self.assertEqual(results.count(None), 1)
        self.assertEqual(library.read_text(self.root, path)["version"], next(r for r in results if r)["version"])
        (self.root / path).write_text("External change")
        self.assertIsNone(update("Overwrite"))
        self.assertEqual((self.root / path).read_text(), "External change")

    def test_stale_document_handles_even_if_a_replacement_is_also_blank(self):
        path = library.create(self.root, self.notes, "Draft.MD", "note")["path"]
        old = library.read_text(self.root, path)
        replacement = self.root / self.notes / "replacement"
        replacement.write_text("")
        replacement.replace(self.root / path)
        with self.assertRaises(library.Conflict):
            library.save_text(self.root, path, "Overwritten", old["version"])
        current = library.read_text(self.root, path)
        for content in ("First", "Second", "Third"):
            current = library.save_text(self.root, path, content, current["version"])
            self.assertEqual(library.read_text(self.root, path)["version"], current["version"])
        (self.root / path).unlink()
        with self.assertRaises(library.Conflict):
            library.save_text(self.root, path, "Lost update", current["version"])
        self.assertFalse((self.root / path).exists())

    def test_change_during_save_retains_the_newer_file(self):
        path = library.create(self.root, self.notes, "Draft.md", "note", "First")["path"]
        old = library.read_text(self.root, path)
        write = library._write

        def external_editor(*args):
            write(*args)
            (self.root / path).write_text("Other editor")

        with patch("dogear.library._write", side_effect=external_editor), self.assertRaises(library.Conflict):
            library.save_text(self.root, path, "Second", old["version"])
        self.assertEqual((self.root / path).read_text(), "Other editor")
        self.assertEqual(os.listdir(self.root / self.notes), ["Draft.md"])

    def test_streaming_uploads_stop_at_length_and_publish_only_complete_files(self):
        content = b"data" * 100_000
        stream = BytesIO(content + b"next request")
        added = library.create(self.root, self.resources, "Large.pdf", "resource", stream, length=len(content))
        self.assertEqual(stream.read(), b"next request")
        self.assertEqual((self.root / added["path"]).read_bytes(), content)
        with self.assertRaisesRegex(ValueError, "Incomplete upload"):
            library.create(self.root, self.resources, "Short.pdf", "resource", BytesIO(b"Some"), length=10)
        self.assertEqual(os.listdir(self.root / self.resources), ["Large.pdf"])
        self.assertEqual(len(read_catalog(self.root)["items"]), 1)

    def test_move_keeps_shared_pastes_and_refuses_an_image_collision(self):
        filename = "image-b4f89cb5-4620-481a-9fe3-3ac21e37bdd3.png"
        image = library.create(self.root, self.notes, filename, "image", b"original")["path"]
        text = f"![diagram]({filename})"
        first = library.create(self.root, self.notes, "First.md", "note", text)["path"]
        second = library.create(self.root, self.notes, "Second.md", "note", text)["path"]
        dest = library.create(self.root, self.notes, "Study", "folder")["path"]
        copy = self.root / dest / filename
        with patch("dogear.workspace._save", side_effect=OSError("failure")), self.assertRaises(OSError):
            library.move(self.root, first, dest + "/First.md")
        self.assertFalse(copy.exists())
        library.move(self.root, first, dest + "/First.md")
        self.assertEqual(copy.read_bytes(), b"original")
        self.assertEqual((self.root / image).read_bytes(), b"original")
        copy.write_bytes(b"different")
        with self.assertRaises(FileExistsError):
            library.move(self.root, second, dest + "/Second.md")
        self.assertEqual(copy.read_bytes(), b"different")
        self.assertTrue((self.root / second).exists())
        copy.write_bytes(b"original")
        library.move(self.root, second, dest + "/Second.md")
        self.assertEqual(copy.read_bytes(), b"original")
        self.assertEqual((self.root / dest / "Second.md").read_text(), text)

    def test_subfolder_and_filename_changes_keep_links(self):
        directory = library.create(self.root, self.notes, "Class", "folder")["path"]
        note = library.create(self.root, directory, "Lecture.md", "note", "My text")
        lab = library.create(self.root, self.work, "Report.md", "assignment")
        with edit_catalog(self.root) as (data, _):
            records.add_link(data, lab["item"], note["item"], "line 2")
        library.move(self.root, directory, "Spring/LAB/Notes/Class")
        new = "Spring/LAB/Notes/Final.md"
        library.move(self.root, "Spring/LAB/Notes/Class/Lecture.md", new)
        index = library.index(self.root)
        self.assertEqual(index["links"][0]["target"], note["item"])
        moved = next(i for i in index["items"] if i["id"] == note["item"])
        self.assertEqual((moved["title"], moved["files"], moved["path"]), ("Final", [new], new))
        self.assertEqual(library.read_text(self.root, new)["text"], "My text")
        self.assertFalse((self.root / directory).exists())

    def test_no_clobber_and_rollback_on_catalog_failure(self):
        source = library.create(self.root, self.notes, "First.md", "note", "First")["path"]
        dest = library.create(self.root, self.notes, "Second.md", "note", "Second")["path"]
        before = read_catalog(self.root)
        with self.assertRaises(FileExistsError):
            library.move(self.root, source, dest)
        with self.assertRaises((FileExistsError, ValueError)):
            library.create(self.root, self.notes, "First.md", "note", "Unwanted")
        with patch("dogear.workspace._save", side_effect=OSError("failure")):
            with self.assertRaises(OSError):
                library.move(self.root, source, self.notes + "/New.md")
            with self.assertRaises(OSError):
                library.create(self.root, self.notes, "New.md", "note", "Draft")
        self.assertEqual((self.root / source).read_text(), "First")
        self.assertEqual((self.root / dest).read_text(), "Second")
        self.assertFalse((self.root / self.notes / "New.md").exists())
        self.assertEqual(read_catalog(self.root), before)

    def test_folder_moves_preserve_existing_directories_and_avoid_cycles(self):
        source = library.create(self.root, self.notes, "Class", "folder")["path"]
        dest = library.create(self.root, self.notes, "Other", "folder")["path"]
        before = (self.root / dest).stat()
        with self.assertRaises(FileExistsError):
            library.move(self.root, source, dest)
        self.assertTrue(os.path.samestat(before, (self.root / dest).stat()))
        with self.assertRaises(ValueError):
            library.move(self.root, source, source + "/Self")
        self.assertTrue((self.root / source).is_dir())

    def test_private_paths_and_links_are_never_served_or_written(self):
        outside = self.root.parent / "elsewhere"
        outside.mkdir()
        target = outside / "note.md"
        target.write_text("private")
        notes = self.root / self.notes
        (notes / "outside").symlink_to(outside, target_is_directory=True)
        (notes / "link.md").symlink_to(target)
        (notes / ".hidden").write_text("private")
        os.mkfifo(notes / "pipe")
        os.link(target, notes / "hard.md")
        self.assertEqual(library.index(self.root)["files"], [])
        for path in [".dogear.json", "/etc/hosts", self.notes + "/../.hidden", self.notes + "/outside/note.md",
                     self.notes + "/link.md", self.notes + "/hard.md", self.notes + "/.hidden", self.notes + "/pipe"]:
            with self.subTest(path=path), self.assertRaises((OSError, ValueError)):
                library.read_text(self.root, path)
        with self.assertRaises(OSError):
            library.create(self.root, self.notes + "/outside", "new.md", "note")
        with self.assertRaises(ValueError):
            library.create(self.root, self.notes, "../unsafe.md", "note")
        self.assertEqual(list(outside.iterdir()), [target])

    def test_moodle_allowlist_omits_hidden_activity_bookmarks_and_old_revisions(self):
        base = "https://moodle.example.edu/mod/assign/view.php?id="
        course = {"id": 1, "name": "Thermal physics", "shortname": "PHYS1", "warnings": [], "reports": {},
                  "items": [{"key": f"cm:{n}", "kind": "assignment", "title": f"Lab {n}", "url": base + str(n),
                             "details": {"type": "assign", "visible": n == 1, "instructions": "Read page 3."}}
                            for n in (1, 2)]}
        with edit_catalog(self.root) as (data, _):
            merge_snapshot(data, {"site": "https://moodle.example.edu", "user_id": 7, "warnings": [], "courses": [course]})
        (self.root / archive.STATE).mkdir()
        folder = "Moodle/PHYS1/Resources/Moodle"
        for n, item in enumerate(data["items"], 1):
            activity = f"{folder}/Lab {n}"
            (self.root / activity).mkdir(parents=True)
            entries = []
            for name in ["Sheet.pdf", "Details.txt", "Bookmark.txt", "Older.txt"]:
                path = f"{activity}/{name}"
                (self.root / path).write_text("Test")
                if name != "Older.txt":
                    entries.append({"path": path, "role": "link" if name == "Bookmark.txt" else "resource"})
            manifest = self.root / archive.STATE / archive._manifest(item)
            manifest.write_text(json.dumps({"files": entries}))
        index = library.index(self.root)
        item, = index["items"]
        self.assertEqual(item["title"], "Lab 1")
        self.assertEqual(item["url"], base + "1")
        self.assertEqual(item["details"], "Read page 3.")
        self.assertEqual(len(index["files"]), 2)
        self.assertEqual(len(item["files"]), 2)
        self.assertNotIn(folder + "/Lab 2", index["folders"])
        self.assertEqual(library.read_text(self.root, folder + "/Lab 1/Details.txt")["text"], "Test")
        for path in ["/Lab 2/Sheet.pdf", "/Lab 1/Bookmark.txt", "/Lab 1/Older.txt"]:
            with self.assertRaises(ValueError):
                library.read_text(self.root, folder + path)
        with self.assertRaises(ValueError):
            library.move(self.root, folder + "/Lab 1", folder + "/Other")
        with self.assertRaises(ValueError):
            library.create(self.root, folder, "Other", "folder")
        with self.assertRaises(ValueError):
            library.create(self.root, self.work, "Submitted", "folder")
