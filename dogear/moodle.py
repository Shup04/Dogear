"""Connect Dogear's local catalog to a student's Moodle enrollment."""

from contextlib import suppress
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from . import moodle_setup
from .moodle_client import MoodleClient, MoodleLoginRequired, MoodleToolError
from .moodle_fetch import canonical_site, fetch
from .moodle_merge import merge_snapshot
from .views import select_course
from .workspace import edit_catalog, ensure_course_dirs, init_workspace, read_catalog


TRU = "https://moodle.tru.ca"


def commands(group):
    parser = group.add_parser("moodle", help="sync and read your real Moodle courses")
    actions = parser.add_subparsers(dest="moodle_action", required=True)
    actions.add_parser("setup", help="install the pinned connector and its sign-in browser")
    login = actions.add_parser("login", help="sign in directly in the Moodle browser window")
    sync = actions.add_parser("sync", help="refresh the private workspace from Moodle")
    for action in (login, sync):
        action.add_argument("--site", default=TRU, help="Moodle site URL (default: TRU)")
    sync.add_argument("--files", action="store_true", help="also download discoverable course attachments")
    status = actions.add_parser("status", help="show the last sync and any unavailable sources")
    grades = actions.add_parser("grades", help="show the last published grades Dogear could read")
    grades.add_argument("--course", help="course code, term/code or ID")
    reports = actions.add_parser("report", help="print all saved Moodle reports for a course as JSON")
    reports.add_argument("course", help="course code, term/code or ID")
    for action in (status, grades):
        action.add_argument("--json", action="store_true")


def sign_in(client, site):
    if not sys.stdin.isatty():
        raise ValueError("Sign in from a terminal with 'moodle login', then run 'moodle sync'.")
    client.call("moodle_browser_open", {"url": site})
    try:
        print(f"Use the Log in button at {site} in the new Chromium window. Complete school sign-in and return to Moodle.")
        while True:
            try:
                input("When your Moodle dashboard is visible, press Enter here: ")
            except EOFError:
                raise ValueError("Sign-in ended before the session was saved.") from None
            try:
                client.call("moodle_browser_sync_login", {})
                identity = client.call("moodle_whoami", {"site": site})
            except MoodleLoginRequired:
                print("Moodle is still asking for sign-in. Finish in the browser window.")
                continue
            if not isinstance(identity, dict) or type(identity.get("userid")) is not int or identity["userid"] <= 0:
                raise ValueError("The connector could not identify the student on this Moodle dashboard.")
            print("Moodle sign-in saved for future syncs.")
            return
    finally:
        with suppress(MoodleToolError):
            client.call("moodle_browser_close", {})


def sync(root, client, site, *, files=False):
    init_workspace(root)
    started_at = datetime.now(timezone.utc).isoformat()
    print(f"Reading enrolled courses from {site}…", flush=True)
    try:
        snapshot = fetch(client, site)
    except MoodleLoginRequired:
        sign_in(client, site)
        started_at = datetime.now(timezone.utc).isoformat()
        snapshot = fetch(client, site)
    with edit_catalog(root) as (data, _):
        totals = merge_snapshot(data, snapshot, started_at=started_at)
        for course in data["courses"]:
            if course.get("moodle", {}).get("enrolled"):
                ensure_course_dirs(root, course)
    print(f"Synced {totals['courses']} courses and {totals['items']} activities "
          f"({totals['new_courses']} new courses, {totals['new_items']} new activities).")
    if snapshot["warnings"] or any(c["warnings"] for c in snapshot["courses"]):
        print("Some reports were incomplete. Use 'moodle status' for details.")
    if files:
        advertised = {(course["id"], item["key"], file["url"]) for course in snapshot["courses"]
                      for item in course["items"] for file in item["details"].get("files", []) if file.get("url")}
        if advertised:
            from .moodle_files import download_files
            saved, skipped = download_files(client, root, site, snapshot["user_id"], advertised=advertised)
            print(f"Saved {saved} new attachment copies. Already cached or unavailable: {skipped}.")
        else:
            print("Moodle supplied no direct attachment URLs in this sync. Use 'show' for activity links.")


def reports(data, args):
    info = data.get("moodle")
    if not info:
        raise ValueError("This workspace has no Moodle sync yet. Run 'moodle sync'.")
    courses = [c for c in data["courses"] if "moodle" in c]
    if args.moodle_action == "status":
        coverage = [{"course": c["code"], "enrolled": c["moodle"]["enrolled"],
                     "warnings": c["moodle"]["warnings"]} for c in courses]
        if args.json:
            print(json.dumps({**info, "courses": coverage}, ensure_ascii=False))
            return
        print(f"{info['site']} · {info.get('mode', 'unknown')} · last sync {info['last_sync']}")
        for warning in info["warnings"]:
            print(warning)
        for course in coverage:
            state = "enrolled" if course["enrolled"] else "previously enrolled"
            print(f"{course['course']} · {state}")
            for warning in course["warnings"]:
                print(f"  {warning}")
        return
    if args.course:
        course = select_course(data, args.course)
        if "moodle" not in course:
            raise ValueError("This course has no Moodle reports.")
        courses = [course]
    if args.moodle_action == "report":
        print(json.dumps(courses[0]["moodle"], ensure_ascii=False, indent=2))
        return
    rows = []
    for course in courses:
        source = course["moodle"]
        saved = source["reports"]
        rows.append({"course": course["code"], "overview": saved.get("grade_overview"),
                     "grades": saved.get("grades"), "as_of": source["reports_at"].get("grades")})
    if args.json:
        print(json.dumps(rows, ensure_ascii=False))
        return
    if not rows:
        print("No synced course grades yet.")
    for row in rows:
        total = (row["overview"] or {}).get("grade")
        print(f"{row['course']} · {total if total is not None else 'no published total'}")
        if row["grades"] is None:
            print("  Grade report unavailable.")
        elif not row["grades"]:
            print("  No grade items visible.")
        else:
            print(f"  Grade report from {row['as_of']}")
            for entry in row["grades"]:
                grade = entry.get("grade")
                print(f"  {entry.get('name') or 'Grade item'} · {grade if grade is not None else '—'}")


def run(root, args):
    if args.moodle_action == "setup":
        moodle_setup.setup()
    elif args.moodle_action in ("login", "sync"):
        site = canonical_site(args.site)
        auth_home = Path(os.environ.get("MOODLE_MCP_HOME") or "~/.config/moodle-mcp").expanduser().resolve()
        if auth_home.is_relative_to(root.resolve()):
            raise ValueError("Choose a MOODLE_MCP_HOME outside your school workspace for sign-in data.")
        with MoodleClient(moodle_setup.executable()) as client:
            if args.moodle_action == "login":
                sign_in(client, site)
            else:
                sync(root, client, site, files=args.files)
    else:
        try:
            data = read_catalog(root)
        except FileNotFoundError:
            raise ValueError("This workspace has no Moodle sync yet. Run 'moodle sync'.") from None
        reports(data, args)
