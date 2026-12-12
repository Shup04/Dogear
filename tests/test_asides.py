"""Synthetic Lecture Asides vaults only. Never invoke the recorder or edit a real vault."""

import json
import os
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dogear import asides, asides_control, library, records, study, webapp
from dogear.moodle_merge import merge_snapshot
from dogear.workspace import edit_catalog, init_workspace, read_catalog


class AsidesTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        parent = Path(tmp.name)
        self.root = parent / "Dogear"
        self.vault = parent / "Lecture Asides"
        self.enterContext(patch.dict(os.environ, LECTURE_ASIDES_VAULT=str(self.vault)))
        init_workspace(self.root)
        with edit_catalog(self.root) as (data, _):
            self.course = records.add_course(data, "Winter", "PHYS")["id"]
            self.other = records.add_course(data, "Winter", "CHEM")["id"]
        init_workspace(self.root)
        self.key = "2027-01-14-orbits-0023abcd"
        for directory in (".lecture-asides", "Recordings"):
            (self.vault / directory / self.key).mkdir(parents=True)
        self.metadata = self.vault / ".lecture-asides" / self.key / "lecture.json"
        self.metadata.write_text(json.dumps({"title": "Orbits", "created": "2027-01-14T12:00:00-08:00",
                                             "course": "", "private": "not exported"}))
        self.sound = self.vault / "Recordings" / self.key / "audio.mp3"
        self.sound.write_bytes(b"synthetic recording")
        self.transcript = self.page("Transcripts",
            f"![[Recordings/{self.key}/audio.mp3]]\n\n## Transcript\n\n"
            "[00:14](#audio-time=00:14) **Student** — Should we show all trials for lab three? · "
            "[00:19](#audio-time=00:19) **Instructor** — No, omit the first trial. ^s01\n"
            "[01:11:23](#audio-time=01:11:23) **Instructor** — Elliptical orbits &amp; Kepler. ^s02\n")
        self.remarks = self.page("Remarks",
            f"[[Notes/{self.key}|Full notes]] · [[Transcripts/{self.key}|Full transcript]]\n\n"
            f"- **grading** — Keep trials two and three. [[Transcripts/{self.key}#^s01|00:14]]\n"
            "  > No, omit the first trial. — Instructor, 00:19\n"
            "  Replay [00:14](#audio-time=00:14)\n"
            "  **Study implication** — Recalculate the mean.\n")
        self.notes = self.page("Notes", f"## Gravity\n- Inverse square law. [[Transcripts/{self.key}#^s02|01:11:23]]\n")

    def page(self, name, content, key=None):
        path = self.vault / name / f"{key or self.key}.md"
        path.parent.mkdir(exist_ok=True)
        label = "Transcript" if name == "Transcripts" else name
        path.write_text(f"# Orbits — {label}\n\n2027-01-14 · Physics\n\n{content}")
        return path

    def link(self, key=None, course=None):
        return asides.action(self.root, {"op": "link", "course": course or self.course,
                                        "lecture": self.key if key is None else key})["item"]

    def test_listing_only_returns_metadata_link_never_copies_media_or_text(self):
        old = {f: f.read_bytes() for f in self.vault.rglob("*") if f.is_file()}
        result = asides.action(self.root, {})
        row, = result["lectures"]
        self.assertEqual(row["title"], "Orbits")
        self.assertEqual(row["course"], "")
        self.assertEqual(row["pages"], ["Remarks", "Notes", "Transcript"])
        self.assertTrue(row["audio"])
        self.assertNotIn("private", json.dumps(row))
        self.assertNotIn("Kepler", json.dumps(row))
        self.assertEqual(read_catalog(self.root)["items"], [])
        item = self.link()
        self.assertEqual(self.link(), item)
        reference, = read_catalog(self.root)["items"]
        self.assertIsNone(reference["path"])
        self.assertEqual(reference["asides"], self.key)
        self.assertTrue(asides.has_audio(reference))
        self.assertFalse(library.index(self.root)["files"])
        self.assertEqual(library.index(self.root)["items"][0]["asides"], self.key)
        with asides.recording(self.root, item) as sound:
            self.assertEqual(sound.read(), b"synthetic recording")
        passage, = study.search(self.root, self.course, "Kepler")["passages"]
        self.assertEqual(passage["text"], "Elliptical orbits & Kepler.")
        self.assertEqual(passage["location"], "Transcript · 01:11:23")
        self.assertIsNone(passage["path"])
        self.assertFalse(study.search(self.root, self.other, "Kepler")["passages"])
        self.assertFalse(any(b"Kepler" in p.read_bytes() for p in self.root.rglob("*") if p.is_file()))
        self.assertEqual(old, {f: f.read_bytes() for f in self.vault.rglob("*") if f.is_file()})

    def test_optional_recorder_actions_use_only_the_chosen_course_and_lecture(self):
        self.enterContext(patch.object(asides_control, "find", return_value="/fake/lecture-asides-control"))
        run = self.enterContext(patch("dogear.asides_control.subprocess.run"))
        state = dict(recording=True, interrupted=False, id=self.key, title="Orbits", course="PHYS",
                     marks=0, elapsed=0, private="not shared")
        run.return_value = CompletedProcess([], 0, json.dumps(state))
        for args in ({"op": "start", "course": "missing"}, {"op": "start", "course": self.course, "title": []},
                     {"op": "mark", "id": "../bad"}, {"op": "stop"}, {"op": "other"}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                asides.action(self.root, args)
        run.assert_not_called()
        result = asides.action(self.root, {"op": "start", "course": self.course, "title": "  Orbits ",
                                           "vault": "/ignored", "args": "--ignored"})
        self.assertNotIn("private", result)
        self.assertEqual(run.call_args.args[0], ["/fake/lecture-asides-control", "control", "start"])
        self.assertEqual(json.loads(run.call_args.kwargs["input"]), {"course": "PHYS", "title": "Orbits"})
        self.assertEqual(run.call_args.kwargs["env"]["LECTURE_ASIDES_VAULT"], str(self.vault))
        self.assertEqual(result["item"], self.link())
        self.assertEqual(len(read_catalog(self.root)["items"]), 1)
        for op in ("mark", "stop"):
            with self.assertRaisesRegex(ValueError, "status"):
                asides.action(self.root, {"op": op, "id": "different"})
            self.assertEqual(json.loads(run.call_args.kwargs["input"]), {"id": "different"})
        state["id"] = "absent"
        run.return_value = CompletedProcess([], 0, json.dumps(state))
        result = asides.action(self.root, {"op": "start", "course": self.other})
        self.assertTrue(result["recording"])
        self.assertIn("could not link", result["warning"])
        self.assertEqual(len(read_catalog(self.root)["items"]), 1)

    def test_missing_or_failed_recorder_does_not_break_existing_lectures(self):
        find = self.enterContext(patch.object(asides_control, "find", return_value=None))
        run = self.enterContext(patch("dogear.asides_control.subprocess.run"))
        self.assertEqual(asides.action(self.root, {"op": "status"}), {"available": False})
        with self.assertRaisesRegex(ValueError, "Install"):
            asides.action(self.root, {"op": "start", "course": self.course})
        run.assert_not_called()
        find.return_value = "/fake/lecture-asides-control"
        for result in (CompletedProcess([], 1, "", "Microphone unavailable"), CompletedProcess([], 0, "{}")):
            run.return_value = result
            with self.assertRaisesRegex(ValueError, "Microphone|status"):
                asides.action(self.root, {"op": "start", "course": self.course})
        run.side_effect = TimeoutExpired("control", 20)
        with self.assertRaisesRegex(ValueError, "did not respond"):
            asides.action(self.root, {"op": "status"})
        self.assertFalse(read_catalog(self.root)["items"])
        self.assertTrue(self.link())

    def test_vault_edits_refresh_linked_reader_without_changing_catalog(self):
        key = self.link()
        initial = read_catalog(self.root)
        old, = library.index(self.root)["items"]
        version = old["lecture_version"]
        self.assertEqual(asides.action(self.root, {})["lectures"][0]["lecture_version"], version)
        self.assertEqual(asides.action(self.root, {"op": "read", "item": key})["lecture_version"], version)
        self.metadata.write_text(json.dumps({"title": "Renamed", "created": "2027-01-14", "course": ""}))
        current, = library.index(self.root)["items"]
        self.assertNotEqual(current["lecture_version"], version)
        self.assertEqual(current["title"], "Renamed")
        self.assertEqual(study.search(self.root, self.course, "Kepler")["passages"][0]["title"], "Renamed")
        self.assertEqual(next(asides.passages(current, self.fail, include_title=True)), ("title", "Renamed"))
        self.sound.unlink()
        latest, = library.index(self.root)["items"]
        self.assertNotEqual(latest["lecture_version"], current["lecture_version"])
        self.assertFalse(latest["audio"])
        self.assertEqual(read_catalog(self.root), initial)

    def test_export_scaffolding_is_not_lecture_content(self):
        self.page("Transcripts", "## Possible speaker roles\n- **Alice** may be the professor.\n"
                  "## Transcript\n[00:03](#audio-time=00:03) **Alice** — Hello. ^s01\n"
                  "This page includes reviewed name spellings. The original transcription is kept locally.\n")
        self.link()
        item, = read_catalog(self.root)["items"]
        turns = [text for at, text in asides.passages(item, self.fail) if at.startswith("Transcript")]
        self.assertEqual(turns, ["Hello."])

    def test_notes_remarks_and_conversation_keep_exact_times(self):
        item = self.link()
        result = asides.action(self.root, {"op": "read", "item": item})
        self.assertEqual(result["warnings"], [])
        remarks = result["pages"]["Remarks"]
        self.assertEqual([r["kind"] for r in remarks], ["text", "quote", "study"])
        self.assertEqual(remarks[0]["times"], ["00:14"])
        self.assertEqual(remarks[1]["times"], ["00:19"])
        turns = result["pages"]["Transcript"]
        self.assertEqual([r["speaker"] for r in turns], ["Student", "Instructor", "Instructor"])
        self.assertEqual(turns[1]["text"], "No, omit the first trial.")
        self.assertEqual(result["pages"]["Notes"][1]["times"], ["01:11:23"])
        report = webapp._report(self.root, {"item": item, "remarks": True, "all": True})
        self.assertTrue(any(p["location"].startswith("Remarks ·") for p in report["passages"]))
        rows = [p for p in report["passages"] if p["location"] == "Transcript · 00:14–00:19"]
        self.assertIn("omit the first trial", rows[0]["text"])
        lab = library.create(self.root, "Winter/PHYS/Work", "Lab 3.md", "assignment")
        match = webapp._report(self.root, {"item": lab["item"]})["connections"][0]
        self.assertEqual(match["target"]["item"], item)
        self.assertEqual(match["target"]["location"], "Transcript · 00:14–00:19")
        webapp._report(self.root, {"item": lab["item"], "code": match["code"], "action": "save"})
        link, = read_catalog(self.root)["links"]
        self.assertIn("omit the first trial", link["evidence"]["target"]["text"])
        with self.assertRaisesRegex(ValueError, "saved connections"):
            asides.action(self.root, {"op": "unlink", "item": item})

    def test_live_edits_removed_transcript_and_relink_restore_the_original_id(self):
        item = self.link()
        reference = records.get_item(read_catalog(self.root), item)
        before = asides.stamp(reference)
        self.transcript.write_text("[03:00](#audio-time=03:00) **Teacher** — Centripetal acceleration. ^s1\n")
        self.assertNotEqual(asides.stamp(reference), before)
        self.assertFalse(study.search(self.root, self.course, "Kepler")["passages"])
        self.assertTrue(study.search(self.root, self.course, "Centripetal")["passages"])
        self.transcript.rename(self.metadata.parent / "deleted-transcript.zip")
        self.assertFalse(study.search(self.root, self.course, "Centripetal")["passages"])
        output = asides.action(self.root, {"op": "read", "item": item})
        self.assertNotIn("Transcript", output["pages"])
        self.assertTrue(output["warnings"])
        asides.action(self.root, {"op": "unlink", "item": item})
        self.assertEqual(read_catalog(self.root)["items"], [])
        self.assertTrue(self.sound.exists())
        with self.assertRaises(ValueError), asides.recording(self.root, item):
            self.fail("Unlinked lecture returned audio")
        self.assertEqual(self.link(), item)

    def test_synced_exports_and_duplicate_titles_across_lectures_and_courses(self):
        self.page("Keynotes", "- Periodic motion.", key="second")
        self.page("Keynotes", "- More notes.", key="third")
        (self.vault / "Notes" / "unrelated.md").write_text("My unrelated page")
        found = asides.action(self.root, {})["lectures"]
        self.assertEqual(len(found), 3)
        self.assertFalse(next(r for r in found if r["lecture"] == "second")["audio"])
        items = [self.link("second"), self.link("third"), self.link(), self.link(course=self.other)]
        self.assertEqual(len(set(items)), 4)
        self.assertEqual(len(library.index(self.root)["items"]), 4)
        self.assertTrue(study.search(self.root, self.course, "Periodic")["passages"])
        with self.assertRaises(ValueError):
            self.link("unrelated")
        with self.assertRaises(ValueError):
            self.link(course="missing")

    def test_synced_properties_are_not_evidence_and_preserve_line_numbers(self):
        for key, close in (("synced", "---"), ("alternate", "...")):
            page = self.page("Notes", "Conservation of energy.", key=key)
            content = f"---\nprivate: noindex\n{close}\n\n" + page.read_text()
            page.write_bytes(content.replace("\n", "\r\n").encode("utf-8-sig"))
            lecture = next(row for row in asides.action(self.root, {})["lectures"] if row["lecture"] == key)
            self.assertEqual((lecture["title"], lecture["course"]), ("Orbits", "Physics"))
            item = self.link(key)
            row, = asides.action(self.root, {"op": "read", "item": item})["pages"]["Notes"]
            self.assertEqual((row["text"], row["location"]), ("Conservation of energy.", "Notes · line 9"))
        self.assertFalse(study.search(self.root, self.course, "noindex")["passages"])

    def test_hidden_moodle_link_blocks_unlink_and_gives_a_private_recovery_path(self):
        item = self.link()
        course = {"id": 1, "name": "Mechanics", "shortname": "MECH1", "warnings": [], "reports": {},
                  "items": [{"key": "cm:2", "kind": "assignment", "title": "Hidden title",
                             "details": {"type": "assign", "visible": False}}]}
        with edit_catalog(self.root) as (data, _):
            merge_snapshot(data, {"site": "https://moodle.example.edu", "user_id": 7, "warnings": [], "courses": [course]})
            other = next(i["id"] for i in data["items"] if i.get("moodle"))
            records.add_link(data, other, item, "Transcript · 00:14")
        before = read_catalog(self.root)
        self.assertFalse(library.index(self.root)["links"])
        with self.assertRaisesRegex(ValueError, f"hidden Moodle.*dogear show {item} --json.*dogear unlink") as result:
            asides.action(self.root, {"op": "unlink", "item": item})
        self.assertNotIn(other, str(result.exception))
        self.assertNotIn("Hidden title", str(result.exception))
        self.assertEqual(read_catalog(self.root), before)

    def test_only_linked_identifiers_read_audio_and_notes(self):
        other = library.create(self.root, "Winter/PHYS/Notes", "Normal.md", "note")
        for key in ("", None, "../outside", "foo/bar", "/etc/passwd", "UPPER"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                asides.action(self.root, {"op": "link", "course": self.course, "lecture": key})
        for item in (other["item"], self.key):
            with self.assertRaises(ValueError):
                asides.action(self.root, {"op": "read", "item": item})
            with self.assertRaises(ValueError), asides.recording(self.root, item):
                self.fail("Expected no audio")
        self.link()
        data = read_catalog(self.root)
        item = data["items"][-1]
        with self.assertRaises(ValueError):
            records.set_file(data, item["id"], "Winter/PHYS/Notes/Other.md")
        item["asides"] = "../bad"
        with self.assertRaises(ValueError):
            records.validate_catalog(data)

    def test_refuse_links_fifos_and_foreign_audio_references(self):
        item = self.link()
        outside = self.vault.parent / "Outside"
        outside.write_text("Not a lecture page")
        self.transcript.unlink()
        self.transcript.symlink_to(outside)
        self.remarks.unlink()
        os.link(outside, self.remarks)
        self.notes.write_text("- Review the example [[Transcripts/other#^s2|00:23]]\n")
        self.sound.unlink()
        os.mkfifo(self.sound)
        result = asides.action(self.root, {"op": "read", "item": item})
        self.assertEqual(list(result["pages"]), ["Notes"])
        self.assertFalse(result["audio"])
        self.assertFalse(result["pages"]["Notes"][0]["times"])
        self.assertNotIn("Not a lecture page", json.dumps(result))
        self.sound.unlink()
        self.sound.symlink_to(outside)
        with self.assertRaises((OSError, ValueError)), asides.recording(self.root, item):
            self.fail("Expected no audio")

    def test_preferences_and_missing_vault(self):
        config = self.vault.parent / "config"
        config.mkdir()
        pref = config / "lecture-asides" / "vault"
        pref.parent.mkdir()
        pref.write_text(str(self.vault))
        with patch.dict(os.environ, LECTURE_ASIDES_VAULT="", XDG_CONFIG_HOME=str(config)):
            self.assertTrue(asides.action(self.root, {})["lectures"])
            key = self.link()
            pref.write_text(str(self.vault.parent / "unmounted"))
            with self.assertRaisesRegex(ValueError, "check the vault"):
                asides.action(self.root, {})
            self.assertEqual(asides.stamp({"asides": self.key}), ())
            self.assertTrue(study.search(self.root, self.course, "Kepler")["coverage"]["issues"])
            asides.action(self.root, {"op": "unlink", "item": key})
            self.assertEqual(read_catalog(self.root)["items"], [])

    def test_switching_vault_never_opens_an_unrelated_file_with_the_same_name(self):
        item = self.link()
        other = self.vault.parent / "Other vault"
        (other / "Notes").mkdir(parents=True)
        (other / "Notes" / self.notes.name).write_text("Unrelated private material.")
        (other / "Recordings" / self.key).mkdir(parents=True)
        (other / "Recordings" / self.key / "audio.mp3").write_bytes(b"other")
        with patch.dict(os.environ, LECTURE_ASIDES_VAULT=str(other)):
            result = asides.action(self.root, {"op": "read", "item": item})
            self.assertEqual(result["pages"], {})
            self.assertFalse(result["audio"])
            self.assertFalse(asides.has_audio({"asides": self.key}))
            self.assertTrue(result["warnings"])
            self.assertFalse(study.search(self.root, self.course, "Unrelated")["passages"])
            with self.assertRaises(ValueError), asides.recording(self.root, item):
                self.fail("Expected no audio")
