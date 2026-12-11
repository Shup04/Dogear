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
        self.assertEqual(brief["next_due"]["title"], "Following week")
        self.assertEqual(weekly_waybar(brief)["class"], "today")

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
