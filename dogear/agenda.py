"""Read the agenda and format its compact Waybar view."""

from datetime import datetime, timezone
from html import escape


def agenda(data: dict) -> list[dict]:
    """Return dated, open assignments in deadline order, preserving source offsets."""
    course_codes = {course["id"]: course["code"] for course in data["courses"]}
    rows = [
        {
            "id": item["id"],
            "title": item["title"],
            "course": course_codes[item["course"]],
            "due": item["due"],
            "status": item["status"],
        }
        for item in data["items"]
        if item["kind"] == "assignment" and item["status"] == "open" and item["due"]
    ]
    return sorted(rows, key=lambda row: datetime.fromisoformat(row["due"]))


def waybar(data: dict, now: datetime | None = None) -> dict:
    """Render the first open deadline and a tooltip with the next five in local time."""
    rows = agenda(data)
    if not rows:
        return {
            "text": "Dogear",
            "tooltip": "No open assignments with a due date.",
            "class": "empty",
        }

    current = (now or datetime.now(timezone.utc)).astimezone()
    first = rows[0]
    due = datetime.fromisoformat(first["due"]).astimezone()
    days_ahead = (due.date() - current.date()).days
    if due < current:
        state, label = "overdue", "overdue"
    elif days_ahead == 0:
        state, label = "today", f"today {due:%H:%M}"
    elif days_ahead == 1:
        state, label = "tomorrow", f"tomorrow {due:%H:%M}"
    else:
        state, label = "upcoming", f"{due:%b %d}"

    tooltip = []
    for row in rows[:5]:
        local_due = datetime.fromisoformat(row["due"]).astimezone()
        tooltip.append(f"{local_due:%Y-%m-%d %H:%M %Z} · {row['course']} · {row['title']}")
    if len(rows) > 5:
        tooltip.append(f"+{len(rows) - 5} more")

    return {
        "text": escape(f"{first['course']} · {first['title']} · {label}"),
        "tooltip": escape("\n".join(tooltip)),
        "class": state,
    }
