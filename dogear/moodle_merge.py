"""Merge normalized, account-scoped Moodle observations into a Dogear catalog."""

from datetime import datetime, timezone

from . import records


def _label(value, fallback):
    return " ".join("".join(c if c.isprintable() else " " for c in value).split()) or fallback


def _folder_code(shortname, course_id, occupied):
    # Leave room for a disambiguator within Linux's filename byte limit.
    base = shortname.replace("/", "-").replace("\\", "-").strip(" .")
    base = base.encode("utf-8")[:180].decode("utf-8", "ignore").strip() or f"Course {course_id}"
    code = base
    suffix = 1
    while f"Moodle/{code}".casefold() in occupied:
        code = f"{base} [{course_id}]" if suffix == 1 else f"{base} [{course_id}-{suffix}]"
        suffix += 1
    return code


def _refresh_item(item, remote, observed):
    source = item["moodle"]
    source["last_seen"] = observed
    item["title"] = _label(remote["title"], item["title"])
    # Some listings first identify an activity as a plain course resource. Keep
    # an attached file in its existing category when later reports add detail.
    if remote["kind"] == "assignment" and item["kind"] == "resource" and item["path"] is None:
        item.update(kind="assignment", status="open")
    if "due" in remote:
        if item["kind"] == "assignment" and item["due"] == source.get("due"):
            item["due"] = remote["due"]
        source["due"] = remote["due"]
    if "url" in remote:
        source["url"] = remote["url"]
    source["details"].update(remote["details"])


def check_account(previous, site, user_id):
    if type(user_id) is not int or user_id <= 0:
        raise ValueError("Moodle must identify the signed-in student before a sync.")
    if previous and (previous["site"], previous["user_id"]) != (site, user_id):
        raise ValueError("This workspace is linked to a different Moodle account or site. Choose its original account or another workspace.")


def merge_snapshot(data, snapshot, *, started_at=None):
    """Apply a fetch inside edit_catalog; omitted report fields keep their last observation."""
    site, user_id = snapshot["site"], snapshot["user_id"]
    previous = data.get("moodle")
    check_account(previous, site, user_id)
    observed = started_at or datetime.now(timezone.utc).isoformat()
    instant = datetime.fromisoformat(observed)
    if instant.tzinfo is None:
        raise ValueError("Moodle sync time must include a UTC offset.")
    if previous and instant < datetime.fromisoformat(previous["last_sync"]):
        raise ValueError("A newer Moodle sync already updated this workspace.")

    courses = {course["moodle"]["id"]: course for course in data["courses"] if "moodle" in course}
    items = {(item["course"], item["moodle"]["key"]): item for item in data["items"] if "moodle" in item}
    occupied = {course["path"].casefold() for course in data["courses"]}
    seen_courses = set()
    totals = {"courses": 0, "items": 0, "new_courses": 0, "new_items": 0}

    for remote in snapshot["courses"]:
        remote_id = remote["id"]
        if type(remote_id) is not int or remote_id <= 0 or remote_id in seen_courses:
            raise ValueError("The Moodle enrollment list contains an invalid or repeated course ID.")
        seen_courses.add(remote_id)
        name = _label(remote["name"], f"Course {remote_id}")
        shortname = _label(remote["shortname"], name)
        course = courses.get(remote_id)
        cached = "cached_from" in remote
        if cached and (course is None or not course["moodle"]["enrolled"]
                       or course["moodle"]["last_seen"] != remote["cached_from"]
                       or previous["mode"] != snapshot["mode"]):
            raise ValueError("Cached Moodle course data changed during sync. Run the sync again.")
        if course is None:
            code = _folder_code(shortname, remote_id, occupied)
            course = records.add_course(data, "Moodle", code)
            occupied.add(course["path"].casefold())
            course["moodle"] = {"id": remote_id, "reports": {}, "reports_at": {}}
            totals["new_courses"] += 1
        info = course["moodle"]
        info.update(name=name, shortname=shortname, enrolled=True)
        info["reports"].update(remote["reports"])
        info["reports_at"].update(dict.fromkeys(remote["reports"], observed))
        totals["courses"] += 1
        if cached:
            totals["cached_courses"] = totals.get("cached_courses", 0) + 1
            continue
        info.update(last_seen=observed, warnings=remote["warnings"],
                    full_read_complete=not (snapshot["warnings"] or remote["warnings"]))
        seen_keys = set()
        for entry in remote["items"]:
            key = entry["key"]
            if key in seen_keys:
                raise ValueError("The Moodle course contains a repeated activity key.")
            seen_keys.add(key)
            item = items.get((course["id"], key))
            if item is None:
                title = _label(entry["title"], "Untitled activity")
                item = records.add_item(data, course["id"], entry["kind"], title, moodle_key=key)
                totals["new_items"] += 1
            _refresh_item(item, entry, observed)
            totals["items"] += 1

    for remote_id, course in courses.items():
        if remote_id not in seen_courses:
            course["moodle"]["enrolled"] = False
    data["moodle"] = {"site": site, "user_id": user_id, "mode": snapshot.get("mode", "unknown"),
                      "last_sync": observed, "warnings": snapshot["warnings"]}
    return totals
