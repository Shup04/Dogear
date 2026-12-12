from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dogear import library, records, study
from dogear.materials import Passage
from dogear.moodle_merge import merge_snapshot
from dogear.workspace import edit_catalog, init_workspace


class ChatSourceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "School"
        init_workspace(self.root)
        with edit_catalog(self.root) as (data, _):
            self.course = records.add_course(data, "Winter", "PHYS")["id"]
            records.add_course(data, "Fall", "CHEM")
        init_workspace(self.root)
        self.note = library.create(self.root, "Winter/PHYS/Notes", "Charge.md", "note",
                                   "Capacitors store electric charge.")
        self.other = library.create(self.root, "Fall/CHEM/Notes", "Other.md", "note", "Other charge")

    def test_only_exact_course_and_item_ids_can_scope_chat(self):
        for course, options in [
            ("PHYS", {}), ("", {}), (self.course, {"item": "Charge"}),
            (self.course, {"item": self.other["item"]}), (self.course, {"path": self.note["path"]}),
        ]:
            with self.subTest(course=course, options=options), self.assertRaises(ValueError):
                study.chat_sources(self.root, course, "charge", **options)

    def test_file_mismatch_never_falls_back_to_other_sources(self):
        library.create(self.root, "Winter/PHYS/Notes", "Circuit.md", "note", "Charge flows.")
        result = study.chat_sources(self.root, self.course, "charge", item=self.note["item"], path=self.note["path"])
        self.assertEqual([row["text"] for row in result], ["Capacitors store electric charge."])
        self.assertEqual(study.chat_sources(self.root, self.course, "Quiz me", item=self.note["item"],
                                           path=self.other["path"]), [])

    def test_hidden_moodle_item_is_never_an_excerpt(self):
        course = {"id": 5, "name": "Physics", "shortname": "PHYS 2", "warnings": [], "reports": {},
                  "items": [{"key": "cm:1", "kind": "assignment", "title": "Hidden",
                             "details": {"type": "assign", "visible": False, "instructions": "Private"}}]}
        with edit_catalog(self.root) as (data, _):
            merge_snapshot(data, {"site": "https://moodle.example.edu", "user_id": 7,
                                  "warnings": [], "courses": [course]})
            hidden = data["items"][-1]
        self.assertEqual(study.chat_sources(self.root, hidden["course"], "Quiz me"), [])
        with self.assertRaises(ValueError):
            study.chat_sources(self.root, hidden["course"], "Private", item=hidden["id"])

    def test_follow_up_reuses_the_subject_without_sending_unrelated_passages(self):
        query = "What are capacitors?"
        source = study.search(self.root, self.course, query)["passages"]
        self.assertEqual(study.chat_sources(self.root, self.course, "Can you give an example?", previous=[query, "Why?"]),
                         source)
        self.assertEqual(study.chat_sources(self.root, self.course, "Explain Hamlet.", previous=[query]), [])
        self.assertEqual(study.chat_sources(self.root, self.course, "Quiz me on Hamlet."), [])

    def test_short_quiz_responses_keep_the_topic_until_it_changes(self):
        quiz = "Quiz me one question at a time."
        expected = study.chat_sources(self.root, self.course, quiz)
        self.assertTrue(expected)
        for messages in ([quiz, "B"], [quiz, "B", "Next question", "True", "Why?"]):
            self.assertEqual(study.chat_sources(self.root, self.course, messages[-1], previous=messages[:-1]),
                             expected)
        self.assertFalse(study.chat_sources(self.root, self.course, "Why?", previous=[quiz, "Explain Hamlet."]))

    def test_topic_quiz_and_summary_span_the_subject_without_matching_the_prompt(self):
        text = "A quiz question at a time. Summarize the instructions.\n\n" + "\n\n".join(
            f"Inductance experiment {n}\nThe measurements were {n} henries." for n in range(20))
        lecture = library.create(self.root, "Winter/PHYS/Notes", "Coils.md", "note", text)
        for prompt in ("Quiz me one question at a time on inductance.", "Summarize inductance."):
            rows = study.chat_sources(self.root, self.course, prompt)
            self.assertEqual(len(rows), 6)
            self.assertTrue(all(p["item"] == lecture["item"] and p["text"].startswith("Inductance") for p in rows))
            self.assertIn("19 henries.", rows[-1]["text"])
            self.assertEqual(study.chat_sources(self.root, self.course, "Why is that?", previous=[prompt]), rows)
        self.assertEqual(study.chat_sources(self.root, self.course, "Quiz me one question at a time on Hamlet."), [])

    def test_page_ranges_and_slide_numbers_use_locations_including_speaker_notes(self):
        item = self.note["item"]
        rows = [Passage(item, "page 2", "This text mentions page 12.", "Book.pdf"),
                Passage(item, "page 11", "Transformers", "Book.pdf"),
                Passage(item, "page 12", "Inductance", "Book.pdf"),
                Passage(item, "slide 2", "Inductance", "Deck.pptx"),
                Passage(item, "slide 2 · speaker notes", "Try a coil.", "Deck.pptx"),
                Passage(item, "slide 20", "Other material.", "Deck.pptx")]
        with patch.object(study, "collect", return_value=(rows, {})):
            for query, expected in [
                ("Explain page 12", ["page 12"]),
                ("Summarize pp. 11–12", ["page 11", "page 12"]),
                ("Quiz me one question at a time on pages 11 to 12.", ["page 11", "page 12"]),
                ("What does slide 2 cover?", ["slide 2", "slide 2 · speaker notes"]),
                ("Explain inductance on page 20", []),
            ]:
                with self.subTest(query=query):
                    result = study.chat_sources(self.root, self.course, query, item=item)
                    self.assertEqual([p["location"] for p in result], expected)
            pdf, = study.chat_sources(self.root, self.course, "Explain slide 12", item=item, path="Book.pdf")
            self.assertEqual(pdf["location"], "page 12")
            quote = "Explain this passage in simpler terms.\n\n> This text mentions page 12."
            result = study.chat_sources(self.root, self.course, quote, item=item)
            self.assertEqual(result[0]["location"], "page 2")

    def test_adjacent_transcript_context_stops_at_a_gap_and_keeps_the_timestamp(self):
        note = library.create(self.root, "Winter/PHYS/Notes", "Session.md", "note",
                              "[11:20] The Doppler effect\n[11:22] is a shift in frequency.\n"
                              "[20:13] Discussion of another chapter.")
        for query in ("Explain Doppler", "What did she say at 11:21?"):
            row, = study.chat_sources(self.root, self.course, query, item=note["item"])
            self.assertEqual(row["location"], "11:20")
            self.assertIn("shift in frequency", row["text"])
            self.assertNotIn("chapter", row["text"])
        original, = study.search(self.root, self.course, "Doppler")["passages"]
        self.assertEqual(original["text"], "The Doppler effect")

    def test_reassembled_windows_do_not_duplicate_overlap_or_expose_internal_links(self):
        text = "Oscillation " + " ".join(f"part{i}" for i in range(96))
        note = library.create(self.root, "Winter/PHYS/Notes", "Oscillation.md", "note", text)
        row, = study.chat_sources(self.root, self.course, "Oscillation", item=note["item"])
        self.assertEqual(row["text"].split(), text.split())
        large = "Voltage [cite](#dogear=" + "x" * 1500 + ") " + "y" * 2000
        note = library.create(self.root, "Winter/PHYS/Notes", "Large.md", "note", large)
        row, = study.chat_sources(self.root, self.course, "Voltage", item=note["item"])
        self.assertEqual(len(row["text"]), 1200)
        self.assertTrue(row["text"].startswith("Voltage [cite] y"))

    def test_generic_prompts_sample_across_sources_and_within_a_long_file(self):
        lecture = library.create(self.root, "Winter/PHYS/Notes", "Lecture.md", "note",
                                 "\n".join(f"Observation {n} of the electric field." for n in range(20)))
        for prompt in ("Quiz me", "Quiz me one question at a time.", "Can you summarize this?",
                       "Summarize the key ideas.", "Summarize the whole lecture.", "What are the key points?",
                       "Explain the main idea with an example."):
            with self.subTest(prompt=prompt):
                rows = study.chat_sources(self.root, self.course, prompt)
                self.assertEqual(len(rows), 6)
                self.assertEqual({row["item"] for row in rows}, {self.note["item"], lecture["item"]})
                rows = study.chat_sources(self.root, self.course, prompt, item=lecture["item"])
                self.assertEqual(len(rows), 6)
                self.assertTrue(all(row["item"] == lecture["item"] for row in rows))
                self.assertIn("line 20", [row["location"] for row in rows])
