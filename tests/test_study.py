from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dogear import library, records, study
from dogear.moodle_merge import merge_snapshot
from dogear.workspace import edit_catalog, init_workspace


class StudyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "School"
        init_workspace(self.root)
        with edit_catalog(self.root) as (data, _):
            self.course = records.add_course(data, "Winter", "PHYS")
            records.add_course(data, "Fall", "CHEM")
        init_workspace(self.root)

    def note(self, name, text):
        return library.create(self.root, "Winter/PHYS/Notes", name, "note", text)

    def test_question_returns_actual_words_times_and_scope(self):
        lecture = self.note("Lecture.md", "[01:45] The gravitational acceleration is constant.")
        self.note("Reading.md", "Acceleration changes with altitude.")
        library.create(self.root, "Fall/CHEM/Notes", "Other.md", "note", "Gravitational acceleration")
        response = study.search(self.root, self.course["id"], "How can I calculate gravitational acceleration?")
        best = response["passages"][0]
        self.assertEqual(best["item"], lecture["item"])
        self.assertEqual(best["text"], "The gravitational acceleration is constant.")
        self.assertEqual(best["path"], lecture["path"])
        self.assertEqual(best["location"], "01:45")
        self.assertEqual(best["title"], "Lecture")
        self.assertEqual(best["course"], "Winter/PHYS")
        self.assertFalse(best["related"])
        self.assertEqual(response["coverage"]["items"], 2)

    def test_semantic_expansion_uses_cooccurrences_in_this_course(self):
        self.note("Lecture.md", "An oscillator is modelled by a swinging pendulum.")
        self.note("Tutorial.md", "The oscillator here is a pendulum with a small angle.")
        related = self.note("Book.md", "The pendulum period depends on its length.")
        self.note("Other.md", "Capacitors store electric charge.")
        plain = study.search(self.root, "PHYS", "Oscillators", semantic=False)["passages"]
        self.assertEqual(len(plain), 2)
        expanded = study.search(self.root, "PHYS", "Oscillators")["passages"]
        self.assertEqual(expanded[:2], plain)
        self.assertEqual(len(expanded), 3)
        self.assertTrue(expanded[-1]["related"])
        self.assertEqual(expanded[-1]["item"], related["item"])
        self.assertEqual(study.search(self.root, "PHYS", "Unmentioned")["passages"], [])

    def test_exclusion_limits_diversity_and_duplicate_quotes(self):
        self.note("Book.md", "Magnetic flux density.\nMagnetic flux density.\nMagnetic flux intensity.")
        self.note("Reading.md", "The magnetic field in the conducting coil is uniform.")
        draft = self.note("Draft.md", "My own magnetic flux.")
        for excluded in (draft["item"], draft["path"]):
            rows = study.search(self.root, "Winter/PHYS", "magnetic", exclude=excluded)["passages"]
            self.assertEqual(len(rows), 3)
            self.assertEqual(len({row["text"] for row in rows}), 3)
            self.assertNotEqual(rows[0]["item"], rows[1]["item"])
            self.assertNotIn(draft["item"], {row["item"] for row in rows})
            short = study.search(self.root, "PHYS", "magnetic", exclude=excluded, limit=2)
            self.assertEqual(rows[:2], short["passages"])

    def test_numbered_assignment_queries_can_find_instructions_by_title(self):
        library.create(self.root, "Winter/PHYS/Work", "Lab 10.md", "assignment", "Calculate capacitance.")
        library.create(self.root, "Winter/PHYS/Work", "Lab 1.md", "assignment", "Measure wire resistance.")
        for query in ("Lab 1", "What's required for lab one?"):
            passage, = study.search(self.root, "PHYS", query)["passages"]
            self.assertEqual(passage["title"], "Lab 1")
            self.assertEqual(passage["text"], "Measure wire resistance.")

    def test_one_generic_shared_word_is_not_a_topic(self):
        self.note("Circuit.md", "Capacitors are shown in the diagram.")
        self.note("Other.md", "A momentum diagram illustrates impact.")
        passage, = study.search(self.root, "PHYS", "capacitors")["passages"]
        self.assertEqual(passage["title"], "Circuit")

    def test_short_exam_exception_survives_common_word_filter(self):
        lecture = self.note("Thursday.md", "[01:12] Skip section six on the midterm.\n"
                                          "[03:10] You won't need the derivation for the final.\n"
                                          "[04:10] Final review session at noon.")
        self.note("Other.md", "The final value theorem applies to stable systems.")
        for query in ("What's not on the final?", "What won't be on the final?",
                      "What did the professor say we can skip for the final exam?"):
            results = study.search(self.root, "PHYS", query)["passages"]
            best = results[0]
            self.assertEqual(best["item"], lecture["item"])
            self.assertEqual(best["location"], "03:10")
            self.assertEqual(best["text"], "You won't need the derivation for the final.")
            self.assertEqual(best["signal"], "Lecture remark")
            self.assertNotIn("Other", [p["title"] for p in results])

    def test_complete_topic_outranks_partial_definition(self):
        self.note("Book.md", "Magnetic flux is measured in webers.")
        self.note("Index.md", "Flux is defined as flow through a surface.")
        result = study.search(self.root, "PHYS", "What is magnetic flux?")["passages"]
        self.assertEqual(result[0]["title"], "Book")

    def test_quiet_timed_aside_outranks_hundreds_of_textbook_mentions(self):
        self.note("Book.txt", "\n".join(f"Thermistor calibration curve {i}." for i in range(500)))
        self.note("Other.md", "[12:05] An aside on weaving.\n[13:45] Calibration.")
        lecture = self.note("Tuesday.vtt", "WEBVTT\n\n01:48:19.230 --> 01:48:23.600\n"
                                           "We used two points for thermistor calibration on this prototype.")
        for query in ("What did the professor say about thermistor calibration?",
                      "Which quick aside mentioned thermistor calibration?"):
            results = study.search(self.root, "PHYS", query)["passages"]
            self.assertEqual(results[0]["item"], lecture["item"])
            self.assertEqual(results[0]["location"], "01:48:19.230")
            self.assertNotIn("An aside on weaving.", [row["text"] for row in results])

    def test_exam_exclusion_in_ordinary_speech_outranks_review_dates(self):
        self.note("Thursday.md", "[10:23] Final exam review on Friday.\n"
                                 "[11:42] The proof will not be on the final.")
        for query in ("What's not on the final?", "What isn't on the final?",
                      "What will not be on the final?", "Did she mention anything we can skip for the final?",
                      "What exceptions did the instructor mention?"):
            result = study.search(self.root, "PHYS", query)["passages"]
            self.assertEqual(result[0]["location"], "11:42")

    def test_named_topic_does_not_make_a_midterm_exception_apply_to_the_final(self):
        self.note("Thursday.md", "[04:12] Skip thermistor calibration for the midterm exam.\n"
                                 "[04:20] Thermistor calibration is required on the final exam.")
        self.note("Reading.txt", "Thermistor calibration with a reference probe.")
        results = study.search(self.root, "PHYS", "Can I skip thermistor calibration for the final exam?")
        self.assertEqual([p["location"] for p in results["passages"]], ["04:20", "line 1"])

    def test_short_reply_stays_with_the_question_about_an_exception(self):
        self.note("Schedule.md", "Lab two overview.\nFinal exam review.")
        self.note("Lecture.srt", "1\n00:01:20,000 --> 00:01:25,000\nDo we need the drift plot in lab 2?\n\n"
                                 "2\n00:01:27,100 --> 00:01:29,000\nNo, that's for next week.\n\n"
                                 "3\n00:02:10,000 --> 00:02:12,000\nIs the derivation on the final?\n\n"
                                 "4\n00:02:13,000 --> 00:02:14,000\nNope.")
        best = study.search(self.root, "PHYS", "What can I skip for lab two?")["passages"][0]
        self.assertEqual(best["location"], "00:01:20,000–00:01:27,100")
        self.assertIn("No, that's for next week.", best["text"])
        exam = study.search(self.root, "PHYS", "What's not on the final?")["passages"][0]
        self.assertEqual(exam["location"], "00:02:10,000–00:02:13,000")

    def test_editor_citation_is_not_another_mention_of_the_cited_task(self):
        text = "Stored energy. [Lab 3 · 01:04](#dogear=talk&at=01%3A04&path=Lab_4.md)"
        self.note("Draft.md", text)
        self.note("Lecture.md", "[01:04] Lab three needs a plot of stored energy.")
        passage, = study.search(self.root, "PHYS", "Lab 3")["passages"]
        self.assertEqual(passage["location"], "01:04")
        self.assertEqual(study.search(self.root, "PHYS", "Lab 4")["passages"], [])
        result = study.search(self.root, "PHYS", "energy")["passages"]
        draft, = [row for row in result if row["title"] == "Draft"]
        self.assertEqual(draft["text"], text)
        self.assertIsNone(draft["signal"])

    def test_lecture_dates_alone_do_not_expand_into_unrelated_lectures(self):
        self.note("Calendar.md", "Tuesday January tutorial on inductance.\n"
                                 "Tuesday January tutorial on admittance.")
        result = study.search(self.root, "PHYS", "inductance")["passages"]
        self.assertEqual(len(result), 1)

    def test_assignment_exception_is_scoped_and_outranks_repeated_instructions(self):
        library.create(self.root, "Winter/PHYS/Work", "Lab 3.md", "assignment", "Perform all trials.")
        self.note("Monday.md", "[02:10] Lab three needs all trials.\n"
                              "[02:34] Correction for Lab 3, ignore the first trial.")
        self.note("Other.md", "[01:22] Skip the first three trials for Lab 4.")
        results = study.search(self.root, "PHYS", "What do I skip in lab three?")["passages"]
        self.assertEqual(results[0]["location"], "02:34")
        self.assertIn("02:10", [p["location"] for p in results])
        self.assertNotIn("Other", [p["title"] for p in results])

    def test_human_question_favors_definition_or_example_without_losing_evidence(self):
        self.note("Vocabulary.md", "Capacitance is defined as stored charge divided by potential difference.")
        self.note("Tutorial.md", "Worked example of capacitance for parallel plates.")
        self.note("Keywords.md", "Capacitance.")
        for query, title, signal in (("What does capacitance mean?", "Vocabulary", "Definition"),
                                     ("Show a worked example of capacitance", "Tutorial", "Example")):
            results = study.search(self.root, "PHYS", query)["passages"]
            self.assertEqual((results[0]["title"], results[0]["signal"]), (title, signal))
            self.assertEqual({p["title"] for p in results}, {"Vocabulary", "Tutorial", "Keywords"})
        self.assertFalse(study.search(self.root, "PHYS", "Show me an example of thermodynamics")["passages"])

    def test_publisher_and_moodle_noise_do_not_supply_answer_or_context(self):
        self.note("Activity.txt", "Graded by Capacitance on Tuesday, January 6, 2026\n"
                                  "Last modified: Tuesday, January 6, 2026")
        self.note("Credits.md", "Copyright 2022 Capacitance Press. All rights reserved.")
        self.note("Book.md", "Capacitance depends on plate area. © 2022 Physics Press. All rights reserved.")
        row, = study.search(self.root, "PHYS", "Capacitance")["passages"]
        self.assertEqual(row["title"], "Book")
        self.assertEqual(row["text"], "Capacitance depends on plate area. © 2022 Physics Press. All rights reserved.")

    def test_deadline_search_keeps_important_dates(self):
        self.note("Lecture.md", "[11:13] Assignment two is due on Friday instead of Thursday.")
        self.note("Schedule.md", "Assignment 2 has ten exercises.")
        self.note("Deadline.md", "Assignment three is due tomorrow.")
        result = study.search(self.root, "PHYS", "When is assignment two due?")["passages"]
        self.assertEqual(result[0]["location"], "11:13")
        self.assertNotIn("Deadline", [p["title"] for p in result])
        general = study.search(self.root, "PHYS", "What did the lecturer say about deadlines?")["passages"]
        self.assertTrue(any(p["location"] == "11:13" for p in general))

    def test_deadline_questions_do_not_pull_in_incidental_calendar_mentions(self):
        self.note("Meetings.md", "Friday tutorial.\nDue to rain the picnic moves to Friday.")
        self.note("Tasks.md", "Complete the logbook, due Friday.\nThe worksheet is due Tuesday.")
        row, = study.search(self.root, "PHYS", "What is due on Friday?")["passages"]
        self.assertEqual(row["text"], "Complete the logbook, due Friday.")
        self.assertFalse(study.search(self.root, "PHYS", "Is magnetism due on Friday?")["passages"])

    def test_moodle_visibility_and_numbered_references(self):
        course = {"id": 5, "name": "Physics", "shortname": "PHYS 2", "warnings": [], "reports": {},
                  "items": [{"key": f"cm:{n}", "kind": "assignment", "title": f"Task {n}",
                             "details": {"type": "assign", "visible": n != 2, "instructions": instruction}}
                            for n, instruction in enumerate(["For lab 10 only.", "For lab one.", "For lab 1."])]}
        with edit_catalog(self.root) as (data, _):
            merge_snapshot(data, {"site": "https://moodle.example.edu", "user_id": 7,
                                  "warnings": [], "courses": [course]})
        report = study.search(self.root, "PHYS 2", "lab 1", semantic=False)
        row, = report["passages"]
        self.assertEqual(row["text"], "For lab one.")
        self.assertEqual(row["location"], "Moodle instructions")
        self.assertIsNone(row["path"])
        self.assertEqual(report["coverage"]["items"], 2)

    def test_empty_scope_unreadable_files_and_validation(self):
        self.assertEqual(study.search(self.root, "PHYS", "mechanics")["passages"], [])
        self.note("recording.mp3", "Mock media")
        report = study.search(self.root, "PHYS", "recording")
        self.assertFalse(report["passages"])
        self.assertEqual(len(report["coverage"]["issues"]), 1)
        for query, limit in [("", 1), ("   ", 4), ("text", -1), ("test", None)]:
            with self.assertRaises(ValueError):
                study.search(self.root, "PHYS", query, limit=limit)
