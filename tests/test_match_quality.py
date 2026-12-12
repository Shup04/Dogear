"""Small, source-level counterexamples for the graph and detailed matchers."""

from itertools import product
from string import ascii_lowercase
import unittest

from dogear import matching, topics
from dogear.materials import Passage


class MatchQualityTests(unittest.TestCase):
    def setUp(self):
        self.items = {"task": {"course": "physics", "kind": "assignment"},
                      "talk": {"course": "physics", "kind": "note"}}

    def rows(self, task, talk, title="Lab 2"):
        return [Passage("task", "title", title), Passage("task", "page 8", task),
                Passage("talk", "title", "Thursday"), Passage("talk", "02:44", talk)]

    def graph(self, rows):
        return topics.infer(self.items, topics.describe(self.items, rows))

    def both_empty(self, rows):
        self.assertEqual(self.graph(rows), [])
        self.assertEqual(list(matching.matches(rows, self.items, "physics")), [])

    def test_distinct_lab_numbers_do_not_merge(self):
        for lab in ("Lab 20", "Lab 2a", "Lab 2.5"):
            with self.subTest(lab=lab):
                self.both_empty(self.rows("Construct the apparatus.", f"Skip the second trial in {lab}."))

    def test_short_timed_deadline_correction_points_to_real_timestamp(self):
        rows = self.rows("Construct the apparatus.", "Due: Lab two moves to Friday.")
        match, = self.graph(rows)
        self.assertEqual(match.source, rows[0])
        self.assertEqual(match.target, rows[-1])
        self.assertTrue(match.cue)

    def test_reference_in_plain_instructions_matches_underscored_title(self):
        self.items["talk"]["kind"] = "resource"
        rows = self.rows("Build the apparatus.", "", "MECH_Lab_No_04_draft.pdf")
        rows[-1] = Passage("talk", "Moodle instructions", "See lab four.")
        for match, in (self.graph(rows), list(matching.matches(rows, self.items, "physics"))):
            self.assertEqual(match.reason, "Mentions lab 4")
            self.assertEqual(match.target, rows[-1])

    def test_repeating_title_in_lecture_body_keeps_named_reference(self):
        self.items["task"]["kind"] = "note"
        rows = self.rows("Lecture 4", "Skip lecture four.", "COMP_lecture_4")
        match, = self.graph(rows)
        self.assertEqual({match.source, match.target}, {rows[0], rows[-1]})

    def test_one_off_lecture_exception_retains_a_rare_textbook_page(self):
        # Many one-off vocabulary items otherwise displace the one term shared
        # with the lecture when the index trims its per-document feature list.
        self.items["task"]["kind"] = "resource"
        rows = self.rows("Zinc oxide conductivity changes with temperature.",
                         "Important! Ignore zinc oxide conductivity on the final.", "Chemistry")
        filler = ["alpha" + a + b for a, b in product(ascii_lowercase, repeat=2)]
        for i in range(0, len(filler), 40):
            rows.append(Passage("task", f"page {10 + i // 40}", " ".join(filler[i:i + 40])))
        match, = self.graph(rows)
        self.assertEqual({match.source.location, match.target.location}, {"02:44", "page 8"})
        self.assertTrue(match.cue)

    def test_common_textbook_topic_mentioned_in_a_short_remark(self):
        self.items["task"]["kind"] = "resource"
        rows = self.rows("Thermistor calibration circuit for the probe.",
                         "For the exam, ignore thermistor calibration.", "Electronics")
        rows.extend(Passage("task", f"page {i}", rows[1].text) for i in range(9, 209))
        match, = self.graph(rows)
        self.assertEqual(match.reason, "Shared topic · thermistor calibration")
        self.assertTrue(match.cue)

    def test_submission_format_does_not_join_unrelated_subjects(self):
        for boilerplate in ("Please submit your answers as a single Word document.",
                            "Please submit all documents in a single zip folder.",
                            "Grading status: Graded by the seminar coordinator."):
            with self.subTest(boilerplate=boilerplate):
                rows = self.rows("Calculate nodal voltages. " + boilerplate,
                                 "Translate into formal languages. " + boilerplate)
                self.assertEqual(self.graph(rows), [])

    def test_editor_destination_metadata_is_never_topic_evidence(self):
        self.items["talk"]["kind"] = "resource"
        rows = self.rows("[Diffusion](#dogear=2222&at=line+5&path=Winter%2FMechanics%2FDiffusion.md)",
                         "[Memory](#dogear=1234&at=line+5&path=Winter%2FMechanics%2FLab_2.md)")
        self.both_empty(rows)

    def test_lecture_template_wording_is_not_a_subject(self):
        for suffix in (" (Scope unspecified in the transcript)", " (Likely scope from context — Quiz)",
                       " (Stated scope — Quiz)"):
            self.both_empty(self.rows("Voltage." + suffix, "Punctuation." + suffix))

    def test_copyright_footer_keeps_other_slide_text(self):
        rows = self.rows("Calculate the magnetic flux density. © 2026. All rights reserved.",
                         "Check the magnetic flux density.")
        match, = self.graph(rows)
        self.assertEqual(match.source, rows[1])

    def test_cross_course_plural_does_not_add_another_shared_word(self):
        self.items["talk"]["course"] = "chemistry"
        for phrase in ("Magnetic field", "Magnetic fields"):
            with self.subTest(phrase=phrase):
                self.assertEqual(self.graph(self.rows(phrase, phrase)), [])

    def test_independent_sources_can_cross_courses(self):
        self.items["talk"]["course"] = "chemistry"
        rows = self.rows("Calculate the magnetic flux density.", "Check the magnetic flux density.")
        match, = self.graph(rows)
        self.assertEqual(match.source, rows[1])
        self.assertEqual(match.target, rows[-1])

    def test_linking_one_lecture_in_two_courses_does_not_link_it_to_itself(self):
        self.items = {key: {"course": key, "kind": "note", "asides": "one-lecture"}
                      for key in ("task", "talk")}
        text = "The magnetic flux density remains constant."
        self.both_empty([row for key in self.items for row in (
            Passage(key, "title", "Magnetism"), Passage(key, "Transcript · 02:44", text))])
