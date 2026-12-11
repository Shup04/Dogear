import json
import unittest
from datetime import datetime, timedelta, timezone

from dogear.moodle_client import MoodleConnectionError, MoodleLoginRequired, MoodleToolError
from dogear.moodle_fetch import canonical_site, fetch
from dogear.moodle_merge import merge_snapshot


SITE = "https://moodle.tru.ca"
DATE = "2027-01-22T21:00:00Z"


class Connector:
    """Decoded tool responses in the shape returned by moodle-mcp v1.2.1."""

    def __init__(self, browser=True):
        self.calls = []
        self.data = {
            "whoami": {"userid": 17, **({"mode": "browser_session"} if browser else {})},
            "list_courses": [{"id": 3, "name": "Mechanics", "shortname": "PHYS/101"}],
        }

    def call(self, name, args):
        self.calls.append((name, args))
        assert args["site"] == SITE
        answer = self.data.get(name.removeprefix("moodle_"), [])
        if isinstance(answer, Exception):
            raise answer
        return answer(args) if callable(answer) else answer


class MoodleFetchTests(unittest.TestCase):
    def test_incremental_refresh_reuses_only_recent_complete_historical_courses(self):
        now = datetime.now(timezone.utc)
        first = (now - timedelta(days=1)).isoformat()
        old_end = (now - timedelta(days=35)).isoformat()
        recent_end = (now - timedelta(days=20)).isoformat()
        source = Connector()
        source.data["list_courses"] = [
            {"id": 1, "end": old_end}, {"id": 2, "completed": True}, {"id": 3, "end": recent_end},
            {"id": 4}, {"id": 5, "end": old_end}, {"id": 6, "end": old_end},
        ]
        source.data["course_contents"] = lambda args: [
            {"section": "Materials", "activities": [{"type": "resource", "cmid": args["courseid"], "name": "Slides"}]}]
        source.data["course_grades"] = [{"name": "Lab", "grade": "A"}]
        data = {"version": 1, "courses": [], "items": [], "links": []}
        merge_snapshot(data, fetch(source, SITE), started_at=first)
        known = {c["moodle"]["id"]: c["moodle"] for c in data["courses"]}
        known[5]["last_seen"] = (now - timedelta(days=7)).isoformat()
        known[6]["warnings"] = ["Incomplete course"]
        source.data["list_courses"][0]["name"] = "Revised title"
        source.data["list_courses"].append({"id": 7, "end": old_end})
        source.calls.clear()
        snapshot = fetch(source, SITE, previous=data)
        scoped = {args["courseid"] for _, args in source.calls if "courseid" in args}
        self.assertEqual(scoped, {3, 4, 5, 6, 7})
        self.assertEqual(sum(name == "moodle_list_courses" for name, _ in source.calls), 1)
        self.assertEqual(sum(name == "moodle_whoami" for name, _ in source.calls), 2)
        self.assertEqual(merge_snapshot(data, snapshot, started_at=now.isoformat())["cached_courses"], 2)
        self.assertEqual(known[1]["name"], "Revised title")
        self.assertEqual(known[1]["reports_at"]["grades"], first)
        self.assertEqual(known[1]["reports"]["grades"], [{"grade": "A", "name": "Lab"}])
        self.assertEqual(known[1]["reports_at"]["enrollment"], now.isoformat())
        self.assertEqual(known[1]["last_seen"], first)
        self.assertEqual(data["items"][0]["moodle"]["last_seen"], first)
        self.assertEqual(known[3]["last_seen"], now.isoformat())

    def test_incremental_rechecks_binding_and_enrollment_even_when_every_course_is_cached(self):
        source = Connector()
        source.data["list_courses"][0]["completed"] = True
        data = {"version": 1, "courses": [], "items": [], "links": []}
        merge_snapshot(data, fetch(source, SITE))
        source.calls.clear()
        cached = fetch(source, SITE, previous=data)
        self.assertEqual([n for n, _ in source.calls], ["moodle_whoami", "moodle_list_courses", "moodle_whoami"])
        source.data["whoami"]["userid"] = 42
        with self.assertRaisesRegex(ValueError, "different Moodle account"):
            fetch(source, SITE, previous=data)
        source.data["whoami"]["userid"] = 17
        del source.data["whoami"]["mode"]
        self.assertNotIn("cached_from", fetch(source, SITE, previous=data)["courses"][0])
        source.data["list_courses"] = []
        merge_snapshot(data, fetch(source, SITE, previous=data))
        with self.assertRaisesRegex(ValueError, "changed during sync"):
            merge_snapshot(data, cached)

    def test_incomplete_global_read_retried_on_next_incremental_sync(self):
        source = Connector()
        source.data["list_courses"][0]["completed"] = True
        source.data["deadlines"] = MoodleToolError("temporarily unavailable")
        data = {"version": 1, "courses": [], "items": [], "links": []}
        merge_snapshot(data, fetch(source, SITE))
        del source.data["deadlines"]
        recovered = fetch(source, SITE, previous=data)
        self.assertNotIn("cached_from", recovered["courses"][0])
        merge_snapshot(data, recovered)
        self.assertIn("cached_from", fetch(source, SITE, previous=data)["courses"][0])

    def test_browser_reports_join_on_module_id(self):
        source = Connector()
        source.data.update({
            "grades_overview": [{"courseid": 3, "grade": "A", "rank": None}],
            "course_contents": [{"section": "Week 2", "activities": [
                {"cmid": 21, "type": "assign", "name": "Lab", "url": SITE + "/mod/assign/view.php?id=21"},
                {"cmid": 22, "type": "resource", "name": "Slides"},
                {"cmid": 24, "type": "quiz", "name": "Quiz 1"},
            ]}],
            "assignments": [{"cmid": 21, "assignid": None, "name": "Lab", "due": DATE,
                             "submission_status": "Submitted for grading", "grade": "7.50"}],
            "quizzes": [{"cmid": 24, "quizid": None, "name": "Quiz 1", "closes_text": "Friday", "grade": None}],
            "course_grades": [{"cmid": 21, "name": "Lab", "grade": "75 %", "feedback": "Nice graph"}],
            "deadlines": [{"courseid": 3, "name": "Quiz 1 closes", "type": "quiz", "due": DATE,
                           "url": SITE + "/mod/quiz/view.php?id=24&sesskey=SECRET"},
                          {"courseid": 3, "name": "Quiz 2 opens", "type": "quiz", "due": DATE,
                           "url": SITE + "/mod/quiz/view.php?id=25"}],
        })
        snapshot = fetch(source, SITE + "/")
        self.assertEqual(snapshot["mode"], "browser_session")
        course, = snapshot["courses"]
        self.assertEqual(len(course["items"]), 3)
        items = {r["key"]: r for r in course["items"]}
        self.assertEqual(items["cm:21"]["due"], "2027-01-22T21:00:00+00:00")
        self.assertTrue(items["cm:21"]["details"]["submitted"])
        self.assertEqual(items["cm:21"]["details"]["grade_report"]["feedback"], "Nice graph")
        self.assertEqual(items["cm:24"]["details"]["closes_text"], "Friday")
        self.assertEqual(items["cm:24"]["due"], items["cm:21"]["due"])
        self.assertEqual(course["reports"]["grade_overview"]["grade"], "A")
        self.assertNotIn("SECRET", json.dumps(snapshot))
        self.assertFalse(any(n in ("moodle_course_pages", "moodle_forums", "moodle_assignment_status") for n, _ in source.calls))

    def test_partial_read_retains_only_observed_fields(self):
        source = Connector()
        def calendar(args):
            if args["past_days"]:
                raise MoodleToolError("private diagnostic")
            return []
        source.data.update({
            "assignments": [{"cmid": 11, "name": "Essay", "due": None, "due_text": "vendredi, 16 h"}],
            "deadlines": calendar,
            "course_grades": MoodleToolError("private diagnostic"),
        })
        snapshot = fetch(source, SITE)
        course, = snapshot["courses"]
        self.assertNotIn("grades", course["reports"])
        self.assertNotIn("calendar_past", course["reports"])
        self.assertEqual(course["reports"]["calendar_upcoming"], [])
        self.assertNotIn("due", course["items"][0])
        self.assertTrue(snapshot["warnings"] and course["warnings"])
        self.assertNotIn("private diagnostic", json.dumps(snapshot))

    def test_mobile_status_pages_attachments_and_news(self):
        source = Connector(browser=False)
        def discussions(args):
            count = 25 if args["page"] == 0 else 1
            return [{"discussionid": args["page"] * 25 + i, "subject": "Change of date", "message": "See Tuesday"}
                    for i in range(count)]
        source.data.update({
            "assignments": [{"cmid": 8, "assignid": 5, "name": "Essay", "due": None,
                             "files": [{"name": "Rubric.pdf", "url": SITE + "/webservice/pluginfile.php/42/mod_assign/a.pdf?token=SECRET"},
                                       {"name": "Remote", "url": "https://external.example/item/token/SECRET"}]}],
            "assignment_status": {"submitted": False, "submission_status": "draft", "online_text": "An outline",
                                  "feedback": '<a href="https://x/?token=SECRET">Instructor link</a>'},
            "course_pages": [{"cmid": 9, "name": "Week one", "content": "Read chapter 3"}],
            "forums": [{"cmid": 10, "forumid": 2, "name": "News", "type": "news"},
                       {"cmid": 11, "forumid": 3, "name": "Student questions", "type": "general"}],
            "forum_discussions": discussions,
            "quizzes": [{"cmid": 12, "name": "Quiz", "closes": DATE, "attempts": [], "opens": None}],
        })
        snapshot = fetch(source, SITE)
        course, = snapshot["courses"]
        items = {i["key"]: i for i in course["items"]}
        self.assertEqual(items["cm:9"]["details"]["content"], "Read chapter 3")
        self.assertIsNone(items["cm:8"]["due"])
        self.assertFalse(items["cm:8"]["details"]["submitted"])
        files = items["cm:8"]["details"]["files"]
        self.assertEqual(files[0]["url"], SITE + "/webservice/pluginfile.php/42/mod_assign/a.pdf")
        self.assertNotIn("url", files[1])
        self.assertNotIn("SECRET", json.dumps(course))
        self.assertEqual(len(course["reports"]["announcements"]), 26)
        self.assertEqual([a["forumid"] for n, a in source.calls if n == "moodle_forum_discussions"], [2, 2])
        self.assertEqual(items["cm:12"]["details"]["attempts"], [])

    def test_fatal_session_loss_and_identity_change(self):
        for error in (MoodleConnectionError("closed"), MoodleLoginRequired("expired")):
            source = Connector()
            source.data["quizzes"] = error
            with self.assertRaises(type(error)):
                fetch(source, SITE)
        source = Connector()
        users = iter([{"userid": 17}, {"userid": 18}])
        source.data["whoami"] = lambda _: next(users)
        with self.assertRaisesRegex(ValueError, "changed"):
            fetch(source, SITE)

    def test_empty_enrollment_and_invalid_id(self):
        source = Connector()
        source.data["list_courses"] = []
        self.assertEqual(fetch(source, SITE)["courses"], [])
        source.data["list_courses"] = [{"name": "Fake"}]
        with self.assertRaises(ValueError):
            fetch(source, SITE)

    def test_site_url_accepts_only_clean_https(self):
        self.assertEqual(canonical_site("https://MOODLE.TRU.CA:443/"), SITE)
        self.assertEqual(canonical_site("https://school.example/moodle/"), "https://school.example/moodle")
        for value in ("http://moodle.tru.ca", SITE + "/../private", SITE + "?token=SECRET", "https://u:p@moodle.tru.ca"):
            with self.assertRaises(ValueError):
                canonical_site(value)
