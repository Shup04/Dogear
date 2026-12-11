from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dogear.cli import main
from dogear.moodle import sync_lock
from dogear.moodle_client import MoodleLoginRequired, MoodleRateLimited
from dogear.moodle_setup import install_bundle


SITE = "https://moodle.tru.ca"


class MoodleCommandsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "school"

    def command(self, *args, code=0):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            status = main(["--workspace", str(self.root), *args])
        self.assertEqual(status, code, errors.getvalue())
        return output.getvalue() if code == 0 else errors.getvalue()

    def test_sync_read_and_update_existing_course_from_cli(self):
        item = {"key": "cm:14", "kind": "assignment", "title": "Journal",
                "due": "2099-01-31T12:00:00+00:00", "details": {"submission_status": "Draft"}}
        course = {"id": 2, "name": "History", "shortname": "HIST", "items": [item],
                  "reports": {"grades": [{"name": "Essay", "grade": "85"}]}, "warnings": []}
        result = {"site": SITE, "user_id": 1, "mode": "browser_session", "courses": [course], "warnings": []}
        with (patch("dogear.moodle.fetch", return_value=result),
              patch("dogear.moodle.moodle_setup.executable", return_value="unused"),
              patch("dogear.moodle.MoodleClient")):
            self.assertIn("1 new courses", self.command("moodle", "sync", "--files"))
            self.command("status", "Journal", "done")
            self.assertIn("0 new courses", self.command("moodle", "sync"))
        self.assertEqual(json.loads(self.command("moodle", "status", "--json"))["mode"], "browser_session")
        self.assertEqual(json.loads(self.command("moodle", "grades", "--json"))[0]["grades"][0]["grade"], "85")
        self.assertIn("grades", json.loads(self.command("moodle", "report", "HIST"))["reports"])
        self.assertEqual(json.loads(self.command("agenda", "--json")), [])
        self.command("status", "Journal", "open")
        self.command("add", "HIST", "assignment", "Last year", "--due", "2020-01-01T12:00Z")
        self.assertEqual([r["title"] for r in json.loads(self.command("agenda", "--upcoming", "--json"))], ["Journal"])
        self.assertIn("Journal", json.loads(self.command("waybar", "--upcoming"))["text"])

    def test_noninteractive_expired_session_leaves_catalog_intact(self):
        self.command("init")
        before = (self.root / ".dogear.json").read_bytes()
        with (patch("dogear.moodle.fetch", side_effect=MoodleLoginRequired()),
              patch("dogear.moodle.moodle_setup.executable", return_value="unused"),
              patch("dogear.moodle.MoodleClient"), patch("sys.stdin.isatty", return_value=False)):
            self.assertIn("moodle login", self.command("moodle", "sync", code=1))
        self.assertEqual((self.root / ".dogear.json").read_bytes(), before)
        self.assertEqual(json.loads(self.command("widget"))["class"], "login")
        self.assertEqual(json.loads(self.command("waybar", "--week"))["class"], "login")
        result = {"site": SITE, "user_id": 1, "mode": "browser_session", "courses": [], "warnings": []}
        with (patch("dogear.moodle.fetch", return_value=result),
              patch("dogear.moodle.moodle_setup.executable", return_value="unused"),
              patch("dogear.moodle.MoodleClient")):
            self.command("moodle", "sync")
        self.assertEqual(json.loads(self.command("widget"))["class"], "empty")

    def test_hourly_archive_and_show_paths(self):
        course = {"id": 2, "name": "History", "shortname": "HIST", "reports": {}, "warnings": [],
                  "items": [{"key": "cm:14", "kind": "assignment", "title": "Journal",
                             "details": {"type": "assign"}}]}
        result = {"site": SITE, "user_id": 1, "mode": "browser_session", "courses": [course], "warnings": []}
        with (patch("dogear.moodle.fetch", return_value=result) as fetch,
              patch("dogear.moodle.moodle_setup.executable", return_value="unused"),
              patch("dogear.moodle.MoodleClient"),
              patch("dogear.archive.archive_materials", return_value={"eligible": 1}) as archive):
            self.command("moodle", "sync", "--archive", "--incremental", "--retry-incomplete")
            self.assertEqual(fetch.call_args.kwargs["previous"]["courses"], [])
            archive.assert_called_once_with(self.root, SITE, 1, retry_incomplete=True)
            with sync_lock(self.root):
                self.assertIn("already running", self.command("moodle", "sync", code=1))
            self.assertEqual(fetch.call_count, 1)
        report = json.loads(self.command("moodle", "archive-status", "--issues", "--json"))
        self.assertEqual((report["eligible"], report["pending"], report["issues"]), (1, 1, []))
        file = {"role": "submission", "path": "Moodle/HIST/Work/Submitted/Journal/work.pdf", "source": "internal"}
        with patch("dogear.archive.archive_item", return_value={"status": "complete", "files": [file]}):
            archive = json.loads(self.command("show", "Journal", "--json"))["archive"]
            self.assertEqual(archive["files"], [{"role": "submission", "path": file["path"]}])
            self.assertIn(file["path"], self.command("show", "Journal"))

    def test_metadata_throttle_persists_until_a_later_run(self):
        with (patch("dogear.moodle.fetch", side_effect=MoodleRateLimited(3600)) as fetch,
              patch("dogear.moodle.moodle_setup.executable", return_value="unused"),
              patch("dogear.moodle.MoodleClient")):
            self.assertIn("paused", self.command("moodle", "sync", code=1))
            self.assertIn("paused until", self.command("moodle", "sync", code=1))
            self.assertEqual(fetch.call_count, 1)

    def test_tampered_connector_never_installs(self):
        with self.assertRaisesRegex(ValueError, "checksum"):
            install_bundle(b"changed download", self.root)
        self.assertFalse(self.root.exists())
