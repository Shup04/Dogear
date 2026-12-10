"""Read the agenda and format its compact Waybar view."""

from datetime import datetime, timezone
from html import escape


def agenda(data: dict, *, from_time: datetime | None = None) -> list[dict]:
    """Return dated, open assignments in deadline order, preserving source offsets."""
    courses = {course["id"]: course for course in data["courses"]}
    rows = []
    for item in data["items"]:
        if item["kind"] != "assignment" or item["status"] != "open" or not item["due"]:
            continue
        if from_time is not None and datetime.fromisoformat(item["due"]) < from_time:
            continue
        course = courses[item["course"]]
        source = item.get("moodle")
        if source and (source["details"].get("submitted") is True or not course["moodle"]["enrolled"]):
            continue
        row = {
            "id": item["id"],
            "title": item["title"],
            "course": course["code"],
            "due": item["due"],
            "status": item["status"],
        }
        if source and source["last_seen"] != course["moodle"]["last_seen"]:
            row["last_seen"] = source["last_seen"]
        rows.append(row)
    return sorted(rows, key=lambda row: datetime.fromisoformat(row["due"]))


def waybar(data: dict, now: datetime | None = None, *, upcoming=False) -> dict:
    """Render the first open deadline and a tooltip with the next five in local time."""
    current = (now or datetime.now(timezone.utc)).astimezone()
    rows = agenda(data, from_time=current if upcoming else None)
    if not rows:
        return {
            "text": "Dogear",
            "tooltip": "No upcoming deadlines." if upcoming else "No open assignments with a due date.",
            "class": "empty",
        }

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
        stale = f" (last seen {row['last_seen'][:10]})" if "last_seen" in row else ""
        tooltip.append(f"{local_due:%Y-%m-%d %H:%M %Z} · {row['course']} · {row['title']}{stale}")
    if len(rows) > 5:
        tooltip.append(f"+{len(rows) - 5} more")

    return {
        "text": escape(f"{first['course']} · {first['title']} · {label}"),
        "tooltip": escape("\n".join(tooltip)),
        "class": state,
    }
