"""Command-line interface for the local workspace."""

import argparse
from datetime import datetime
from html import escape
import json
import os
from pathlib import Path
import subprocess
import sys

from . import connections, moodle, records
from .agenda import agenda, waybar
from .imports import import_file
from .views import describe, item_context, select_course, select_item
from .workspace import edit_catalog, ensure_course_dirs, init_workspace, read_catalog


def parser():
    cli = argparse.ArgumentParser(prog="dogear", description="A local school planner.")
    cli.add_argument("--workspace", type=Path, default=os.environ.get("DOGEAR_WORKSPACE", "~/Documents/Dogear"),
                     help="school directory (default: DOGEAR_WORKSPACE or ~/Documents/Dogear)")
    commands = cli.add_subparsers(dest="command", required=True)
    moodle.commands(commands)
    connections.commands(commands)
    app = commands.add_parser("web", help="open your local workspace (default with no command)")
    app.add_argument("--port", type=int, default=7842, help="local port, or 0 for any free port")
    app.add_argument("--no-open", action="store_true", help="print the address without opening a browser")
    app.add_argument("--local-ai", type=int, metavar="PORT",
                     help="enable a local chat completions server on this loopback port for Ask")
    app.add_argument("--ai-model", default="local", metavar="NAME",
                     help="model name for the optional local chat server")
    commands.add_parser("init", help="create or reopen your private workspace")
    course = commands.add_parser("course", help="add a course and create its folders")
    course.add_argument("term")
    course.add_argument("code")

    add = commands.add_parser("add", help="add an assignment, resource or note")
    add.add_argument("course", help="course code, term/code, or ID")
    add.add_argument("kind", choices=records.FOLDERS)
    add.add_argument("title")
    add.add_argument("--file", type=Path, help="file to import or register in its course folder")
    add.add_argument("--due", help="assignment deadline with UTC offset, e.g. 2027-01-15T17:00-08:00")
    attach = commands.add_parser("attach", help="set the working file or source for an existing item")
    attach.add_argument("item", help="item title or ID")
    attach.add_argument("file", type=Path)

    for name, help_text in (("link", "reference another item"), ("unlink", "remove a reference")):
        link = commands.add_parser(name, help=help_text)
        link.add_argument("source", help="item title or ID")
        link.add_argument("target", help="item being referenced")
        link.add_argument("--at", metavar="LOCATION", help="page, slide, time or heading within the target")

    status = commands.add_parser("status", help="update personal progress on an assignment")
    status.add_argument("item")
    status.add_argument("value", choices=records.STATUSES)
    due = commands.add_parser("due", help="change a deadline or clear it")
    due.add_argument("item")
    due.add_argument("value", help="date and time with UTC offset, or 'clear'")

    listing = commands.add_parser("list", help="list courses and items with their IDs")
    listing.add_argument("--course", help="limit to one course")
    show = commands.add_parser("show", help="show an item, its sources and backlinks")
    show.add_argument("item", help="item title or ID")
    deadlines = commands.add_parser("agenda", help="list upcoming and overdue open assignments")
    for command in (listing, show, deadlines):
        command.add_argument("--json", action="store_true", help="print machine-readable JSON")
    bar = commands.add_parser("waybar", help="print the agenda as one Waybar JSON record")
    bar.add_argument("--week", action="store_true", help="show overdue work and the next seven calendar days")
    widget = commands.add_parser("widget", help="print the weekly desktop widget as plain-text JSON")
    widget.add_argument("--panel-data", action="store_true", help="include rows and actions for the native dropdown")
    launch = commands.add_parser("open", help="open the archive or an assignment in Files, Kitty, or Moodle")
    launch.add_argument("target", choices=("archive", "folder", "terminal", "moodle"))
    launch.add_argument("item", nargs="?", help="assignment ID (omit for the archive with terminal or archive)")
    commands.add_parser("panel", help="open the weekly agenda window")
    for command in (deadlines, bar):
        command.add_argument("--upcoming", action="store_true", help="hide past deadlines")
    commands.add_parser("graph", help="export the course, item and reference graph as JSON")
    return cli


def emit(value):
    print(json.dumps(value, ensure_ascii=False))


def list_items(data, args):
    courses = [select_course(data, args.course)] if args.course else data["courses"]
    course_ids = {course["id"] for course in courses}
    items = [item for item in data["items"] if item["course"] in course_ids]
    if args.json:
        emit({"courses": courses, "items": items})
        return
    if not courses:
        print("No courses yet. Use 'course TERM CODE' to add one.")
    for course in courses:
        label = course["alias"] + " · " if course.get("alias") else ""
        print(f"{label}{course['path']}  [{course['id']}]")
        for item in items:
            if item["course"] == course["id"]:
                print(f"  {item['kind']} · {item['title']}  [{item['id']}]")


def display(data, args):
    if args.command == "list":
        list_items(data, args)
    elif args.command == "show":
        context = item_context(data, select_item(data, args.item))
        if "moodle" in context["item"]:
            from .archive import archive_item
            saved = archive_item(args.workspace.expanduser(), context["item"])
            if saved:
                context["archive"] = {
                    "status": saved["status"],
                    "files": [{"path": f["path"], "role": f["role"]} for f in saved["files"]],
                    "revisions": saved.get("revisions", []),
                    "issues": saved.get("issues", []),
                }
        if args.json:
            emit(context)
        else:
            print(describe(context))
    elif args.command == "widget" or (args.command == "waybar" and args.week):
        from .brief import panel_data, weekly_brief, weekly_waybar
        include_overdue = args.command == "widget" or not args.upcoming
        brief = weekly_brief(data, args.workspace.expanduser(), include_overdue=include_overdue)
        record = weekly_waybar(brief, markup=args.command == "waybar")
        if args.command == "widget" and args.panel_data:
            record["agenda"] = panel_data(brief)
        emit(record)
    elif args.command == "waybar":
        emit(waybar(data, upcoming=args.upcoming))
    elif args.command == "graph":
        emit(data)
    else:
        rows = agenda(data, from_time=datetime.now().astimezone() if args.upcoming else None)
        if args.json:
            emit(rows)
        elif not rows:
            print("No upcoming deadlines." if args.upcoming else "No open assignments with a due date.")
        else:
            for row in rows:
                local_due = datetime.fromisoformat(row["due"]).astimezone()
                print(f"{local_due:%Y-%m-%d %H:%M %Z} · {row['course']} · {row['title']}")


def import_path(root, course, kind, file, imports):
    if file is None:
        return None
    ensure_course_dirs(root, course)
    return imports.enter_context(import_file(root, course, kind, file))


def update(root, args):
    with edit_catalog(root) as (data, imports):
        if args.command == "course":
            course = records.add_course(data, args.term, args.code)
            ensure_course_dirs(root, course)
            return course["id"]
        if args.command == "add":
            course = select_course(data, args.course)
            path = import_path(root, course, args.kind, args.file, imports)
            return records.add_item(data, course["id"], args.kind, args.title, path, args.due)["id"]
        if args.command in ("link", "unlink"):
            source = select_item(data, args.source)
            target = select_item(data, args.target)
            change = records.add_link if args.command == "link" else records.remove_link
            change(data, source["id"], target["id"], args.at)
            return f"{source['title']} → {target['title']} ({args.command})"
        item = select_item(data, args.item)
        if args.command == "attach":
            course = select_course(data, item["course"])
            path = import_path(root, course, item["kind"], args.file, imports)
            records.set_file(data, item["id"], path)
        elif args.command == "status":
            records.set_status(data, item["id"], args.value)
        else:
            records.set_due(data, item["id"], None if args.value == "clear" else args.value)
        return item["id"]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = parser().parse_args(argv or ["web"])
    root = args.workspace.expanduser()
    try:
        if args.command == "web":
            from .webapp import serve
            serve(root, args)
        elif args.command == "moodle":
            moodle.run(root, args)
        elif args.command == "connections":
            connections.run(root, args)
        elif args.command == "init":
            init_workspace(root)
            print(f"Workspace ready at {root.absolute()}")
        elif args.command == "panel":
            from .panel import show_panel
            return show_panel(root)
        elif args.command == "open":
            from .brief import action_folder, action_uri
            from .desktop import open_location
            data = read_catalog(root)
            if args.target == "moodle":
                uri = action_uri(data, root, args.target, args.item)
                return subprocess.run(["xdg-open", uri]).returncode
            folder = action_folder(data, root, args.target, args.item)
            open_location(root, folder, terminal=args.target == "terminal")
        elif args.command in ("list", "show", "agenda", "waybar", "widget", "graph"):
            display(read_catalog(root), args)
        else:
            print(update(root, args))
    except (ValueError, OSError) as error:
        if args.command in ("waybar", "widget"):
            detail = f"Cannot read the workspace: {error}"
            emit({"text": "Dogear !", "tooltip": escape(detail) if args.command == "waybar" else detail, "class": "error"})
            return 0
        print(f"dogear: {error}", file=sys.stderr)
        return 1
    return 0
