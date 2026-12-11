from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from dogear import archive
from dogear.archive_web import ArchiveRetryLater
from dogear.moodle_merge import merge_snapshot
from dogear.workspace import edit_catalog, init_workspace, read_catalog


SITE = "https://moodle.example.edu"
ASSIGN = SITE + "/mod/assign/view.php?id=42"
RESOURCE = SITE + "/mod/resource/view.php?id=52"
SUBMISSION = SITE + "/pluginfile.php/123/assignsubmission_file/submission_files/421/report.pdf"


class Web:
    replies = {}
    visits = []

    def __init__(self, site, account, staging):
        self.staging = Path(staging)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def get(self, url, **conditions):
        self.visits.append((url, conditions))
        reply = self.replies[url]
        if isinstance(reply, Exception):
            raise reply
        result = dict(status=200, name=None, path=None, url=url, mime="text/html", etag=None, modified=None)
        result.update(reply)
        if "body" in result:
            result["path"] = self.staging / uuid4().hex
            result["path"].write_bytes(result.pop("body"))
        return result


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "School"
        init_workspace(self.root)
        assignment = {"key": "cm:42", "kind": "assignment", "title": "My report", "url": ASSIGN,
                      "details": {"type": "assign", "submitted": True}}
        resource = {"key": "cm:52", "kind": "resource", "title": "Slides", "url": RESOURCE,
                    "details": {"type": "resource"}}
        course = {"id": 10, "name": "Science", "shortname": "SCI 101", "warnings": [],
                  "reports": {}, "items": [resource, assignment]}
        snapshot = {"site": SITE, "user_id": 7, "warnings": [], "courses": [course]}
        with edit_catalog(self.root) as (data, _):
            merge_snapshot(data, snapshot, started_at="2026-12-10T15:00:00+00:00")
        submission_link = f'<a href="{SUBMISSION}">report</a>'
        Web.replies = {
            ASSIGN: {"body": f'<main>Instructions <div class="submissionstatustable">{submission_link}</div></main>'.encode()},
            SUBMISSION: {"body": b"first submission", "name": "report.pdf", "mime": "application/pdf", "etag": '"v1"'},
            RESOURCE: {"body": b"lecture", "name": "lecture.pdf", "mime": "application/pdf", "etag": '"v1"'},
        }
        Web.visits = []
        client = patch.object(archive, "ArchiveWeb", Web)
        client.start()
        self.addCleanup(client.stop)

    def run_sync(self, recheck=False, retry_incomplete=False):
        with redirect_stdout(io.StringIO()):
            return archive.archive_materials(self.root, SITE, 7, recheck=recheck, retry_incomplete=retry_incomplete)

    def item(self, title):
        return next(i for i in read_catalog(self.root)["items"] if i["title"] == title)

    def test_download_resume_and_revisions(self):
        self.assertEqual(archive.archive_status(self.root)["pending"], 2)
        counts = self.run_sync()
        self.assertEqual((counts["complete"], counts["files"], counts["submission_files"]), (2, 2, 1))
        self.assertEqual(Web.visits[0][0], ASSIGN)
        student = archive.archive_item(self.root, self.item("My report"))
        original = self.root / next(f["path"] for f in student["files"] if f["role"] == "submission")
        self.assertIn("/Work/Submitted/", original.as_posix())
        self.assertEqual(original.read_bytes(), b"first submission")
        Web.visits.clear()
        with patch.object(Web, "__enter__", side_effect=AssertionError("Unneeded login")):
            self.assertEqual(self.run_sync()["cached"], 2)
        self.assertEqual(Web.visits, [])
        Web.replies[RESOURCE] = {"status": 304}
        Web.replies[SUBMISSION]["body"] = b"revised"
        self.run_sync(recheck=True)
        self.assertIn((RESOURCE, {"etag": '"v1"', "modified": None}), Web.visits)
        updated = archive.archive_item(self.root, self.item("My report"))
        current = self.root / next(f["path"] for f in updated["files"] if f["role"] == "submission")
        self.assertNotEqual(current, original)
        self.assertEqual(original.read_bytes(), b"first submission")
        self.assertEqual(current.read_bytes(), b"revised")
        self.assertEqual(list((self.root / archive.STATE).glob("staging-*")), [])

    def test_unavailable_work_and_external_links(self):
        Web.replies[ASSIGN] = {"body": b"<main>Assignment instructions only</main>"}
        Web.replies[RESOURCE] = {"status": 302, "external_origin": "https://example.edu"}
        counts = self.run_sync()
        self.assertEqual((counts["linked"], counts["partial"], counts["files"], counts["submission_files"]), (1, 1, 0, 0))
        self.assertEqual(counts["moodle_only_links"], 1)
        self.assertIn("no downloadable submitted work", str(archive.archive_item(self.root, self.item("My report"))["issues"]))

    def test_throttle_persists_and_preserves_previous_success(self):
        Web.replies[RESOURCE] = ArchiveRetryLater(429, 600)
        with self.assertRaises(ArchiveRetryLater):
            self.run_sync()
        self.assertGreater(archive.archive_blocked_until(self.root), archive.time() + 500)
        counts = archive.archive_status(self.root)
        self.assertEqual((counts["complete"], counts["partial"], counts["submission_files"]), (1, 1, 1))
        Web.visits.clear()
        with self.assertRaisesRegex(ValueError, "Moodle asked"):
            self.run_sync()
        self.assertEqual(Web.visits, [])

    def test_retry_incomplete_and_retention(self):
        Web.replies[ASSIGN] = {"status": 403}
        self.assertEqual(self.run_sync()["unavailable"], 1)
        issues = archive.archive_status(self.root, include_issues=True)["issues"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["item_id"], self.item("My report")["id"])
        self.assertIn("HTTP 403", issues[0]["issues"][0])
        Web.replies[ASSIGN] = {
            "body": f'<main><div class="submissionstatustable"><a href="{SUBMISSION}">file</a></div></main>'.encode()
        }
        Web.visits.clear()
        result = self.run_sync(retry_incomplete=True)
        self.assertEqual((result["complete"], result["checked"], result["cached"]), (2, 1, 1))
        self.assertEqual([url for url, _ in Web.visits], [ASSIGN, SUBMISSION])
        with edit_catalog(self.root) as (data, _):
            data["courses"][0]["moodle"]["enrolled"] = False
        result = archive.archive_status(self.root, include_issues=True)
        self.assertEqual((result["eligible"], result["retained_activities"], result["issues"]), (0, 2, []))

    def test_authentication_throttle_is_persistent(self):
        with patch.object(Web, "__enter__", side_effect=ArchiveRetryLater(503, 7200)):
            with self.assertRaises(ArchiveRetryLater):
                self.run_sync()
        self.assertGreater(archive.archive_blocked_until(self.root), archive.time() + 7100)
        self.assertEqual(archive.archive_status(self.root)["pending"], 2)

    def test_error_page_is_not_an_archived_submission(self):
        Web.replies[SUBMISSION] = {"mime": "text/html", "body": b"<main>File has been removed.</main>"}
        counts = self.run_sync()
        self.assertEqual((counts["partial"], counts["files"], counts["submission_files"]), (1, 1, 0))

    def test_public_external_redirect_has_offline_bookmark(self):
        bookmark = "https://example.edu/course/lectures"
        Web.replies[RESOURCE] = {"status": 302, "external_origin": "https://example.edu", "external_url": bookmark}
        self.assertEqual(self.run_sync()["linked"], 1)
        state = archive.archive_item(self.root, self.item("Slides"))
        saved = (self.root / state["files"][0]["path"]).read_text()
        self.assertIn(RESOURCE, saved)
        self.assertIn(bookmark, saved)
        self.assertFalse(state["moodle_only_link"])

    def test_interrupted_transfer_cleanup_only_reclaims_known_staging_files(self):
        self.run_sync()
        abandoned = self.root / archive.STATE / "staging-1234abcd"
        abandoned.mkdir()
        (abandoned / ".gitignore").write_text("*\n")
        transfer = abandoned / ("read-" + str(uuid4()))
        transfer.write_bytes(b"incomplete")
        unrelated = abandoned / "keep.txt"
        unrelated.write_text("user file")
        self.run_sync()
        self.assertFalse(transfer.exists())
        self.assertEqual(unrelated.read_text(), "user file")

    def test_metadata_throttle_preserves_later_deadline(self):
        first = archive.defer_sync(self.root, 7200)
        self.assertEqual(archive.defer_sync(self.root, 3600), first)
        self.assertEqual(archive.archive_status(self.root)["blocked_until"], first)
        with self.assertRaisesRegex(ValueError, "Moodle asked"):
            self.run_sync(retry_incomplete=True)
        self.assertEqual(Web.visits, [])

    def test_url_title_alone_is_incomplete(self):
        with edit_catalog(self.root) as (data, _):
            source = next(i["moodle"] for i in data["items"] if i["title"] == "Slides")
            source["details"]["type"] = "url"
            source["url"] = SITE + "/mod/url/view.php?id=52"
        Web.replies[source["url"]] = {"body": b"<main>Engineering videos</main>"}
        result = self.run_sync()
        self.assertEqual((result["linked"], result["partial"]), (0, 1))

    def test_hidden_activities_skip_normal_sync_and_manual_retries(self):
        self.run_sync()
        with edit_catalog(self.root) as (data, _):
            next(i for i in data["items"] if i["title"] == "Slides")["moodle"]["details"]["visible"] = False
        Web.visits.clear()
        counts = self.run_sync(recheck=True, retry_incomplete=True)
        self.assertEqual((counts["eligible"], counts["hidden"], counts["retained_activities"]), (1, 1, 1))
        self.assertNotIn(RESOURCE, [url for url, _ in Web.visits])

    def test_inline_folder_only_saves_its_own_files(self):
        folder = SITE + "/mod/folder/view.php?id=52"
        section = SITE + "/course/view.php?id=10"
        wanted = SITE + "/pluginfile.php/888/mod_folder/content/0/slides.pdf"
        other = SITE + "/pluginfile.php/777/mod_folder/content/0/other.pdf"
        with edit_catalog(self.root) as (data, _):
            source = next(i["moodle"] for i in data["items"] if i["title"] == "Slides")
            source["details"]["type"] = "folder"
            source["url"] = folder
        contents = f"""
            <body id="page-course-view-topics" class="course-10"><main>
              <li id="module-67" class="activity folder modtype_folder"><div class="foldertree">
                <a href="{other}">other.pdf</a></div></li>
              <li id="module-52" class="activity folder modtype_folder"><div class="foldertree">
                <a href="{wanted}">slides.pdf</a></div></li>
            </main></body>
        """.encode()
        Web.replies[folder] = {"inline_folder": True, "url": section, "body": contents}
        Web.replies[wanted] = {"mime": "application/pdf", "body": b"lecture"}
        result = self.run_sync()
        self.assertEqual((result["complete"], result["files"]), (2, 2))
        self.assertIn((folder, {"course_id": 10}), Web.visits)
        self.assertNotIn(other, [url for url, _ in Web.visits])
        Web.visits.clear()
        self.assertEqual(self.run_sync(retry_incomplete=True)["cached"], 2)
        self.assertFalse(Web.visits)
        Web.replies[folder]["body"] = contents.replace(b'id="module-52"', b'id="module-82"')
        with edit_catalog(self.root) as (data, _):
            next(i for i in data["items"] if i["title"] == "Slides")["moodle"]["details"]["description"] = "Updated"
        counts = self.run_sync(retry_incomplete=True)
        self.assertEqual(counts["partial"], 1)
        self.assertNotIn(wanted, [url for url, _ in Web.visits])

    def test_url_redirect_uses_its_own_display_page_once(self):
        url = SITE + "/mod/url/view.php?id=52"
        display = url + "&forceview=1"
        with edit_catalog(self.root) as (data, _):
            source = next(i["moodle"] for i in data["items"] if i["title"] == "Slides")
            source["details"]["type"] = "url"
            source["url"] = url
        Web.replies[url] = {"status": 303}
        Web.replies[display] = {
            "body": b'<main><div class="urlworkaround"><a href="https://publisher.test/entry?token=private">Open</a></div></main>'
        }
        counts = self.run_sync()
        self.assertEqual((counts["linked"], counts["moodle_only_links"]), (1, 1))
        self.assertEqual([addr for addr, _ in Web.visits if addr.startswith(url)], [url, display])
        state = archive.archive_item(self.root, self.item("Slides"))
        saved = (self.root / next(f["path"] for f in state["files"] if f["role"] == "link")).read_text()
        self.assertIn(url, saved)
        self.assertIn("https://publisher.test", saved)
        self.assertNotIn("private", saved)
        self.assertNotIn("token", saved)
        Web.visits.clear()
        Web.replies[display] = {"status": 303}
        self.assertEqual(self.run_sync(recheck=True)["unavailable"], 1)
        self.assertEqual([addr for addr, _ in Web.visits if addr.startswith(url)], [url, display])

    def test_older_origin_only_bookmark_is_classified_locally(self):
        Web.replies[RESOURCE] = {"status": 302, "external_origin": "https://example.edu"}
        self.run_sync()
        item = self.item("Slides")
        path = self.root / archive.STATE / archive._manifest(item)
        state = archive.archive_item(self.root, item)
        del state["moodle_only_link"]
        path.write_text(json.dumps(state))
        Web.visits.clear()
        self.assertEqual(archive.archive_status(self.root)["moodle_only_links"], 1)
        self.assertEqual(self.run_sync(retry_incomplete=True)["cached"], 2)
        self.assertTrue(archive.archive_item(self.root, item)["moodle_only_link"])
        self.assertFalse(Web.visits)
