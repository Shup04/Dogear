import os
import time
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dogear.brief import action_uri, panel_data, weekly_brief, weekly_waybar


class WeeklyBriefTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        timezone = patch.dict(os.environ, {"TZ": "PST8PDT,M3.2.0,M11.1.0"})
        timezone.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(timezone.stop)
        self.now = datetime.fromisoformat("2027-03-13T23:30:00-08:00")
        self.course = {"id": "a", "code": "R&D", "path": "Moodle/R&D",
                       "moodle": {"enrolled": True, "last_seen": "2027-03-13T12:00:00Z"}}
        (self.root / self.course["path"]).mkdir(parents=True)
        self.site = "https://moodle.example.edu/learn"
        self.data = {"courses": [self.course], "items": [],
                     "moodle": {"site": self.site, "last_sync": "2027-03-13T12:01:00Z"}}

    def add(self, title, due, *, moodle=None, course="a"):
        item = {"id": title, "title": title, "kind": "assignment", "course": course, "path": None,
                "status": "open", "due": due}
        if moodle is not None:
            item["moodle"] = {"key": "cm:7", "url": f"{self.site}/mod/assign/view.php?id=7",
                              "last_seen": self.course["moodle"]["last_seen"], "details": {}, **moodle}
        self.data["items"].append(item)
        return item

    def brief(self):
        return weekly_brief(self.data, self.root, self.now)

    def test_week_is_seven_local_dates_across_clock_change(self):
        self.add("Earlier today", "2027-03-13T23:29:00-08:00")
        self.add("Late today", "2027-03-14T07:45:00Z")
        self.add("After clock change", "2027-03-14T11:00:00Z")
        self.add("Last minute", "2027-03-20T06:59:00Z")
        self.add("Following week", "2027-03-20T07:00:00Z")

        brief = self.brief()
        self.assertEqual((brief["start"], brief["end"]), ("2027-03-13", "2027-03-19"))
        self.assertEqual([row["when"] for row in brief["items"]],
                         ["Today · 23:45", "Tomorrow · 04:00", "Fri, Mar 19 · 23:59"])
        self.assertEqual(brief["items"][1]["due"], "2027-03-14T04:00:00-07:00")
        self.assertEqual([r["title"] for r in brief["overdue"]], ["Earlier today"])
        self.assertEqual(brief["overdue"][0]["when"], "Today · 23:29")
        self.assertEqual(brief["next_due"]["title"], "Following week")
        self.assertEqual(weekly_waybar(brief)["class"], "overdue")

    def test_overdue_is_newest_first_and_keeps_upcoming_visible(self):
        self.add("Older", "2027-02-01T12:00:00Z", moodle={})
        self.add("Next <report>", "2027-03-13T23:29:59-08:00", moodle={})
        self.add("Due this instant", self.now.isoformat())
        brief = self.brief()
        panel = panel_data(brief)
        self.assertEqual([r["title"] for r in panel["overdue"]], ["Next <report>", "Older"])
        self.assertTrue(panel["overdue"][0]["has_folder"] and panel["overdue"][0]["has_url"])
        self.assertEqual([r["title"] for r in panel["items"]], ["Due this instant"])
        bar = weekly_waybar(brief)
        self.assertEqual(bar["text"], "2 overdue · Next &lt;report&gt;")
        self.assertIn("Due this instant", bar["tooltip"])
        self.assertIn("Next <report>", weekly_waybar(brief, markup=False)["tooltip"])
        login = weekly_waybar({**brief, "needs_login": True})
        self.assertEqual(login["class"], "login")
        self.assertIn("2 overdue", login["tooltip"])

    def test_overdue_uses_current_courses_and_outstanding_activities(self):
        due = "2027-03-12T10:00:00-08:00"
        for course_id, enrollment in {
            "ended": {"end": "2027-03-12T23:00:00Z"},
            "complete": {"completed": True},
            "current": {"end": "2027-03-20T00:00:00Z"},
            "unknown": {"start": "2027-01-01T00:00:00Z", "end": "1970-01-01T00:00:00Z"},
            "unset": {"end": "1970-01-01T00:00:00Z"},
        }.items():
            self.data["courses"].append({**self.course, "id": course_id,
                                         "moodle": {**self.course["moodle"], "reports": {"enrollment": enrollment}}})
            self.add(course_id, due, course=course_id, moodle={})
        self.data["courses"].append({**self.course, "id": "old", "moodle": {"enrolled": False}})
        self.add("Local work in old course", due, course="old")
        self.add("Manual", due)
        self.add("Done", due)["status"] = "done"
        self.add("Removed", due, moodle={"last_seen": "2027-01-01T00:00:00Z"})
        for title, details in {
            "Hidden": {"visible": False},
            "Submitted": {"submitted": True},
            "Completed": {"completed": True},
            "Finished quiz": {"attempts": [{"state": "finished"}]},
            "Unfinished quiz": {"attempts": [{"state": "inprogress"}]},
            "Open retake": {"attempts": [{"state": "finished"}, {"state": "overdue"}]},
            "Draft with partial credit": {"submitted": False, "grade": "2.00"},
        }.items():
            self.add(title, due, moodle={"details": details})

        self.add("Later", "2027-03-22T00:00:00Z")
        brief = self.brief()
        self.assertEqual({r["title"] for r in brief["overdue"]}, {"current", "unknown", "unset", "Manual",
                                                                 "Unfinished quiz", "Open retake", "Draft with partial credit"})
        self.assertEqual(brief["items"], [])
        self.assertEqual(panel_data(brief)["next_due"]["title"], "Later")
        bar = weekly_waybar(brief)
        self.assertIn("+4 more overdue", bar["tooltip"])
        self.assertIn("Nothing upcoming this week", bar["tooltip"])
        self.assertIn("Later", bar["tooltip"])

    def test_dropdown_rows_and_click_destinations(self):
        later = self.add("Report", "2027-03-23T14:00:00Z", moodle={})
        panel = panel_data(self.brief())
        self.assertEqual(panel["range"], "Mar 13 – 19")
        self.assertEqual(panel["last_sync"], "Mar 13, 04:01")
        self.assertEqual(panel["items"], [])
        next_row = panel["next_due"]
        self.assertEqual(next_row["id"], later["id"])
        self.assertTrue(next_row["has_url"] and next_row["has_folder"])
        self.assertNotIn("folder", next_row)
        self.assertNotIn("url", next_row)
        self.assertEqual(action_uri(self.data, self.root, "archive", None), (self.root / "Moodle").as_uri())
        self.assertEqual(action_uri(self.data, self.root, "folder", later["id"]),
                         (self.root / self.course["path"]).as_uri())
        self.assertEqual(action_uri(self.data, self.root, "moodle", later["id"]),
                         f"{self.site}/mod/assign/view.php?id=7")
        later["moodle"]["url"] = "https://example.org/mod/assign/view.php?id=7"
        with self.assertRaises(ValueError):
            action_uri(self.data, self.root, "moodle", later["id"])
        with self.assertRaises(ValueError):
            action_uri(self.data, self.root, "folder", "../outside")
        self.add("Lab", "2027-03-14T11:00:00Z")
        panel = panel_data(self.brief())
        self.assertEqual([r["title"] for r in panel["items"]], ["Lab"])
        self.assertIsNone(panel["next_due"])

    def test_submitted_hidden_or_removed_activities_and_unenrolled_courses(self):
        due = "2027-03-14T17:00:00Z"
        self.add("Submitted", due, moodle={"details": {"submitted": True}})
        self.add("Hidden", due, moodle={"details": {"visible": False}})
        self.add("No longer listed", due, moodle={"last_seen": "2026-10-01T12:00:00Z"})
        self.add("Personal work", due)["status"] = "done"
        self.data["courses"].append({**self.course, "id": "old", "moodle": {"enrolled": False}})
        self.add("Local draft in old course", due, course="old")
        self.add("Legitimate future work", "2027-03-23T14:00:00Z", moodle={})
        self.add("Later still", "2027-03-25T13:00:00Z")

        brief = self.brief()
        self.assertEqual(brief["items"], [])
        self.assertEqual(weekly_waybar(brief)["text"], "Nothing due this week")
        self.assertIn("Legitimate future work", weekly_waybar(brief)["tooltip"])
        self.assertEqual(brief["next_due"]["url"], f"{self.site}/mod/assign/view.php?id=7")
        self.assertEqual(brief["next_due"]["folder"], str(self.root / self.course["path"]))

    def test_buttons_use_existing_workspace_folder_and_canonical_activity(self):
        item = self.add("Study <5", "2027-03-14T17:00:00Z", moodle={})
        item["moodle"]["url"] += "&other=unused"
        activity_dir = Path(self.course["path"]) / "Resources" / "Moodle" / "Lab [7]"
        (self.root / activity_dir).mkdir(parents=True)
        with patch("dogear.brief.archive_item", return_value={"folder": "Lab [7]"}):
            row = self.brief()["items"][0]
        self.assertEqual(row["folder"], str(self.root / activity_dir))
        self.assertEqual(row["url"], f"{self.site}/mod/assign/view.php?id=7")

        item["moodle"]["url"] = "https://elsewhere.invalid/mod/assign/view.php?id=7"
        with patch("dogear.brief.archive_item", return_value={"folder": "../../elsewhere"}):
            row = self.brief()["items"][0]
        self.assertIsNone(row["url"])
        self.assertEqual(row["folder"], str(self.root / self.course["path"]))

        item["moodle"]["url"] = "https://student@moodle.example.edu/learn/mod/assign/view.php?id=7"
        for site in (self.site, "https://student@moodle.example.edu/learn"):
            with self.subTest(site=site):
                self.data["moodle"]["site"] = site
                self.assertIsNone(self.brief()["items"][0]["url"])

    def test_waybar_plain_and_markup_states_and_login_attention(self):
        self.add("Study <5", "2027-03-14T17:00:00Z")
        brief = self.brief()
        self.assertEqual(weekly_waybar(brief)["text"], "Tomorrow · 10:00 · Study &lt;5")
        self.assertIn("R&amp;D", weekly_waybar(brief)["tooltip"])
        self.assertIn("R&D · Study <5", weekly_waybar(brief, markup=False)["tooltip"])
        with patch("dogear.brief.needs_login", return_value=True):
            login = weekly_waybar(self.brief())
        self.assertEqual(login["class"], "login")
        self.assertIn("sign-in", login["text"])
        self.assertIn("Study &lt;5", login["tooltip"])
