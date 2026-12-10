import unittest

from dogear import records


class RecordsTests(unittest.TestCase):
    def setUp(self):
        self.data = {"version": 1, "courses": [], "items": [], "links": []}
        self.course = records.add_course(self.data, "Winter 2027", "PHYS 101")

    def item(self, kind="assignment", title="Lab", **kwargs):
        return records.add_item(self.data, self.course["id"], kind, title, **kwargs)

    def test_page_references_survive_renaming(self):
        assignment = self.item()
        book = self.item("resource", "Mechanics", path="Winter 2027/PHYS 101/Resources/book.pdf")
        link = records.add_link(self.data, assignment["id"], book["id"], "pp. 28–31")
        book["title"] = "Mechanics, 3rd edition"
        self.assertIs(records.get_item(self.data, link["target"]), book)
        self.assertEqual(link["source"], assignment["id"])
        self.assertEqual(link["locator"], "pp. 28–31")
        self.assertIsNone(book["status"])
        records.validate_catalog(self.data)

    def test_same_material_can_be_cited_at_multiple_pages(self):
        assignment, note = self.item(), self.item("note", "Review")
        for locator in ("p. 12", "p. 14"):
            records.add_link(self.data, assignment["id"], note["id"], locator)
        with self.assertRaises(ValueError):
            records.add_link(self.data, assignment["id"], note["id"], "p. 12")
        self.assertEqual(len(self.data["links"]), 2)

    def test_invalid_links_cannot_enter_the_catalog(self):
        assignment = self.item()
        for target in (self.course["id"], "missing", assignment["id"]):
            with self.subTest(target=target), self.assertRaises(ValueError):
                records.add_link(self.data, assignment["id"], target)
        self.assertEqual(self.data["links"], [])

    def test_remove_link_only_removes_requested_direction_and_locator(self):
        assignment, note = self.item(), self.item("note", "Review")
        first = records.add_link(self.data, assignment["id"], note["id"], "p. 1")
        second = records.add_link(self.data, assignment["id"], note["id"], "p. 2")
        reverse = records.add_link(self.data, note["id"], assignment["id"], "p. 1")
        with self.assertRaises(ValueError):
            records.remove_link(self.data, assignment["id"], note["id"])
        removed = records.remove_link(self.data, assignment["id"], note["id"], "p. 1")
        self.assertIs(removed, first)
        self.assertEqual(self.data["links"], [second, reverse])

    def test_rejected_paths_and_duplicates(self):
        for term in (".git", "..", "/root", "Spring/Fall", "Winter\n2027"):
            with self.subTest(term=term), self.assertRaises(ValueError):
                records.add_course(self.data, term, "MATH 101")
        with self.assertRaises(ValueError):
            records.add_course(self.data, "winter 2027", "phys 101")
        root = self.course["path"]
        for path in ("outside", f"{root}/Notes/../Work/a", f"{root}/Work/a", f"{root}/Notes/"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.item("note", "A note", path=path)
        path = f"{root}/Notes/Study.md"
        self.item("note", "Study", path=path)
        with self.assertRaises(ValueError):
            self.item("note", "My notes", path=path)

    def test_personal_work_status_and_deadlines(self):
        assignment = self.item(due="2027-01-31T23:59-08:00")
        self.assertEqual(assignment["status"], "open")
        records.set_status(self.data, assignment["id"], "done")
        self.assertEqual(assignment["status"], "done")
        for due in ("2027-01-05", "2027-01-05T23:59", "soon"):
            with self.subTest(due=due), self.assertRaises(ValueError):
                self.item(due=due)
        with self.assertRaises(ValueError):
            self.item("resource", "Deck", due="2027-01-05T12:00Z")
        with self.assertRaises(ValueError):
            records.set_status(self.data, assignment["id"], "submitted")

    def test_correct_deadline_without_changing_status_or_references(self):
        assignment, note = self.item(), self.item("note", "Notes")
        source = records.add_link(self.data, assignment["id"], note["id"])
        records.set_status(self.data, assignment["id"], "done")
        due = "2027-01-17T18:00-08:00"
        records.set_due(self.data, assignment["id"], due)
        self.assertEqual(assignment["due"], due)
        records.set_due(self.data, assignment["id"], None)
        self.assertIsNone(assignment["due"])
        self.assertEqual(assignment["status"], "done")
        self.assertEqual(self.data["links"], [source])
        with self.assertRaises(ValueError):
            records.set_due(self.data, note["id"], None)

    def test_failed_deadline_correction_preserves_original(self):
        self.item()
        due = "2027-01-17T18:00-08:00"
        assignment = self.item(due=due)
        for invalid in (None, "soon", "2027-01-12T13:00"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                records.set_due(self.data, assignment["id"], invalid)
            self.assertEqual(assignment["due"], due)

    def test_attach_working_file_preserves_context_and_rejects_conflicts(self):
        assignment = self.item(due="2027-01-31T23:59-08:00")
        note = self.item("note", "Lecture")
        link = records.add_link(self.data, assignment["id"], note["id"])
        root = self.course["path"]
        draft = f"{root}/Work/lab.md"
        other = self.item(title="Report", path=f"{root}/Work/report.md")
        before = assignment.copy()
        records.set_file(self.data, assignment["id"], draft)
        for invalid in (f"{root}/Resources/lab.md", other["path"]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                records.set_file(self.data, assignment["id"], invalid)
        self.assertEqual(records.get_item(self.data, link["source"]), dict(before, path=draft))

    def test_dangling_and_duplicate_persisted_ids_are_rejected(self):
        assignment, note = self.item(), self.item("note", "Review")
        records.add_link(self.data, assignment["id"], note["id"])
        self.data["items"].pop()
        with self.assertRaisesRegex(ValueError, "existing items"):
            records.validate_catalog(self.data)

        note["id"] = assignment["id"]
        self.data["items"].append(note)
        with self.assertRaisesRegex(ValueError, "Duplicate ID"):
            records.validate_catalog(self.data)

    def test_persisted_path_cannot_traverse_outside_course(self):
        note = self.item("note", "Review")
        note["path"] = f"{self.course['path']}/Notes/../../elsewhere"
        with self.assertRaises(ValueError):
            records.validate_catalog(self.data)
