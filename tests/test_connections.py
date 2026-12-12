from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dogear import archive, records
from dogear.cli import main
from dogear.moodle_merge import merge_snapshot
from dogear.workspace import _walk, _workspace, edit_catalog, init_workspace, read_catalog


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name)
        self.root = self.parent / "School"
        init_workspace(self.root)
        self.command("course", "Winter", "PHYS")

    def command(self, *args, error=False):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = main(["--workspace", str(self.root), *args])
        self.assertEqual(status, 1 if error else 0, err.getvalue())
        return (err if error else out).getvalue().strip()

    def add(self, title, text, *, kind="note", course="PHYS", filename=None):
        path = self.parent / (filename or title + ".md")
        path.write_text(text)
        return self.command("add", course, kind, title, "--file", str(path))

    def scan(self, *args):
        return json.loads(self.command("connections", *args, "--json"))

    def test_short_lecture_turn_among_unrelated_passages_and_hidden_second_remark(self):
        self.add("Lab 3", "Propagate uncertainty in gravitational acceleration.", kind="assignment")
        talk = self.add("Monday", "Unrelated lecture material.\n" * 250 +
                        "[00:14](#audio-time=00:14) **Student** — For lab three, include all trials? · "
                        "[00:18](#audio-time=00:18) **Instructor** — No, omit the first one. ^seg3\n"
                        "[21:17](#audio-time=21:17) **Instructor** — Ignore gravitational acceleration on the final.")
        self.add("Grading", "Submit the lab assignment to Moodle. Grading status. Lecture material.")
        self.add("Other", "[02:12] Submit Lab 30 before Friday, please.")
        before = read_catalog(self.root)
        report = self.scan("Lab 3")
        self.assertEqual(len(report["connections"]), 1)
        best = report["connections"][0]
        self.assertEqual(best["target"]["item"], talk)
        self.assertEqual(best["target"]["location"], "00:14–00:18")
        self.assertIn("omit the first", best["target"]["text"])
        self.assertEqual(best["remarks"], 2)
        self.assertIn("2 possible remarks", self.command("connections", "Lab 3"))
        expanded = self.scan("Lab 3", "--all")["connections"]
        self.assertIn("21:17", {m["target"]["location"] for m in expanded})
        self.assertEqual(read_catalog(self.root), before)

    def test_review_is_reversible_and_checks_current_evidence(self):
        task = self.command("add", "PHYS", "assignment", "Lab 2")
        note = self.add("Tuesday", "[06:12] For lab 2 only, skip the calibration table.")
        code = self.scan(task)["connections"][0]["code"]
        self.scan(task, "--dismiss", code)
        self.assertEqual(self.scan(task)["connections"], [])
        self.assertEqual(self.scan(note)["connections"], [])
        self.assertTrue(self.scan(task, "--all")["connections"][0]["dismissed"])
        self.scan(task, "--restore", code)
        self.assertEqual(self.scan(task)["connections"][0]["code"], code)
        self.scan(task, "--dismiss", code)
        path = self.root / records.get_item(read_catalog(self.root), note)["path"]
        path.write_text("[06:12] For lab 2 only, include the calibration table.")
        self.assertIn("No current suggestion", self.command("connections", task, "--save", code, error=True))
        updated = self.scan(task)["connections"][0]
        self.assertNotEqual(updated["code"], code)
        self.scan(task, "--save", updated["code"])
        link, = read_catalog(self.root)["links"]
        self.assertEqual((link["source"], link["target"], link["locator"]), (task, note, "Tuesday.md · 06:12"))
        self.assertIn("include", link["evidence"]["target"]["text"])
        self.assertEqual(self.scan(note)["connections"], [])
        self.assertIn("Tuesday.md · 06:12", self.command("show", task))
        self.assertIn("include the calibration table", self.command("show", note))
        backlink, = json.loads(self.command("show", note, "--json"))["referenced_by"]
        self.assertEqual(backlink["evidence"], link["evidence"])
        self.command("unlink", task, note, "--at", link["locator"])
        self.assertEqual(self.scan(task)["connections"], [updated])

    def test_related_passages_across_documents_with_a_cap_and_explicit_course_boundary(self):
        anchor = self.add("Reading", "Determine the resonant frequency for a damped oscillator.")
        for i in range(4):
            self.add(f"Book {i}", "Some introduction\nResonant frequencies and phase angles", kind="resource")
        self.command("course", "Summer", "OTHER")
        outside = self.add("Elsewhere", "Resonant frequency for a damped oscillator", course="OTHER")
        short = self.scan(anchor, "--limit", "2")
        self.assertEqual(len(short["connections"]), 2)
        self.assertEqual(short["more"], 2)
        all_matches = self.scan(anchor, "--all")["connections"]
        self.assertEqual(len(all_matches), 4)
        self.assertTrue(all(m["target"]["location"] == "line 2" for m in all_matches))
        more = self.scan(anchor, "--include-course", "OTHER", "--all")["connections"]
        self.assertIn(outside, {m["target"]["item"] for m in more})
        course = self.scan("--course", "PHYS", "--all")["connections"]
        pairs = [frozenset((m["target"]["item"], m["source"]["item"])) for m in course]
        self.assertEqual(len(set(pairs)), len(pairs))
        self.assertTrue(all(len(pair) == 2 for pair in pairs))

    def test_unmatched_remarks_search_and_missing_coverage(self):
        self.add("Exercise", "Thermodynamics and enthalpy")
        self.add("Captions", "WEBVTT\n\n00:08:11.050 --> 00:08:14.500\nOnly capacitors on the final.\n",
                 filename="captions.vtt")
        self.add("Voice", "fake", filename="audio.mp3")
        self.add("Broken", "fake", filename="slides.pptx")
        self.assertEqual(self.scan("Exercise")["connections"], [])
        remarks = self.scan("--course", "PHYS", "--remarks")
        self.assertEqual(remarks["passages"][0]["location"], "00:08:11.050")
        self.assertEqual(remarks["coverage"]["with_text"], 2)
        self.assertEqual(len(remarks["coverage"]["issues"]), 2)
        result = self.scan("--course", "PHYS", "--search", "ONLY capacitors")
        self.assertEqual(result["passages"], remarks["passages"])
        self.assertIn("Recording needs a transcript", self.command("connections", "Voice"))

    def test_recurring_textbook_topic_keeps_the_short_exception(self):
        book = self.add("Electronics", "Thermistor calibration circuit for the probe.\n" * 200, kind="resource")
        self.add("Thursday", "[18:42] For the exam, ignore thermistor calibration.")
        match, = self.scan(book)["connections"]
        self.assertEqual(match["target"]["location"], "18:42")
        self.assertTrue(match["remark"])
        self.assertEqual(len(self.scan(book, "--all")["connections"]), 1)
        task = self.add("Worksheet", "Graph the thermistor calibration circuit.", kind="assignment")
        self.assertIn(book, {row["target"]["item"] for row in self.scan(task)["connections"]})

    def test_saving_one_moment_does_not_hide_another_in_the_same_lecture(self):
        self.command("add", "PHYS", "assignment", "Lab 1")
        talk = self.add("Lecture", "[01:04] Lab 1 is due Monday.\n[04:35] In Lab 1, skip part B.")
        first, second = self.scan(talk, "--all")["connections"]
        self.scan(talk, "--save", first["code"])
        remaining, = self.scan("Lab 1")["connections"]
        self.assertEqual(remaining["code"], second["code"])
        self.scan(talk, "--save", second["code"])
        self.assertEqual(len(read_catalog(self.root)["links"]), 2)

    def test_a_shared_word_stays_out_of_the_shortlist(self):
        task = self.add("Worksheet", "Compare thermistors to resistance detectors.", kind="assignment")
        self.add("Reading", "Configure thermistor voltage.")
        self.assertEqual(self.scan(task)["connections"], [])
        lead, = self.scan(task, "--all")["connections"]
        self.assertTrue(lead["possible"])

    def test_reused_numbers_do_not_create_cross_course_citations(self):
        task = self.command("add", "PHYS", "assignment", "Lab 1")
        self.command("course", "Spring", "CHEM")
        self.add("Second term", "Lab 1 is optional", course="CHEM")
        self.assertFalse(self.scan(task, "--include-course", "CHEM", "--all")["connections"])
        self.command("add", "CHEM", "assignment", "Lab 1")
        self.assertIn("Ambiguous", self.command("connections", "Lab 1", error=True))
        self.assertEqual(len(self.scan("Lab 1", "--course", "CHEM")["connections"]), 1)

    def test_cache_cannot_make_removed_or_unsafe_documents_appear_current(self):
        self.command("add", "PHYS", "assignment", "Quiz 2")
        note = self.add("Note", "Quiz 2 is optional.")
        result = self.scan("Quiz 2", "--no-cache")
        self.assertFalse((self.root / ".dogear-index").exists())
        self.assertEqual(result, self.scan("Quiz 2"))
        with patch("dogear.materials.extract", side_effect=AssertionError("expected a cache hit")):
            self.assertEqual(result, self.scan("Quiz 2"))
        path = self.root / records.get_item(read_catalog(self.root), note)["path"]
        path.unlink()
        path.symlink_to(self.parent / "Note.md")
        after = self.scan("Quiz 2")
        self.assertFalse(after["connections"])
        self.assertTrue(any(issue["item"] == note for issue in after["coverage"]["issues"]))

    def test_moodle_current_materials_only_and_no_cross_course_manifest_path(self):
        resource = {"key": "cm:1", "kind": "resource", "title": "Book", "details": {"type": "resource"}}
        task = {"key": "cm:2", "kind": "assignment", "title": "Experiment",
                "details": {"type": "assign", "instructions": "Calculate the magnetic flux density."}}
        hidden = {"key": "cm:3", "kind": "resource", "title": "Hidden",
                  "details": {"type": "page", "visible": False, "content": "Magnetic flux density."}}
        course = {"id": 5, "name": "Physics", "shortname": "PHYS 2", "items": [task, resource, hidden],
                  "reports": {}, "warnings": []}
        with edit_catalog(self.root) as (data, _):
            merge_snapshot(data, {"site": "https://moodle.example.edu", "user_id": 10, "warnings": [],
                                  "courses": [course]})
            book = data["items"][1]
        folder = Path("Moodle/PHYS 2/Resources/Moodle/Book [1]")
        (self.root / folder).mkdir(parents=True)
        (self.root / folder / "new.txt").write_text("Magnetic flux density in a solenoid.")
        (self.root / folder / "old.txt").write_text("Outdated")
        with _workspace(self.root) as fd, _walk(fd, (archive.STATE,), create=True) as cache:
            archive._write(cache, archive._manifest(book), {
                "status": "complete", "revisions": [str(folder / "old.txt")],
                "files": [{"role": "resource", "path": str(folder / "new.txt")},
                          {"role": "resource", "path": "Winter/PHYS/Notes/private.txt"},
                          {"role": "link", "path": str(folder / "link.txt")}],
            })
        result = self.scan("Experiment")
        self.assertEqual(result["coverage"]["items"], 2)
        self.assertEqual(result["coverage"]["files"], 1)
        self.assertEqual({issue["reason"] for issue in result["coverage"]["issues"]},
                         {"Skipped an invalid archive file path", "No Moodle archive for this activity"})
        match, = result["connections"]
        self.assertEqual(match["source"]["location"], "Moodle instructions")
        self.assertEqual(match["target"]["path"], str(folder / "new.txt"))
        self.assertEqual(self.scan("--course", "PHYS 2", "--search", "Outdated")["passages"], [])
