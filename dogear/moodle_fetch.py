"""Read student-visible Moodle data using the local moodle-mcp v1.2.1 tools."""

from datetime import datetime, timedelta, timezone
from html import unescape
import re
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

from .moodle_client import MoodleLoginRequired, MoodleToolError
from .moodle_merge import check_account


def canonical_site(value):
    url = urlsplit(value.strip())
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.query or url.fragment or not url.netloc.isascii() or not re.fullmatch(r"[a-zA-Z0-9.:\[\]-]+", url.netloc)
            or not re.fullmatch(r"(?:/[A-Za-z0-9_.~-]+)*/?", url.path)
            or any(part in (".", "..") for part in url.path.split("/"))):
        raise ValueError("Use the Moodle site's HTTPS base URL, for example https://moodle.tru.ca.")
    # Accessing .port also validates the numeric range.
    host = url.hostname if ":" not in url.hostname else f"[{url.hostname}]"
    port = f":{url.port}" if url.port not in (None, 443) else ""
    return f"https://{host}{port}{url.path.rstrip('/')}"


def _positive_id(value):
    return type(value) is int and value > 0


def _text(value):
    # The connector normally returns plain text. Discard markup and signed URLs
    # even when they appear inside an instructor's description or feedback.
    value = re.sub(r"<[a-z!/][^>]*>", "", unescape(value), flags=re.I)

    def clean_url(match):
        address = match.group()
        try:
            parts = urlsplit(address)
            if parts.query or parts.username or parts.fragment or "token" in parts.path.lower():
                return "[link]"
        except ValueError:
            return "[link]"
        return address

    value = re.sub(r"https?://[^\s<>]+", clean_url, value, flags=re.I)
    value = re.sub(r"\b(?:wstoken|token|sesskey|authtoken|MoodleSession)=[^\s&<>\"']+", "[redacted]", value, flags=re.I)
    return "".join(c if c.isprintable() or c == "\n" else " " for c in value).strip()


def _title(value):
    return " ".join(_text(value).split()) if isinstance(value, str) else ""


def _fields(row, names):
    result = {}
    for key in names.split():
        if key in row:
            value = row[key]
            if isinstance(value, str):
                result[key] = _text(value)
            elif value is None or isinstance(value, (int, float, bool)):
                result[key] = value
    return result


def _same_site_path(site, url):
    if not isinstance(url, str) or not url:
        return None
    try:
        link = urlsplit(urljoin(site + "/", url))
        base = urlsplit(site)
        if (link.scheme, link.netloc.lower()) != (base.scheme, base.netloc.lower()):
            return None
        prefix = base.path.rstrip("/") + "/"
        if link.path.startswith(prefix):
            return link.path[len(prefix):], parse_qs(link.query)
    except ValueError:
        pass
    return None


def _activity_ref(site, url):
    parts = _same_site_path(site, url)
    if parts:
        module = re.fullmatch(r"mod/([a-z][a-z0-9_]*)/view\.php", parts[0])
        ids = parts[1].get("id", [])
        if module and len(ids) == 1 and re.fullmatch(r"[1-9]\d{0,15}", ids[0]):
            return module[1], int(ids[0])
    return None


def _files(site, rows):
    files = []
    for row in rows:
        entry = _fields(row, "name size")
        parts = _same_site_path(site, row.get("url"))
        if parts:
            path = unquote(parts[0])
            if (re.fullmatch(r"(?:webservice/)?pluginfile\.php/\d+/[^?#]+", path) and path.isprintable()
                    and "\\" not in path and ".." not in path.split("/")):
                entry["url"] = site + "/" + parts[0]
        files.append(entry)
    return files


def _date(value):
    if isinstance(value, str):
        try:
            instant = datetime.fromisoformat(value)
            if instant.tzinfo is not None:
                return instant.astimezone(timezone.utc).isoformat()
        except (ValueError, OverflowError):
            pass
    return None


def _rows(value):
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError("Unexpected list response from Moodle.")
    return value


class Reader:
    def __init__(self, client, site):
        self.client = client
        self.site = site

    def call(self, name, **args):
        return self.client.call("moodle_" + name, {"site": self.site, **args})

    def optional(self, name, warnings, *, object_result=False, **args):
        try:
            value = self.call(name, **args)
        except MoodleLoginRequired:
            raise
        except MoodleToolError:
            warnings.append(f"Could not read {name.replace('_', ' ')}.")
            return None
        try:
            if not object_result:
                return _rows(value)
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
        warnings.append(f"Unexpected response for {name.replace('_', ' ')}.")
        return None


class Course:
    def __init__(self, reader, row, browser):
        self.reader = reader
        self.id = row["id"]
        self.browser = browser
        self.name = _title(row.get("name")) or f"Course {self.id}"
        self.shortname = _title(row.get("shortname")) or self.name
        self.items = {}
        self.reports = {"enrollment": _fields(row, "progress_percent completed last_access start end")}
        self.warnings = []

    def read(self, name):
        return self.reader.optional(name, self.warnings, courseid=self.id)

    def item(self, row, module):
        cmid = row.get("cmid")
        if not _positive_id(cmid):
            self.warnings.append("Skipped an activity with no Moodle course-module ID.")
            return None
        title = _title(row.get("name"))
        item = self.items.get(cmid)
        if item is None:
            if not title:
                self.warnings.append("Skipped an activity with no visible name.")
                return None
            item = self.items[cmid] = {"key": f"cm:{cmid}", "title": title, "kind": "resource", "details": {}}
        if module in ("assign", "quiz"):
            item["kind"] = "assignment"
        if isinstance(module, str) and re.fullmatch(r"[a-z][a-z0-9_]*", module):
            item["details"]["type"] = module
            if module != "label" and (row.get("url") or module in ("assign", "quiz", "page", "forum", "resource", "folder", "url", "book")):
                item["url"] = f"{self.reader.site}/mod/{module}/view.php?id={cmid}"
        return item

    def contents(self):
        sections = self.read("course_contents")
        if sections is None:
            return
        self.reports["sections"] = [_fields(s, "section summary") for s in sections]
        for section in sections:
            for activity in _rows(section.get("activities", [])):
                module = activity.get("type")
                item = self.item(activity, module)
                if not item:
                    continue
                details = item["details"]
                details.update(_fields(activity, "description completed visible"))
                details.update(_fields(section, "section"))
                if module != "assign" and isinstance(activity.get("files"), list):
                    details["files"] = _files(self.reader.site, _rows(activity["files"]))
                if isinstance(activity.get("dates"), list):
                    dates = [_fields(d, "label at") for d in _rows(activity["dates"])]
                    details["dates"] = dates
                    if module in ("assign", "quiz"):
                        deadlines = {_date(d.get("at")) for d in dates
                                     if _title(d.get("label")).rstrip(":").casefold() in ("due", "closes", "deadline")}
                        deadlines.discard(None)
                        if len(deadlines) == 1:
                            item["due"] = deadlines.pop()

    def assessments(self, module, tool):
        rows = self.read(tool)
        for row in rows or []:
            item = self.item(row, module)
            if not item:
                continue
            details = item["details"]
            details.update(_fields(row, "section description instructions opens cutoff max_grade best_grade "
                                   "grade due_text closes_text submission_status attempts_allowed time_limit_seconds "
                                   "accepts_files accepts_online_text max_files uses_drafts submission_statement"))
            field = "due" if module == "assign" else "closes"
            date = _date(row.get(field))
            if date or (field in row and row[field] is None and not (row.get("due_text") or row.get("closes_text"))):
                item["due"] = date
            if isinstance(row.get("files"), list):
                details["files"] = _files(self.reader.site, _rows(row["files"]))
            if "submission_status" in row:
                status = _title(row["submission_status"]).casefold()
                details["submitted"] = {"submitted for grading": True, "submitted": True, "draft": False,
                                        "draft (not submitted)": False, "no submission": False}.get(status)
            if module == "assign" and not self.browser and _positive_id(row.get("assignid")):
                status = self.reader.optional("assignment_status", self.warnings, object_result=True, assignid=row["assignid"])
                if status:
                    details.update(_fields(status, "submitted submission_status grading_status last_modified "
                                                 "can_edit online_text grade graded_at feedback"))
                    if isinstance(status.get("files"), list):
                        details["submission_files"] = _files(self.reader.site, _rows(status["files"]))
            if "attempts" in row and row["attempts"] is None:
                details["attempts"] = None
            elif isinstance(row.get("attempts"), list):
                details["attempts"] = [_fields(a, "number state started finished raw_score max_raw_score") for a in _rows(row["attempts"])]

    def grades(self):
        rows = self.read("course_grades")
        if rows is None:
            return
        self.reports["grades"] = []
        for row in rows:
            grade = _fields(row, "name type cmid grade min max range percent weight feedback graded_at")
            self.reports["grades"].append(grade)
            item = self.items.get(row.get("cmid"))
            if item:
                item["details"]["grade_report"] = grade
                if grade.get("grade") is not None:
                    item["details"]["grade"] = grade["grade"]

    def pages_and_news(self):
        for row in self.read("course_pages") or []:
            item = self.item(row, "page")
            if item:
                item["details"].update(_fields(row, "intro content"))
        forums = self.read("forums")
        if forums is None:
            return
        announcements = []
        complete = True
        for row in forums:
            item = self.item(row, "forum")
            if item:
                item["details"].update(_fields(row, "description discussions"))
            if row.get("type") != "news" or not _positive_id(row.get("forumid")):
                continue
            for page in range(20):
                batch = self.reader.optional("forum_discussions", self.warnings, forumid=row["forumid"], page=page)
                if batch is None:
                    complete = False
                    break
                announcements.extend(_fields(post, "discussionid subject message last_post") for post in batch)
                if len(batch) < 25:
                    break
            else:
                self.warnings.append("Announcement history reached 500 discussions in a forum.")
        if complete:
            self.reports["announcements"] = announcements

    def calendar(self, rows, report):
        events = []
        candidates = {}
        for row in rows:
            record = _fields(row, "name type action overdue due")
            ref = _activity_ref(self.reader.site, row.get("url"))
            if ref:
                module, cmid = ref
                record["url"] = f"{self.reader.site}/mod/{module}/view.php?id={cmid}"
                date = _date(row.get("due"))
                # An action's timeline date can also be the opening of a quiz.
                if date and re.search(r"\b(?:is due|due|closes|deadline)\s*$", _title(row.get("name")), re.I):
                    candidates.setdefault(cmid, []).append((date, module, row))
            if record not in events:
                events.append(record)
        self.reports[report] = events
        for cmid, entries in candidates.items():
            if len({e[0] for e in entries}) != 1:
                continue
            date, module, row = entries[0]
            item = self.items.get(cmid) or self.item({"cmid": cmid, "name": row.get("name")}, module)
            if item and "due" not in item:
                item["due"] = date
                item["kind"] = "assignment"

    def snapshot(self):
        return {"id": self.id, "name": self.name, "shortname": self.shortname, "items": list(self.items.values()),
                "reports": self.reports, "warnings": list(dict.fromkeys(self.warnings))}


def enrollment_end(enrollment):
    """Read the course end date, ignoring Moodle's zero timestamp for an unset date."""
    start = _date(enrollment.get("start"))
    end = _date(enrollment.get("end"))
    if not end or (start and end < start):
        return None
    instant = datetime.fromisoformat(end)
    return None if instant.timestamp() == 0 else instant


def _cacheable(info, enrollment, account, now):
    if not info or not info["enrolled"] or info["warnings"]:
        return False
    # Older catalogs recorded global report failures only in the sync record.
    if not info.get("full_read_complete", not account["warnings"]):
        return False
    last_seen = datetime.fromisoformat(info["last_seen"])
    if not now - timedelta(days=7) < last_seen <= now:
        return False
    if enrollment.get("completed") is True:
        return True
    end = enrollment_end(enrollment)
    return end is not None and end < now - timedelta(days=30)


def fetch(client, site, *, previous=None):
    """Collect a snapshot. Login and transport failures abort the entire refresh."""
    reader = Reader(client, canonical_site(site))
    identity = reader.call("whoami")
    if not isinstance(identity, dict) or not _positive_id(identity.get("userid")):
        raise ValueError("Moodle did not identify the signed-in account. Sign in again.")
    browser = identity.get("mode") == "browser_session"
    mode = "browser_session" if browser else "mobile_api"
    account = (previous or {}).get("moodle")
    check_account(account, reader.site, identity["userid"])
    known = {}
    if account and account.get("mode") == mode:
        known = {c["moodle"]["id"]: c["moodle"] for c in previous["courses"] if "moodle" in c}
    courses = {}
    cached = {}
    now = datetime.now(timezone.utc)
    for row in _rows(reader.call("list_courses")):
        if not _positive_id(row.get("id")) or row["id"] in courses:
            raise ValueError("The Moodle enrollment list contains an invalid or duplicate course ID.")
        course = courses[row["id"]] = Course(reader, row, browser)
        info = known.get(course.id)
        if _cacheable(info, course.reports["enrollment"], account, now):
            cached[course.id] = info["last_seen"]

    warnings = []
    refresh = {key: course for key, course in courses.items() if key not in cached}
    if refresh:
        overall = reader.optional("grades_overview", warnings)
        for grade in overall or []:
            course = refresh.get(grade.get("courseid"))
            if course:
                course.reports["grade_overview"] = _fields(grade, "grade rank")

        # v1.2.1 provides a 50-event window, without a pagination cursor.
        upcoming = reader.optional("deadlines", warnings, days=365, past_days=0)
        past = reader.optional("deadlines", warnings, days=1, past_days=365)
        if any(window is not None and len(window) >= 50 for window in (upcoming, past)):
            warnings.append("Moodle returned the connector limit of 50 calendar events in a window; other dates may exist.")
        for course in refresh.values():
            course.contents()
            course.assessments("assign", "assignments")
            course.assessments("quiz", "quizzes")
            course.grades()
            if not browser:
                course.pages_and_news()
            for rows, report in ((upcoming, "calendar_upcoming"), (past, "calendar_past")):
                if rows is not None:
                    course.calendar([r for r in rows if r.get("courseid") == course.id], report)
    # Each tool independently resolves the signed-in account. Check even an empty
    # enrollment response, since it can mark existing courses as past enrollments.
    final = reader.call("whoami")
    if (not isinstance(final, dict) or not _positive_id(final.get("userid")) or final["userid"] != identity["userid"]
            or (final.get("mode") == "browser_session") != browser):
        raise ValueError("The signed-in Moodle account changed during sync. Run the sync again.")
    results = []
    for course in courses.values():
        entry = course.snapshot()
        if course.id in cached:
            entry["cached_from"] = cached[course.id]
        results.append(entry)
    return {"site": reader.site, "user_id": identity["userid"], "mode": mode,
            "courses": results, "warnings": list(dict.fromkeys(warnings))}
