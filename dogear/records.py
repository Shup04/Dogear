"""Course records and directed references in a Dogear workspace catalog."""

from datetime import datetime
import re
from uuid import uuid4


FOLDERS = {"assignment": "Work", "resource": "Resources", "note": "Notes"}
STATUSES = ("open", "done")
COURSE_PERIODS = ("current", "upcoming", "past", "unknown")
LECTURE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,120}")


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f"{field} must be nonempty, single-line text")
    return value


def _path_part(value):
    _text(value, "Path component")
    if value.startswith(".") or "/" in value or "\\" in value or value != value.strip():
        raise ValueError(f"Unsafe path component: {value!r}")
    return value


def _course_path(term, code):
    return f"{_path_part(term)}/{_path_part(code)}"


def _find(rows, key, label):
    matches = [row for row in rows if row["id"] == key]
    if len(matches) != 1:
        raise ValueError(f"Expected one {label} with ID {key!r}, found {len(matches)}")
    return matches[0]


def get_item(data, item_id):
    return _find(data["items"], item_id, "item")


def add_course(data, term, code):
    path = _course_path(term, code)
    if any(course["path"].casefold() == path.casefold() for course in data["courses"]):
        raise ValueError(f"Course already exists: {path}")
    course = {"id": uuid4().hex, "term": term, "code": code, "path": path}
    data["courses"].append(course)
    return course


def _check_item(course, item):
    kind = _text(item["kind"], "Kind")
    if kind not in FOLDERS:
        raise ValueError(f"Unknown item kind: {kind!r}")
    _text(item["title"], "Title")
    path = item["path"]
    if "asides" in item:
        if (kind != "note" or path is not None or "moodle" in item or "moodle_file" in item
                or not LECTURE_ID.fullmatch(_text(item["asides"], "Lecture ID"))):
            raise ValueError("A Lecture Asides reference must be a note with a valid lecture ID and no local file.")
    if path is not None:
        root = f"{course['path']}/{FOLDERS[kind]}/"
        if not _text(path, "Path").startswith(root):
            raise ValueError(f"File path must be relative to the workspace and inside {root}")
        for part in path.removeprefix(root).split("/"):
            _path_part(part)
    if kind != "assignment":
        if item["due"] is not None or item["status"] is not None:
            raise ValueError("Only assignments have a deadline or work status")
        return
    if item["status"] not in STATUSES:
        raise ValueError("Work status must be open or done")
    if item["due"] is not None:
        due = datetime.fromisoformat(_text(item["due"], "Deadline"))
        if due.tzinfo is None:
            raise ValueError("Deadline must include a UTC offset, for example 2027-01-15T17:00-08:00")


def _item_key(item):
    if "asides" in item:
        return ("asides", item["course"], item["asides"])
    if item["path"] is not None:
        return ("file", item["path"].casefold())
    if "moodle" in item:
        return ("moodle", item["course"], item["moodle"]["key"])
    return ("unfiled", item["course"], item["kind"], item["title"], item["due"])


def _check_unique_item(items, item):
    key = _item_key(item)
    if any(other["id"] != item["id"] and _item_key(other) == key for other in items):
        raise ValueError("An item with this file or the same unfiled details already exists")


def add_item(data, course_id, kind, title, path=None, due=None, *, moodle_key=None):
    course = _find(data["courses"], course_id, "course")
    item = {
        "id": uuid4().hex,
        "course": course_id,
        "kind": kind,
        "title": title,
        "path": path,
        "due": due,
        "status": "open" if kind == "assignment" else None,
    }
    if moodle_key is not None:
        item["moodle"] = {"key": _text(moodle_key, "Moodle item key"), "details": {}}
    _check_item(course, item)
    _check_unique_item(data["items"], item)
    data["items"].append(item)
    return item


def set_status(data, item_id, status):
    item = get_item(data, item_id)
    if item["kind"] != "assignment":
        raise ValueError("Only assignments have a work status")
    if status not in STATUSES:
        raise ValueError("Work status must be open or done")
    item["status"] = status
    return item


def _update_item(data, item, **fields):
    updated = dict(item, **fields)
    _check_item(_find(data["courses"], item["course"], "course"), updated)
    _check_unique_item(data["items"], updated)
    item.update(fields)
    return item


def set_due(data, item_id, due):
    item = get_item(data, item_id)
    if item["kind"] != "assignment":
        raise ValueError("Only assignments have a deadline")
    return _update_item(data, item, due=due)


def set_file(data, item_id, path):
    return _update_item(data, get_item(data, item_id), path=path)


def _link_key(link):
    return (link["source"], link["target"], link["locator"])


def _check_link(link, item_ids):
    source = _text(link["source"], "Source ID")
    target = _text(link["target"], "Target ID")
    if source not in item_ids or target not in item_ids:
        raise ValueError("Both ends of a link must be existing items")
    if source == target:
        raise ValueError("An item cannot link to itself")
    if link["locator"] is not None:
        _text(link["locator"], "Locator")
    if "evidence" in link:
        evidence = link["evidence"]
        if not isinstance(evidence, dict):
            raise ValueError("Invalid link evidence")
        _text(evidence.get("reason"), "Connection reason")
        for side in ("source", "target"):
            passage = evidence.get(side)
            if not isinstance(passage, dict) or passage.get("item") != link[side]:
                raise ValueError("Connection evidence must identify the linked items")
            _text(passage.get("text"), "Excerpt")
            _text(passage.get("location"), "Location")
            if passage.get("path") is not None:
                _text(passage["path"], "Source file")
    return _link_key(link)


def add_link(data, from_id, to_id, locator=None):
    """Link to an item or to a location within it, e.g. 'slides 4–8'."""
    link = {"source": from_id, "target": to_id, "locator": locator}
    key = _check_link(link, {item["id"] for item in data["items"]})
    if any(_link_key(other) == key for other in data["links"]):
        raise ValueError("Link already exists")
    data["links"].append(link)
    return link


def remove_link(data, from_id, to_id, locator=None):
    key = (from_id, to_id, locator)
    for index, link in enumerate(data["links"]):
        if _link_key(link) == key:
            return data["links"].pop(index)
    raise ValueError("No link matches this source, target and locator")


def _rows(data, name, fields):
    rows = data.get(name)
    if not isinstance(rows, list):
        raise ValueError(f"Catalog requires a list of {name}")
    for row in rows:
        if not isinstance(row, dict) or not fields <= row.keys():
            raise ValueError(f"Missing required fields in catalog {name}")
    return rows


def _unique(seen, value, label):
    if value in seen:
        raise ValueError(f"Duplicate {label} in catalog")
    seen.add(value)


def _source_metadata(row, required):
    metadata = row["moodle"]
    if not isinstance(metadata, dict):
        raise ValueError("Invalid Moodle metadata in the workspace")
    for key, expected in required.items():
        if type(metadata.get(key)) is not expected:
            raise ValueError(f"Invalid Moodle metadata field {key!r}")
    for key in ("last_sync", "last_seen", "due"):
        if metadata.get(key) is not None:
            stamp = datetime.fromisoformat(_text(metadata[key], key))
            if stamp.tzinfo is None:
                raise ValueError(f"Moodle {key} must include a UTC offset")
    for warning in metadata.get("warnings", []):
        _text(warning, "Moodle warning")
    return metadata


def _check_report_rows(rows, label):
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"Moodle {label} must contain a list of records")


def validate_catalog(data):
    """Check persisted records before using their paths or following their links."""
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("Unsupported catalog version (expected 1)")

    ids = set()
    courses = {}
    paths = set()
    moodle_courses = set()
    if "moodle" in data:
        account = _source_metadata(data, {"site": str, "user_id": int, "last_sync": str, "warnings": list})
        _text(account.get("mode", "unknown"), "Moodle connection mode")
        if account["user_id"] <= 0 or not account["site"].startswith("https://"):
            raise ValueError("Moodle sync requires an account ID and HTTPS site")
    for course in _rows(data, "courses", {"id", "term", "code", "path"}):
        _unique(ids, _text(course["id"], "Course ID"), "ID")
        if "alias" in course and len(_text(course["alias"], "Display name")) > 120:
            raise ValueError("Use up to 120 characters for the course name.")
        if "period_override" in course and course["period_override"] not in COURSE_PERIODS:
            raise ValueError("Choose a valid course period.")
        path = _course_path(course["term"], course["code"])
        if course["path"] != path:
            raise ValueError("Course path must match its term and code")
        _unique(paths, path.casefold(), "course path")
        if "moodle" in course:
            info = _source_metadata(course, {"id": int, "name": str, "shortname": str, "enrolled": bool, "last_seen": str,
                                             "reports": dict, "reports_at": dict, "warnings": list})
            if "moodle" not in data:
                raise ValueError("Moodle courses require a workspace account")
            _unique(moodle_courses, info["id"], "Moodle course")
            for name, report in info["reports"].items():
                if name in ("grades", "sections", "announcements", "calendar_upcoming", "calendar_past"):
                    _check_report_rows(report, name)
                if name in ("grade_overview", "enrollment") and not isinstance(report, dict):
                    raise ValueError(f"Invalid Moodle {name} report")
        courses[course["id"]] = course

    item_ids = set()
    item_keys = set()
    moodle_keys = set()
    for item in _rows(data, "items", {"id", "course", "kind", "title", "path", "due", "status"}):
        _unique(ids, _text(item["id"], "Item ID"), "ID")
        course_id = _text(item["course"], "Course ID")
        if course_id not in courses:
            raise ValueError("Item belongs to an unknown course")
        _check_item(courses[course_id], item)
        if "moodle" in item:
            source = _source_metadata(item, {"key": str, "details": dict, "last_seen": str})
            if "moodle" not in courses[course_id]:
                raise ValueError("Moodle activity belongs to an unlinked course")
            _unique(moodle_keys, (course_id, _text(source.get("key"), "Moodle item key")), "Moodle item")
            if source.get("url") is not None:
                _text(source["url"], "Moodle activity URL")
            if "files" in source["details"]:
                _check_report_rows(source["details"]["files"], "files")
        _unique(item_keys, _item_key(item), "item")
        item_ids.add(item["id"])

    links = set()
    for link in _rows(data, "links", {"source", "target", "locator"}):
        _unique(links, _check_link(link, item_ids), "link")
    dismissed = data.get("dismissed_connections", [])
    if not isinstance(dismissed, list) or any(not isinstance(code, str) for code in dismissed):
        raise ValueError("Dismissed connections must be a list of codes")
