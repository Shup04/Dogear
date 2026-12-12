from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dogear import library, records, study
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

    def test_generic_prompts_sample_across_sources_and_within_a_long_file(self):
        lecture = library.create(self.root, "Winter/PHYS/Notes", "Lecture.md", "note",
                                 "\n".join(f"Observation {n} of the electric field." for n in range(20)))
        for prompt in ("Quiz me", "Quiz me one question at a time.", "Can you summarize this?",
                       "Summarize the key ideas.",
                       "Explain the main idea with an example."):
            with self.subTest(prompt=prompt):
                rows = study.chat_sources(self.root, self.course, prompt)
                self.assertEqual(len(rows), 6)
                self.assertEqual({row["item"] for row in rows}, {self.note["item"], lecture["item"]})
                rows = study.chat_sources(self.root, self.course, prompt, item=lecture["item"])
                self.assertEqual(len(rows), 6)
                self.assertTrue(all(row["item"] == lecture["item"] for row in rows))
                self.assertIn("line 20", [row["location"] for row in rows])
