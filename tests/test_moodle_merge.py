from copy import deepcopy
import unittest

from dogear import records
from dogear.agenda import agenda, waybar
from dogear.moodle_merge import merge_snapshot
from dogear.views import describe, item_context


FIRST = "2026-12-10T15:00:00+00:00"
SECOND = "2026-12-10T16:00:00+00:00"
DUE = "2027-01-15T23:59:00-08:00"


class SyncMergeTests(unittest.TestCase):
    def setUp(self):
        self.data = {"version": 1, "courses": [], "items": [], "links": []}
        self.entry = {"key": "cm:52", "title": "Lab", "kind": "assignment", "due": DUE,
                      "url": "https://moodle.tru.ca/mod/assign/view.php?id=52",
                      "details": {"submitted": False, "submission_status": "Draft"}}
        self.course = {"id": 7, "name": "Calculus", "shortname": "MATH / 101",
                       "items": [self.entry], "reports": {"grades": [{"name": "Lab", "grade": "A"}]}, "warnings": []}
        self.snapshot = {"site": "https://moodle.tru.ca", "user_id": 100, "courses": [self.course], "warnings": []}

    def sync(self, instant=FIRST):
        result = merge_snapshot(self.data, self.snapshot, started_at=instant)
        records.validate_catalog(self.data)
        return result

    def test_repeat_sync_preserves_local_work_and_updates_published_fields(self):
        self.assertEqual(self.sync()["new_items"], 1)
        course, item = self.data["courses"][0], self.data["items"][0]
        course_path = course["path"]
        path = f"{course_path}/Work/my work.md"
        note = records.add_item(self.data, course["id"], "note", "Class notes")
        link = records.add_link(self.data, item["id"], note["id"], "3:17")
        records.set_file(self.data, item["id"], path)
        records.set_status(self.data, item["id"], "done")
        self.course["shortname"] = "New short name"
        self.entry.update(title="Lab revised", due=SECOND)
        self.assertEqual(self.sync(SECOND), {"courses": 1, "items": 1, "new_courses": 0, "new_items": 0})
        self.assertEqual((item["title"], item["due"], item["status"], item["path"]), ("Lab revised", SECOND, "done", path))
        self.assertEqual(item["id"], link["source"])
        self.assertEqual(course["path"], course_path)
        self.assertEqual(self.data["links"], [link])
        self.assertEqual(describe(item_context(self.data, item)).count("Moodle submission: Draft"), 1)

    def test_personal_due_override_and_moodle_submission_are_independent(self):
        self.sync()
        item = self.data["items"][0]
        records.set_due(self.data, item["id"], SECOND)
        self.entry["due"] = FIRST
        self.entry["details"] = {"submitted": True}
        self.sync(SECOND)
        self.assertEqual(item["due"], SECOND)
        self.assertEqual(item["moodle"]["due"], FIRST)
        self.assertEqual(item["status"], "open")
        self.assertEqual(agenda(self.data), [])
        self.entry["details"] = {"submitted": False}
        self.sync(SECOND)
        self.assertEqual(agenda(self.data)[0]["id"], item["id"])

    def test_partial_fields_keep_last_values_and_disappearing_items_keep_links(self):
        self.sync()
        del self.entry["due"]
        self.entry["details"] = {}
        self.course.update(reports={}, warnings=["Grades unavailable"])
        self.sync(SECOND)
        item = self.data["items"][0]
        self.assertEqual(item["due"], DUE)
        self.assertEqual(item["moodle"]["details"]["submission_status"], "Draft")
        course_info = self.data["courses"][0]["moodle"]
        self.assertEqual(course_info["reports_at"]["grades"], FIRST)
        self.course.update(items=[], reports={"grades": []})
        self.sync("2026-12-10T17:00:00+00:00")
        self.assertEqual(course_info["reports"]["grades"], [])
        self.assertEqual(agenda(self.data)[0]["last_seen"], SECOND)
        self.assertIn("last seen", waybar(self.data)["tooltip"])
        self.snapshot["courses"] = []
        self.sync("2026-12-10T18:00:00+00:00")
        self.assertEqual(agenda(self.data), [])
        self.assertEqual(item["id"], self.data["items"][0]["id"])

    def test_duplicate_titles_and_safe_course_folders(self):
        self.course["shortname"] = "../a\\b/" + "文" * 300
        duplicate = deepcopy(self.course)
        duplicate.update(id=8)
        self.snapshot["courses"].append(duplicate)
        self.course["items"].append(dict(self.entry, key="cm:53"))
        self.sync()
        self.assertEqual(len(self.data["items"]), 3)
        self.assertEqual(len({row["path"] for row in self.data["courses"]}), 2)
        for row in self.data["courses"]:
            self.assertEqual(row["path"].count("/"), 1)
            self.assertLessEqual(len(row["code"].encode()), 255)
        first = self.data["courses"][0]
        records.add_item(self.data, first["id"], "assignment", "Lab", due=DUE)
        records.validate_catalog(self.data)

    def test_mismatched_account_or_older_fetch_cannot_change_workspace(self):
        self.sync(SECOND)
        saved = deepcopy(self.data)
        with self.assertRaisesRegex(ValueError, "newer"):
            self.sync(FIRST)
        self.snapshot["user_id"] = 7
        with self.assertRaisesRegex(ValueError, "different Moodle account"):
            self.sync(SECOND)
        self.assertEqual(self.data, saved)
        self.snapshot.update(user_id=100, site="https://another.example")
        with self.assertRaisesRegex(ValueError, "different Moodle account"):
            self.sync(SECOND)
        self.assertEqual(self.data, saved)

    def test_mode_and_validation_of_persisted_metadata(self):
        self.sync()
        self.assertEqual(self.data["moodle"]["mode"], "unknown")
        self.snapshot["mode"] = "browser_session"
        self.sync(SECOND)
        self.assertEqual(self.data["moodle"]["mode"], "browser_session")
        for section, field, invalid in (("moodle", "last_sync", "not a date"),
                                        ("courses", "reports", {"grades": [12]}),
                                        ("items", "details", {"files": {"name": "x"}}),
                                        ("items", "url", ["invalid"])):
            broken = deepcopy(self.data)
            source = broken["moodle"] if section == "moodle" else broken[section][0]["moodle"]
            source[field] = invalid
            with self.subTest(field=field), self.assertRaises(ValueError):
                records.validate_catalog(broken)
