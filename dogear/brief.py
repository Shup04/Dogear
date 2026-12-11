"""Build the seven-day view shared by the desktop panel and status bars."""

from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from .agenda import agenda
from .archive import archive_item
from .moodle import needs_login
from .moodle_fetch import _activity_ref, canonical_site
from .workspace import _relative_parts, _walk, _workspace


def _activity_url(site, source):
    if not site or not source.get("url"):
        return None
    try:
        site = canonical_site(site)
        ref = _activity_ref(site, source["url"])
    except ValueError:
        return None
    if ref and source["key"] == f"cm:{ref[1]}":
        return f"{site}/mod/{ref[0]}/view.php?id={ref[1]}"
    return None


def _folder(root, course, item):
    course_dir = Path(course["path"])
    candidates = []
    if item.get("path"):
        candidates.append(Path(item["path"]).parent)
    if item.get("moodle"):
        saved = archive_item(root, item) or {}
        name = saved.get("folder")
        if isinstance(name, str) and name == Path(name).name and not name.startswith(".") and name:
            candidates.extend((course_dir / "Resources/Moodle" / name, course_dir / "Work/Submitted" / name))
    candidates.append(course_dir)
    with _workspace(root) as fd:
        for candidate in candidates:
            if not candidate.is_relative_to(course_dir):
                continue
            try:
                with _walk(fd, _relative_parts(candidate)):
                    return str(root.resolve() / candidate)
            except (FileNotFoundError, NotADirectoryError):
                continue
    return None


def _when(due, today):
    ahead = (due.date() - today).days
    day = ("Today", "Tomorrow")[ahead] if ahead in (0, 1) else f"{due:%a, %b} {due.day}"
    return f"{day} · {due:%H:%M}"


def date_range(brief):
    start = date.fromisoformat(brief["start"])
    end = date.fromisoformat(brief["end"])
    if start.year != end.year:
        return f"{start:%b} {start.day}, {start.year} – {end:%b} {end.day}, {end.year}"
    if start.month != end.month:
        return f"{start:%b} {start.day} – {end:%b} {end.day}"
    return f"{start:%b} {start.day} – {end.day}"


def folder_uri(root, path):
    folder = Path(path).resolve()
    if not folder.is_relative_to(Path(root).resolve()) or not folder.is_dir():
        raise ValueError("This folder is no longer available in your Dogear workspace.")
    return folder.as_uri()


def action_uri(data, root, target, item_id):
    """Resolve a panel action from the current catalog at click time."""
    if target == "archive":
        if item_id is not None:
            raise ValueError("The archive action takes no assignment ID.")
        archive = root / "Moodle"
        return folder_uri(root, archive if archive.is_dir() else root)
    item = next((i for i in data["items"] if i["id"] == item_id and i["kind"] == "assignment"), None)
    if item is None:
        raise ValueError("Choose an assignment from the agenda.")
    if target == "folder":
        course = next(c for c in data["courses"] if c["id"] == item["course"])
        folder = _folder(root, course, item)
        if folder:
            return folder_uri(root, folder)
    elif target == "moodle":
        url = _activity_url(data.get("moodle", {}).get("site"), item.get("moodle", {}))
        if url:
            return url
    raise ValueError("This assignment no longer has that destination.")


def panel_data(brief):
    def entry(row):
        return {**{k: row[k] for k in ("id", "title", "course", "when")},
                "has_url": bool(row["url"]), "has_folder": bool(row["folder"])}

    synced = brief["last_sync"]
    return {"range": date_range(brief), "items": [entry(row) for row in brief["items"]],
            "next_due": entry(brief["next_due"]) if not brief["items"] and brief["next_due"] else None,
            "last_sync": datetime.fromisoformat(synced).astimezone().strftime("%b %d, %H:%M") if synced else None,
            "needs_login": brief["needs_login"]}


def weekly_brief(data, root, now=None):
    """Read open work due from now through the end of the sixth following local day."""
    root = Path(root).expanduser()
    current = (now or datetime.now()).astimezone()
    start = current.date()
    end = start + timedelta(days=6)
    courses = {course["id"]: course for course in data["courses"]}
    items = {item["id"]: item for item in data["items"]}
    account = data.get("moodle", {})
    week = []
    next_due = None
    for row in agenda(data, from_time=current):
        item = items[row["id"]]
        course = courses[item["course"]]
        source = item.get("moodle", {})
        if (course.get("moodle", {}).get("enrolled") is False or "last_seen" in row
                or source.get("details", {}).get("visible") is False):
            continue
        due = datetime.fromisoformat(row["due"]).astimezone()
        entry = {"id": row["id"], "course": row["course"], "title": row["title"],
                 "due": due.isoformat(), "when": _when(due, start),
                 "folder": _folder(root, course, item), "url": _activity_url(account.get("site"), source)}
        if due.date() > end:
            next_due = entry
            break
        week.append(entry)
    return {"days": 7, "start": start.isoformat(), "end": end.isoformat(), "items": week,
            "next_due": next_due, "last_sync": account.get("last_sync"), "needs_login": needs_login(root)}


def weekly_waybar(brief, *, markup=True):
    """Format a weekly brief for Waybar's Pango markup or a plain-text desktop bar."""
    rows = brief["items"]
    if rows:
        first = rows[0]
        ahead = (date.fromisoformat(first["due"][:10]) - date.fromisoformat(brief["start"])).days
        state = ("today", "tomorrow")[ahead] if ahead in (0, 1) else "upcoming"
        text = f"{first['when']} · {first['title']}"
        if len(text) > 36:
            text = text[:35].rstrip() + "…"
        lines = [f"{row['when']} · {row['course']} · {row['title']}" for row in rows[:5]]
        if len(rows) > 5:
            lines.append(f"+{len(rows) - 5} more this week")
    else:
        text, state = "Nothing due this week", "empty"
        lines = [text]
        later = brief["next_due"]
        if later:
            lines.append(f"Next deadline · {later['when']} · {later['course']} · {later['title']}")
    if brief["needs_login"]:
        text, state = "Moodle sign-in needed", "login"
        lines.insert(0, "Sign in to Moodle to refresh your deadlines.")
    tooltip = "\n".join(lines)
    return {"text": escape(text) if markup else text, "tooltip": escape(tooltip) if markup else tooltip,
            "class": state}
