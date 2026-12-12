"""Local course labels and timeline groups, independent of Moodle sync and folder names."""

from datetime import datetime, timezone
import re

from .moodle_fetch import _date, enrollment_end
from .records import COURSE_PERIODS
from .workspace import edit_catalog


_PREFIX = re.compile(r"^([A-Z]{2,12}[ _-]?\d{3,5}(?:[_-][A-Z]{0,3}\d{1,3})?)\s*[-–—:]\s+", re.I)
_SEASON = re.compile(r"\s+\(((?:Winter|Spring|Summer|Autumn|Fall) \d{4})\)$", re.I)


def _title(course):
    """Keep the official title while separating a redundant code and semester for display."""
    source = course.get("moodle")
    if not source:
        return course["code"], course["term"]
    name = source["name"].strip()
    prefix = _PREFIX.match(name)
    if prefix:
        code = re.sub(r"[\s_-]", "", source["shortname"]).casefold()
        if code.startswith(re.sub(r"[\s_-]", "", prefix[1]).casefold()):
            name = name[prefix.end():].strip()
    term = _SEASON.search(name)
    if term:
        name = name[:term.start()].strip()
    return name or course["code"], term[1] if term else ""


def _schedule(course, now):
    info = course.get("moodle", {})
    enrollment = info.get("reports", {}).get("enrollment", {})
    start = _date(enrollment.get("start"))
    start = datetime.fromisoformat(start) if start else None
    if start and start.timestamp() == 0:
        start = None
    end = enrollment_end(enrollment)
    if info.get("enrolled") is False or enrollment.get("completed") is True or (end and end <= now):
        period = "past"
    elif start and start > now:
        period = "upcoming"
    elif start and end:
        period = "current"
    else:
        # Open-ended hubs and local projects have no reliable semester.
        period = "unknown"
    return period, start.isoformat() if start else None, end.isoformat() if end else None


def describe(course, now=None):
    """Expose only course information used by the workspace, including reset defaults."""
    title, semester = _title(course)
    period, start, end = _schedule(course, now or datetime.now(timezone.utc))
    alias = course.get("alias", "")
    override = course.get("period_override", "")
    return {
        **{key: course[key] for key in ("id", "code", "term", "path")},
        "name": course.get("moodle", {}).get("name", course["code"]),
        "alias": alias, "label": alias or title, "automatic_label": title,
        "period_override": override, "period": override or period, "automatic_period": period,
        "semester": semester, "start": start, "end": end,
    }


def update(root, course_id, alias, period):
    """Save personal presentation only. Empty values resume the automatic labels."""
    if not isinstance(alias, str) or not alias.isprintable() or len(alias) > 120:
        raise ValueError("Use a single line of up to 120 characters for the course name.")
    if period != "" and period not in COURSE_PERIODS:
        raise ValueError("Choose a valid course period.")
    with edit_catalog(root) as (data, _):
        course = next((c for c in data["courses"] if c["id"] == course_id), None)
        if course is None:
            raise ValueError("Course not found. Refresh the workspace.")
        for key, value in (("alias", alias.strip()), ("period_override", period)):
            if value:
                course[key] = value
            else:
                course.pop(key, None)
        return describe(course)
