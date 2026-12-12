from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dogear import course_settings, records, views
from dogear.moodle_merge import merge_snapshot
from dogear.workspace import edit_catalog, init_workspace, read_catalog


NOW = datetime(2026, 9, 1, 12, tzinfo=timezone.utc)
START = "2026-09-01T05:00:00-07:00"
END = "2026-12-31T23:00:00-08:00"


class CourseSettingsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Library"
        init_workspace(self.root)
        self.remote = {"id": 15, "shortname": "PHYS_1010_L01_202630",
                       "name": "PHYS1010_L01 - Classical Mechanics (Fall 2026)",
                       "items": [], "reports": {"enrollment": {"start": START, "end": END}}, "warnings": []}
        self.snapshot = {"site": "https://moodle.example.edu", "user_id": 9,
                         "courses": [self.remote], "warnings": []}
        with edit_catalog(self.root) as (data, _):
            merge_snapshot(data, self.snapshot)
            self.course = data["courses"][0]
        init_workspace(self.root)

    def test_readable_title_preserves_codes_and_term(self):
        c = course_settings.describe(self.course, NOW)
        self.assertEqual(c["name"], self.remote["name"])
        self.assertEqual(c["code"], self.remote["shortname"])
        self.assertEqual((c["label"], c["semester"]), ("Classical Mechanics", "Fall 2026"))
        self.assertNotIn("moodle", c)
        self.course["moodle"]["name"] = "ABCD1234 - Materials (Field trip)"
        self.assertEqual(course_settings.describe(self.course)["label"], "ABCD1234 - Materials (Field trip)")
        self.course["moodle"].update(name="CHEM1520_EN1 - Thermodynamics (Fall 2026)", shortname="CHEM_1520_EN1_202630")
        self.assertEqual(course_settings.describe(self.course)["label"], "Thermodynamics")

    def test_alias_lookup_prefers_existing_codes_and_handles_ambiguity(self):
        data = read_catalog(self.root)
        course, = data["courses"]
        course["alias"] = "Mechanics"
        self.assertIs(views.select_course(data, "mechanics"), course)
        second = records.add_course(data, "Winter", "Other")
        second["alias"] = "MECHANICS"
        with self.assertRaisesRegex(ValueError, "Ambiguous course"):
            views.select_course(data, "Mechanics")
        second["alias"] = course["code"]
        self.assertIs(views.select_course(data, course["code"]), course)

    def test_invalid_stored_settings_are_reported(self):
        for key, value in [("alias", []), ("alias", "a" * 121), ("period_override", "currentt")]:
            data = read_catalog(self.root)
            data["courses"][0][key] = value
            with self.assertRaises(ValueError):
                records.validate_catalog(data)

    def test_period_boundaries_and_incomplete_records(self):
        enrollment = self.course["moodle"]["reports"]["enrollment"]
        self.assertEqual(course_settings.describe(self.course, NOW)["period"], "current")
        self.assertEqual(course_settings.describe(self.course, datetime.fromisoformat(END))["period"], "past")
        enrollment["start"] = "2026-09-01T05:00:01-07:00"
        self.assertEqual(course_settings.describe(self.course, NOW)["period"], "upcoming")
        enrollment["start"] = START
        for value in (None, "1970-01-01T00:00:00Z", "2023-09-01T00:00:00Z", "missing"):
            enrollment["end"] = value
            self.assertEqual(course_settings.describe(self.course, NOW)["period"], "unknown")
        enrollment["completed"] = True
        self.assertEqual(course_settings.describe(self.course, NOW)["period"], "past")
        enrollment.clear()
        self.course["moodle"]["enrolled"] = False
        self.assertEqual(course_settings.describe(self.course, NOW)["period"], "past")

    def test_local_project_can_be_named_scheduled_and_reset(self):
        with edit_catalog(self.root) as (data, _):
            original = records.add_course(data, "Independent study", "Project 2")
        self.assertEqual(course_settings.describe(original)["period"], "unknown")
        saved = course_settings.update(self.root, original["id"], "  Curves / splines  ", "current")
        self.assertEqual(saved["label"], "Curves / splines")
        self.assertEqual(saved["period"], "current")
        self.assertEqual(saved["path"], original["path"])
        course_settings.update(self.root, original["id"], "", "")
        self.assertEqual(read_catalog(self.root)["courses"][1], original)

    def test_alias_survives_sync_and_reset_uses_latest_moodle_fields(self):
        course_id = self.course["id"]
        directory = self.root / self.course["path"]
        evidence = directory / "Notes" / "Tuesday.md"
        evidence.write_text("A note.")
        course_settings.update(self.root, course_id, "Physics lab", "current")
        self.remote["name"] = "Updated Mechanics"
        self.remote["reports"]["enrollment"]["completed"] = True
        with edit_catalog(self.root) as (data, _):
            merge_snapshot(data, self.snapshot)
        course, = read_catalog(self.root)["courses"]
        view = course_settings.describe(course, NOW)
        self.assertEqual((view["label"], view["period"]), ("Physics lab", "current"))
        self.assertEqual((view["id"], view["path"]), (course_id, self.course["path"]))
        self.assertEqual((view["automatic_label"], view["automatic_period"]), ("Updated Mechanics", "past"))
        automatic = course_settings.update(self.root, course_id, "", "")
        self.assertEqual((automatic["label"], automatic["period"]), ("Updated Mechanics", "past"))
        self.assertEqual(evidence.read_text(), "A note.")

    def test_invalid_edits_leave_catalog_intact(self):
        original = read_catalog(self.root)
        for alias, period in [(123, ""), ("bad\nname", ""), ("x" * 121, "current"), ("Alias", "bad"), ("", [])]:
            with self.assertRaises(ValueError):
                course_settings.update(self.root, self.course["id"], alias, period)
        with self.assertRaises(ValueError):
            course_settings.update(self.root, "missing", "Alias", "past")
        self.assertEqual(read_catalog(self.root), original)
