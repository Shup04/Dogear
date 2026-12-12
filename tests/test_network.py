"""Overview suggestions use current visible evidence and never approve themselves."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dogear import asides, connections, library, records, topics
from dogear.moodle_merge import merge_snapshot
from dogear.network import Network
from dogear.workspace import edit_catalog, init_workspace, read_catalog


class NetworkTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / 'Private'
        init_workspace(self.root)
        with edit_catalog(self.root) as (data, _):
            self.course = records.add_course(data, 'Fall', 'Mechanics')
            records.add_course(data, 'Winter', 'Physics')
        init_workspace(self.root)
        self.graph = Network(self.root)
        self.task = library.create(self.root, "Fall/Mechanics/Work", "Lab 4.md", "assignment", "Draw the apparatus.")
        self.lecture = library.create(self.root, "Fall/Mechanics/Notes", "Tuesday.md", "note",
                                      "[13:45] In lab four, omit the last trial.")

    def test_review_preserves_direction_and_original_passages(self):
        original = read_catalog(self.root)
        edge, = self.graph.overview()['edges']
        self.assertEqual(read_catalog(self.root), original)
        self.assertTrue(edge["suggested"])
        self.assertFalse(edge["cross"])
        self.assertEqual(edge["source"], self.task["item"])
        self.assertEqual(edge["target"], self.lecture["item"])
        result = self.graph.inspect(edge)
        self.assertEqual(result["target"]["location"], "13:45")
        self.assertTrue(result["remark"])
        self.graph.inspect({**edge, "action": "save", "target": "tampered", "text": "invented"})
        link, = read_catalog(self.root)["links"]
        self.assertEqual(link["target"], self.lecture["item"])
        self.assertIn("omit the last trial", link["evidence"]["target"]["text"])
        self.assertFalse(self.graph.overview()["edges"])

    def test_dismiss_restore_and_reuse_index_across_presentation_changes(self):
        with patch.object(topics, 'describe', wraps=topics.describe) as build:
            edge, = self.graph.overview()["edges"]
            before = build.call_count
            self.graph.inspect({**edge, "action": "dismiss"})
            version = self.graph.inspect(edge)["version"]
            with edit_catalog(self.root) as (data, _):
                data["courses"][0]["alias"] = "A personal name"
            state = self.graph.overview()
            self.assertFalse(state["edges"])
            hidden, = state["dismissed"]
            self.graph.inspect({**hidden, "action": "restore", "version": version})
            self.assertEqual([edge], self.graph.overview()["edges"])
            self.assertEqual(build.call_count, before)

    def test_concurrent_overviews_reuse_unchanged_courses_and_publish_fresh_results(self):
        with (patch.object(topics, "describe", wraps=topics.describe) as build,
              patch.object(topics, "infer", wraps=topics.infer) as infer,
              ThreadPoolExecutor(max_workers=3) as workers):
            scans = [workers.submit(self.graph.overview) for _ in range(3)]
            first, second, third = (scan.result(timeout=5) for scan in scans)
            self.assertEqual(first, second)
            self.assertEqual(first, third)
            self.assertEqual((build.call_count, infer.call_count), (2, 1))
            first["edges"].clear()
            self.assertTrue(self.graph.overview()["edges"])
            (self.root / self.lecture["path"]).write_text("Correction. Include all trials.")
            self.assertFalse(self.graph.overview()["edges"])
            self.assertEqual((build.call_count, infer.call_count), (3, 2))
            self.assertFalse(self.graph.progress)

    def test_save_does_not_trust_a_modified_cache_with_a_current_file_stamp(self):
        self.graph.overview()
        name = sha256(self.lecture["path"].encode()).hexdigest() + ".json"
        cache = self.root / ".dogear-index" / name
        saved = json.loads(cache.read_text())
        saved["rows"] = [["13:45", "For lab four, omit every trial."]]
        cache.write_text(json.dumps(saved))
        edge, = self.graph.overview()["edges"]
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            self.graph.inspect({**edge, "action": "save"})
        self.assertFalse(read_catalog(self.root)["links"])

    def test_edit_between_listing_and_save_rejects_stale_evidence(self):
        edge, = self.graph.overview()["edges"]
        (self.root / self.lecture["path"]).write_text("The first experiment was repeated.")
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            self.graph.inspect({**edge, "action": "save"})
        self.assertFalse(read_catalog(self.root)["links"])
        self.assertFalse(self.graph.overview()["edges"])
        with self.assertRaises(ValueError):
            self.graph.inspect(edge)

    def test_title_match_rechecks_source_and_course_without_losing_unfiled_titles(self):
        edge, = self.graph.overview()["edges"]
        review = self.graph.inspect(edge)
        self.assertEqual(review["source"]["location"], "title")
        path = self.root / self.task["path"]
        path.write_text("The instructions now refer to a different experiment.")
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            self.graph.inspect({**edge, "action": "save"})
        edge, = self.graph.overview()["edges"]
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            self.graph.inspect({**edge, "action": "save", "version": review["version"]})
        library.move(self.root, self.task["path"], "Winter/Physics/Work/Lab 4.md")
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            self.graph.inspect({**edge, "action": "dismiss"})
        self.assertFalse(self.graph.overview()["edges"])
        with edit_catalog(self.root) as (data, _):
            assignment = records.add_item(data, self.course["id"], "assignment", "Lab 4")
        edge, = self.graph.overview()["edges"]
        self.assertEqual(edge["source"], assignment["id"])
        self.graph.inspect({**edge, "action": "save"})
        self.assertEqual(len(read_catalog(self.root)["links"]), 1)

    def test_missing_file_cannot_keep_suggesting_its_catalog_title(self):
        path = self.root / self.task["path"]
        path.write_text("")
        edge, = self.graph.overview()["edges"]
        path.unlink()
        with self.assertRaises(ValueError):
            self.graph.inspect({**edge, "action": "save"})
        state = self.graph.overview()
        self.assertFalse(state["edges"])
        self.assertIn(self.task["item"], state["warnings"])
        self.assertFalse(read_catalog(self.root)["links"])

    def test_edit_during_save_aborts_before_catalog_commit(self):
        edge, = self.graph.overview()["edges"]
        review = connections._review

        def edit_then_review(*args, **kwargs):
            (self.root / self.lecture["path"]).write_text("Correction. Include all trials.")
            return review(*args, **kwargs)

        with patch.object(connections, "_review", edit_then_review), self.assertRaises(ValueError):
            self.graph.inspect({**edge, "action": "save"})
        self.assertFalse(read_catalog(self.root)["links"])

    def test_changed_lecture_reference_with_identical_export_needs_new_review(self):
        vault = self.root.parent / "Vault"
        self.enterContext(patch.dict(os.environ, LECTURE_ASIDES_VAULT=str(vault)))
        (vault / "Remarks").mkdir(parents=True)
        for key in ("first", "second"):
            (vault / "Remarks" / (key + ".md")).write_text(
                "# Analysis — Remarks\n\n2027-01-14 · Physics\n\n- For lab four, omit the last trial.")
        key = asides.action(self.root, {"op": "link", "course": self.course["id"], "lecture": "first"})["item"]
        edge = next(e for e in self.graph.overview()["edges"] if e["target"] == key)
        self.assertIn("Remarks", self.graph.inspect(edge)["target"]["location"])
        with edit_catalog(self.root) as (data, _):
            records.get_item(data, key)["asides"] = "second"
        with self.assertRaises(ValueError):
            self.graph.inspect({**edge, "action": "save"})
        self.graph.overview()
        remarks = vault / "Remarks" / "second.md"
        remarks.write_text(remarks.read_text().replace("Analysis", "Corrections"))
        with self.assertRaises(ValueError):
            self.graph.inspect({**edge, "action": "save"})
        self.graph.overview()
        self.assertEqual(self.graph.inspect(edge)["target"]["title"], "Corrections")
        remarks.unlink()
        with self.assertRaises(ValueError):
            self.graph.inspect({**edge, "action": "dismiss"})
        self.assertFalse(read_catalog(self.root)["links"])
        audio = vault / "Recordings" / "second" / "audio.mp3"
        audio.parent.mkdir(parents=True)
        audio.write_bytes(b"orphan audio")
        (self.root / self.task["path"]).write_text(f"[Remarks](#dogear={key})")
        state = self.graph.overview()
        self.assertNotIn(key, {e["target"] for e in state["edges"]})
        self.assertFalse(state["inline"])
        self.assertIn(key, state["gaps"])

    def test_hidden_and_removed_destinations_leave_no_stale_candidates_or_citations(self):
        task = {"key": "cm:1", "kind": "assignment", "title": "Quiz 8", "details": {}}
        note = {"key": "cm:2", "kind": "note", "title": "Talk",
                "details": {"content": "For quiz eight, omit the last part."}}
        course = {"id": 7, "name": "Biology", "shortname": "BIOL", "items": [task, note],
                  "reports": {}, "warnings": []}
        with edit_catalog(self.root) as (data, _):
            merge_snapshot(data, {"site": "https://moodle.example.edu", "user_id": 1,
                                  "warnings": [], "courses": [course]})
        first, second = sorted(self.graph.overview()["edges"], key=lambda e: e["source"] != self.task["item"])
        path = self.root / self.task["path"]
        path.write_text(f'[Talk](#dogear={second["target"]})')
        self.assertTrue(self.graph.overview()["inline"])
        with edit_catalog(self.root) as (data, _):
            records.get_item(data, second["target"])["moodle"]["details"]["visible"] = False
            data["items"].remove(records.get_item(data, first["target"]))
        for edge in (first, second):
            with self.assertRaisesRegex(ValueError, "no longer available"):
                self.graph.inspect({**edge, "action": "save"})
        state = self.graph.overview()
        self.assertFalse(state["edges"] or state["inline"] or state["dismissed"])
        self.assertFalse(read_catalog(self.root)["links"])

    def test_invalid_or_superseded_review_does_not_change_catalog(self):
        edge, = self.graph.overview()["edges"]
        original = read_catalog(self.root)
        for args in ({}, {"code": []}, {"code": {}}, {"code": True}, {**edge, "action": ["save"]},
                     {**edge, "action": "save", "version": None},
                     {**edge, "action": "restore"}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.graph.inspect(args)
        self.assertEqual(read_catalog(self.root), original)
        self.graph.inspect({**edge, "action": "dismiss"})
        with self.assertRaises(ValueError):
            self.graph.inspect({**edge, "action": "save"})
        with edit_catalog(self.root) as (data, _):
            records.add_link(data, edge["target"], edge["source"])
        self.assertFalse(self.graph.overview()["dismissed"])
        with self.assertRaises(ValueError):
            self.graph.inspect({**edge, "action": "restore"})
        self.assertEqual(read_catalog(self.root), data)

    def test_numbered_references_do_not_cross_courses(self):
        library.create(self.root, "Winter/Physics/Work", "Lab 4.md", "assignment", "Cast the metal.")
        candidate, = self.graph.overview()["edges"]
        self.assertFalse(candidate["cross"])

    def test_draft_citation_supersedes_suggestion_until_removed(self):
        suggestion, = self.graph.overview()["edges"]
        path = self.root / self.task["path"]
        content = path.read_text()
        path.write_text(content + "\n[Lecture](#dogear=" + self.lecture["item"] + "&at=13%3A45)")
        state = self.graph.overview()
        edge, = state["inline"]
        self.assertEqual(edge["locator"], "13:45")
        self.assertEqual(edge["source"], self.task["item"])
        self.assertEqual(edge["target"], self.lecture["item"])
        self.assertFalse(state["edges"])
        with self.assertRaisesRegex(ValueError, "already linked"):
            self.graph.inspect({**suggestion, "action": "save"})
        self.assertFalse(read_catalog(self.root)["links"])
        path.write_text(content)
        state = self.graph.overview()
        self.assertFalse(state["inline"])
        self.assertEqual(len(state["edges"]), 1)

    def test_dense_cluster_is_bounded_and_deterministic(self):
        for number in range(6):
            library.create(self.root, "Fall/Mechanics/Notes", f"Section {number}.md", "note",
                           "Angular momentum is conserved under rotational symmetry.")
        library.create(self.root, "Winter/Physics/Notes", "Revision.md", "note",
                       "Angular momentum is conserved under rotational symmetry.")
        edges = self.graph.overview()["edges"]
        self.assertGreater(len(edges), 4)
        self.assertEqual(sum(e["cross"] for e in edges), 1)
        self.assertEqual(edges, Network(self.root).overview()["edges"])
        for key in {e[k] for k in ("source", "target") for e in edges}:
            self.assertLessEqual(sum(key in (e["source"], e["target"]) and not e["cross"] for e in edges), 3)
            self.assertLessEqual(sum(key in (e["source"], e["target"]) and e["cross"] for e in edges), 1)

    def test_overview_identifies_files_without_passages(self):
        silent = library.create(self.root, "Winter/Physics/Notes", "Empty.md", "note", "")
        state = self.graph.overview()
        self.assertEqual(state["reviewed"], 2)
        self.assertEqual(state["total"], 3)
        self.assertEqual(state["gaps"], [silent["item"]])
        self.assertIn(silent["item"], state["warnings"])
