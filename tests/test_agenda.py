import os
import time
import unittest
from datetime import datetime
from unittest.mock import patch

from dogear.agenda import agenda, waybar


def assignment(title, due=None, status="open"):
    return {"id": title, "course": "c1", "kind": "assignment", "title": title,
            "due": due, "status": status}


def catalog(*items):
    return {"version": 1, "courses": [{"id": "c1", "code": "R&D"}],
            "items": list(items), "links": []}


class AgendaTests(unittest.TestCase):
    def test_orders_instants_and_only_lists_dated_open_assignments(self):
        later = assignment("Lab", "2027-01-05T09:00:00-08:00")
        earlier = assignment("Essay", "2027-01-05T13:00:00+00:00")
        data = catalog(later, assignment("Draft"), earlier,
                       assignment("Done", earlier["due"], "done"),
                       {**earlier, "kind": "resource", "id": "rubric"})

        rows = agenda(data)
        self.assertEqual([row["id"] for row in rows], ["Essay", "Lab"])
        self.assertEqual(rows[0], {
            "id": "Essay", "course": "R&D", "title": "Essay",
            "status": "open", "due": earlier["due"],
        })

    def test_waybar_uses_local_dates_and_escapes_markup(self):
        # 05:00 UTC falls on the previous evening in Vancouver in January.
        now = datetime.fromisoformat("2027-01-24T23:00:00+00:00")
        item = assignment("Heat < energy", "2027-01-25T05:00:00+00:00")
        self.addCleanup(time.tzset)
        with patch.dict(os.environ, {"TZ": "PST8"}):
            time.tzset()
            result = waybar(catalog(item), now)
        self.assertEqual(result["class"], "today")
        self.assertEqual(result["text"], "R&amp;D · Heat &lt; energy · today 21:00")
        self.assertIn("2027-01-24 21:00 PST", result["tooltip"])
        self.assertIn("Heat &lt; energy", result["tooltip"])

    def test_overdue_and_empty_states(self):
        now = datetime.fromisoformat("2027-01-24T23:00:00+00:00")
        item = assignment("Reading", "2027-01-01T10:00:00+00:00")
        self.assertEqual(waybar(catalog(item), now)["class"], "overdue")
        item["status"] = "done"
        result = waybar(catalog(item), now)
        self.assertEqual(result["class"], "empty")
        self.assertIn("due date", result["tooltip"])
