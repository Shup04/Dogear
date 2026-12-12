"""Editor citations are evidence in the draft, not inferred or saved links."""

from io import BytesIO
import json
import unittest
from urllib.parse import urlencode

from dogear.extract import extract
from dogear.inline import references
from dogear.materials import Passage


class InlineTests(unittest.TestCase):
    def setUp(self):
        self.path = "Fall/Phys/Work/Lab 3.md"
        self.book = "Winter/Math/Resources/Linéar algebra & A+B.pdf"
        self.items = {
            "draft": {"kind": "assignment", "path": self.path, "course": "phys"},
            "book": {"kind": "resource", "path": self.book, "course": "math"},
            "talk": {"kind": "note", "asides": "monday", "path": None, "course": "phys"},
        }

    def links(self, text, extra=()):
        lines, _ = extract(BytesIO(text.encode()), self.path)
        rows = [Passage("draft", at, words, self.path) for at, words in lines]
        return references([*rows, *extra], self.items)

    def test_editor_link_across_courses_preserves_direction_and_readable_label_only(self):
        query = urlencode({"dogear": "book", "at": "page 2", "path": self.book})
        text = r"See [A\_B \[part \*1\*\] · page 2](#" + query + ")."
        edge, = self.links("Introduction\n\n" + text)
        self.assertEqual(edge, {
            "source": "draft", "target": "book", "locator": "page 2",
            "inline": True, "reason": "Inline citation",
            "evidence": {
                "source": {"item": "draft", "path": self.path, "location": "line 3",
                           "text": "A_B [part *1*] · page 2"},
                "target": {"item": "book", "path": self.book, "location": "page 2"},
            },
        })

    def test_timestamps_in_labels_stay_attached_to_the_draft_line(self):
        text = "[Monday · Transcript · 02:44](#dogear=talk&at=Transcript+%C2%B7+02%3A44)"
        edge, = self.links(text)
        self.assertEqual(edge["locator"], "Transcript · 02:44")
        self.assertEqual(edge["evidence"]["source"]["location"], "line 1")
        self.assertNotIn("text", edge["evidence"]["target"])

    def test_first_mention_wins_but_distinct_destinations_are_preserved(self):
        link = "[Book](#dogear=book)"
        text = "word " * 64 + link + " word" * 25 + "\n" + link + " [Next](#dogear=book&at=page+5)"
        a, b = self.links(text)
        self.assertIsNone(a["locator"])
        self.assertEqual(a["evidence"]["source"]["location"], "line 1")
        self.assertEqual(b["locator"], "page 5")

    def test_ignore_markup_examples_images_escapes_and_incidental_urls(self):
        link = "[Book](#dogear=book)"
        examples = ["#dogear=book", "[Book](https://example.org/#dogear=book)", "\\" + link,
                    "!" + link, "``" + link + "``", "<!-- " + link + " -->",
                    "```" + link + "```", "```markdown\n" + link + "\n```", "~~~\n" + link + "\n~~~",
                    "<!--\n" + link + "\n-->", "> ```\n> " + link + "\n> ```"]
        for example in examples:
            with self.subTest(example=example):
                edge, = self.links(example + "\n[Lecture](#dogear=talk)")
                self.assertEqual(edge["target"], "talk")

    def test_reject_ambiguous_invalid_or_inaccessible_destinations(self):
        self.items["secret"] = {"moodle": {"details": {"visible": False}}}
        for key in ["draft", "secret", "gone", "Book", "boo", "book&dogear=talk", "book&url=x",
                    "book&at=%0A", "book&at=%xx", "book&at=%EF", "book&at=x&at=y"]:
            with self.subTest(key=key):
                self.assertEqual(self.links("[Source](#dogear=" + key + ")"), [])
        self.items["draft"]["asides"] = "monday"
        self.assertEqual(self.links("[Same lecture](#dogear=talk)"), [])

    def test_only_read_local_draft_bodies(self):
        text = "[Book](#dogear=book)"
        rows = [Passage("draft", "title", text), Passage("draft", "Moodle instructions", text),
                Passage("draft", "line 1", text, "Fall/Phys/Work/Submitted/mine.md"),
                Passage("talk", "Transcript · 01:20", text), Passage("book", "page 1", text, self.book)]
        self.assertEqual(references(rows, self.items), [])
        for kind, path in [("resource", "Fall/Phys/Resources/example.md"),
                           ("assignment", "Fall/Phys/Work/Submitted/test.md"),
                           ("note", "Fall/Phys/Notes/slides.pdf")]:
            self.items["draft"].update(kind=kind, path=path)
            self.assertEqual(references([Passage("draft", "line 1", text, path)], self.items), [])

    def test_note_after_an_unclosed_fence_still_links(self):
        path = "Fall/Phys/Notes/review.markdown"
        self.items["note"] = {"kind": "note", "path": path, "course": "phys"}
        row = Passage("note", "line 1", "`[Example](#dogear=talk)` [Book](#dogear=book)", path)
        edge, = self.links("```markdown\n[Example](#dogear=talk)", [row])
        self.assertEqual((edge["source"], edge["target"]), ("note", "book"))

    def test_archive_path_must_belong_to_the_target(self):
        path = "Fall/Phys/Resources/Moodle/handout.pdf"
        self.items["archive"] = {"kind": "resource", "path": None, "course": "phys"}
        text = "[Handout](#" + urlencode({"dogear": "archive", "path": path}) + ")"
        edge, = self.links(text, [Passage("archive", "page 2", "text", path)])
        self.assertEqual(edge["evidence"]["target"]["path"], path)
        stale, = self.links(text, [Passage("book", "page 2", "text", path)])
        self.assertIsNone(stale["evidence"]["target"]["path"])
        self.assertNotIn("handout.pdf", json.dumps(stale))

    def test_long_labels_and_locations_are_bounded(self):
        edge, = self.links("[" + "x" * 500 + "](#dogear=book&at=" + "y" * 500 + ")")
        self.assertLessEqual(len(edge["locator"]), 180)
        self.assertLessEqual(len(edge["evidence"]["source"]["text"]), 180)
