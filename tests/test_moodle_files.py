from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from dogear.moodle_client import MoodleLoginRequired
from dogear.moodle_files import download_files
from dogear.moodle_merge import merge_snapshot
from dogear.workspace import edit_catalog, ensure_course_dirs, init_workspace, read_catalog


SITE = "https://moodle.example.edu"
DECK = SITE + "/pluginfile.php/42/mod_resource/content/1/Lecture.pdf"


class Connector:
    def __init__(self, tmp):
        self.tmp = tmp
        self.urls = []
        self.userid = 31
        self.alternate = None
        self.switch_user = False
        self.bytes = b"abc"

    def call(self, name, args):
        if name == "moodle_whoami":
            return {"userid": self.userid}
        assert name == "moodle_download_file"
        self.urls.append(args["url"])
        if self.switch_user:
            self.userid = 32
        if self.alternate:
            return {"path": str(self.alternate), "bytes": self.alternate.stat().st_size}
        folder = self.tmp / "moodle-mcp" / f"file-{len(self.urls):06d}"
        folder.mkdir(parents=True, mode=0o700)
        dest = folder / "Lecture.pdf"
        dest.write_bytes(self.bytes)
        dest.chmod(0o600)
        return {"path": str(dest), "bytes": len(self.bytes), "content_type": "application/pdf"}


class FileDownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.root = self.tmp / "school"
        self.client = Connector(self.tmp)
        self.enterContext(patch("dogear.moodle_files.tempfile.gettempdir", return_value=str(self.tmp)))
        init_workspace(self.root)

    def catalog(self, urls):
        with edit_catalog(self.root) as (data, _):
            items = [{"key": f"cm:{index}", "title": f"Work {index}", "kind": "assignment",
                      "details": {"files": [{"name": "Lecture.pdf", "size": 3, "url": url}]}}
                     for index, url in enumerate(urls)]
            merge_snapshot(data, {"site": SITE, "user_id": 31, "warnings": [], "courses": [
                {"id": 14, "name": "Mechanics", "shortname": "PHYS", "items": items, "reports": {}, "warnings": []},
            ]})
            ensure_course_dirs(self.root, data["courses"][0])

    def download(self):
        return download_files(self.client, self.root, SITE, 31)

    def test_private_copy_backlinks_and_repeat_sync(self):
        self.catalog([DECK, DECK])
        self.assertEqual(self.download(), (1, 1))
        self.assertEqual(self.download(), (0, 2))
        self.assertEqual(self.client.urls, [DECK])
        data = read_catalog(self.root)
        attachments = [i for i in data["items"] if "moodle_file" in i]
        self.assertEqual(len(attachments), 1)
        path = self.root / attachments[0]["path"]
        self.assertEqual(path.read_bytes(), b"abc")
        self.assertEqual(path.stat().st_mode & 0o777, 0o400)
        self.assertEqual([link["target"] for link in data["links"]], [attachments[0]["id"]] * 2)
        self.assertEqual(list((self.tmp / "moodle-mcp").iterdir()), [])
        path.unlink()
        self.assertEqual(self.download(), (1, 1))
        self.assertEqual(len(read_catalog(self.root)["links"]), 2)

    def test_colliding_filename_survives(self):
        self.catalog([DECK])
        local = self.root / "Moodle/PHYS/Resources/Lecture.pdf"
        local.write_bytes(b"original")
        self.assertEqual(self.download(), (1, 0))
        self.assertEqual(local.read_bytes(), b"original")
        self.assertEqual(len(list(local.parent.iterdir())), 2)

    def test_snapshot_scopes_downloads_even_when_cached_items_share_a_url(self):
        self.catalog([DECK, DECK])
        self.assertEqual(download_files(self.client, self.root, SITE, 31, advertised=set()), (0, 0))
        self.assertEqual(self.client.urls, [])
        self.assertEqual(download_files(self.client, self.root, SITE, 31, advertised={(14, "cm:1", DECK)}), (1, 0))
        data = read_catalog(self.root)
        fresh_item = next(i for i in data["items"] if i.get("moodle", {}).get("key") == "cm:1")
        self.assertEqual([link["source"] for link in data["links"]], [fresh_item["id"]])

    def test_changed_remote_size_preserves_both_revisions(self):
        self.catalog([DECK])
        self.assertEqual(self.download(), (1, 0))
        self.client.bytes = b"revised"
        with edit_catalog(self.root) as (data, _):
            data["items"][0]["moodle"]["details"]["files"][0]["size"] = len(self.client.bytes)
        self.assertEqual(self.download(), (1, 0))
        copies = (self.root / "Moodle/PHYS/Resources").iterdir()
        self.assertEqual({p.read_bytes() for p in copies}, {b"abc", b"revised"})

    def test_unusable_links_and_mismatched_connectors_do_not_import(self):
        self.catalog([SITE + "/login/index.php", DECK + "?token=example", DECK.replace("example.edu", "other.edu")])
        self.assertEqual(self.download(), (0, 3))
        self.assertEqual(self.client.urls, [])
        self.catalog([DECK])
        self.client.alternate = self.tmp / "private.txt"
        self.client.alternate.write_bytes(b"abc")
        self.assertEqual(self.download(), (0, 1))
        self.assertTrue(self.client.alternate.is_file())
        self.client.alternate = None
        self.client.switch_user = True
        with self.assertRaises(MoodleLoginRequired):
            self.download()
        self.assertEqual(list((self.root / "Moodle/PHYS/Resources").iterdir()), [])
