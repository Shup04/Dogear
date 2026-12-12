"""Review suggested citations without automatically changing the reference graph."""

from collections import Counter, defaultdict
from dataclasses import asdict
import json
from pathlib import Path

from .matching import matches, remark
from .materials import collect
from .records import add_link
from .views import select_course, select_item
from .workspace import edit_catalog, read_catalog


def commands(group):
    cli = group.add_parser("connections", help="find and review related passages in course materials")
    cli.add_argument("item", nargs="?", help="focus on one item by title or ID")
    cli.add_argument("--course", help="search a course or disambiguate an item title")
    cli.add_argument("--include-course", action="append", default=[], help="also look in this course (repeatable)")
    cli.add_argument("--limit", type=int, default=5, help="maximum results in the shortlist (default: 5)")
    cli.add_argument("--all", action="store_true", help="include weaker matches and additional passages")
    cli.add_argument("--issues", action="store_true", help="list all gaps in source coverage")
    cli.add_argument("--json", action="store_true")
    cli.add_argument("--no-cache", action="store_true", help="do not read or write the extracted text cache")
    action = cli.add_mutually_exclusive_group()
    action.add_argument("--remarks", action="store_true", help="review possible lecture cues, including unmatched ones")
    action.add_argument("--search", metavar="TEXT", help="look for a phrase in all passages, ignoring match scores")
    action.add_argument("--save", metavar="CODE", help="save one citation as a regular Dogear link")
    action.add_argument("--dismiss", metavar="CODE", help="hide one suggestion until its evidence changes")
    action.add_argument("--restore", metavar="CODE", help="restore a dismissed suggestion")


def _scope(data, args):
    course = select_course(data, args.course) if args.course else None
    available = [item for item in data["items"]
                 if item.get("moodle", {}).get("details", {}).get("visible") is not False]
    focus = None
    if args.item:
        candidates = [item for item in available if not course or item["course"] == course["id"]]
        focus = select_item({"items": candidates}, args.item)
        course = select_course(data, focus["course"])
    if not course:
        raise ValueError("Give an item title or ID, or use --course COURSE.")
    courses = {course["id"]: course}
    for name in args.include_course:
        extra = select_course(data, name)
        courses[extra["id"]] = extra
    items = {item["id"]: item for item in available if item["course"] in courses}
    return courses, items, focus


def _locator(side):
    location = side.location
    if side.path:
        location = f"{Path(side.path).name} · {location}"
    return location


def _citation(source, target, items):
    # In the reverse direction, several remarks can all point at the same
    # title or page. Keep them individually reviewable.
    location = _locator(target)
    if remark(source, items[source.item]):
        location += f" · from {_locator(source)}"
    return location


def _review(root, data, match, items, args, *, check=None):
    """Recompute the evidence before saving, and guard against concurrent catalog edits."""
    with edit_catalog(root) as (current, _):
        if data != current:
            raise ValueError("The catalog changed during the scan. Review the connections again.")
        if check:
            check()
        dismissed = set(current.get("dismissed_connections", []))
        code = match.code
        if args.save:
            at = _citation(match.source, match.target, items)
            link = add_link(current, match.source.item, match.target.item, at)
            link["evidence"] = {"source": asdict(match.source), "target": asdict(match.target),
                                "reason": match.reason}
            dismissed.discard(code)
            action = "Saved"
        elif args.dismiss:
            dismissed.add(code)
            action = "Dismissed"
        else:
            if code not in dismissed:
                raise ValueError("This suggestion has not been dismissed.")
            dismissed.remove(code)
            action = "Restored"
        if dismissed:
            current["dismissed_connections"] = sorted(dismissed)
        else:
            current.pop("dismissed_connections", None)
    return {"action": action, "code": code}


def _rank(match):
    return (match.possible, -match.score, match.source.item, match.target.item,
            match.source.location, match.target.location, match.source.text, match.target.text)


def _suggestions(root, data, rows, items, primary, focus, args, cite):
    decision = args.save or args.dismiss or args.restore
    hidden = set(data.get("dismissed_connections", []))
    saved = defaultdict(set)
    for link in data["links"]:
        saved[link["source"], link["target"]].add(link["locator"])
    best = {}
    counts = Counter()
    moments = defaultdict(set)
    for match in matches(rows, items, primary, focus):
        if decision:
            if match.code == decision:
                return _review(root, data, match, items, args)
            continue
        a, b = match.source, match.target
        pair = (a.item, b.item)
        reverse = (b.item, a.item)
        if ((pair in saved and _citation(a, b, items) in saved[pair])
                or (reverse in saved and _citation(b, a, items) in saved[reverse])):
            continue
        if hidden and not args.all and match.code in hidden:
            continue
        if match.cue:
            moments[pair].update(row for row in (a, b) if remark(row, items[row.item]))
        # One row per related item by default. A focused deep dive keeps
        # separate destinations and distinct lecture moments on either side.
        key = pair
        if args.all and focus:
            key += (b, a if match.cue and remark(a, items[a.item]) else None)
        counts[pair] += 1
        if key not in best or _rank(match) < _rank(best[key]):
            best[key] = match
    if decision:
        raise ValueError("No current suggestion with that code. Check the selected courses and review again.")
    ranked = sorted(best.values(), key=_rank)
    strong = sum(not match.possible for match in ranked)
    selected = ranked if args.all else ranked[:min(strong, args.limit)]
    results = []
    for match in selected:
        a, b = match.source, match.target
        results.append({
            "code": match.code, "source": cite(a), "target": cite(b), "reason": match.reason,
            "possible": match.possible, "remark": match.cue, "dismissed": match.code in hidden,
            "evidence_count": counts[a.item, b.item], "remarks": len(moments[a.item, b.item]),
        })
    return {"connections": results, "more": len(ranked) - len(results), "possible": len(ranked) - strong}


def report(root, args):
    if args.limit < 1:
        raise ValueError("Choose a positive result limit.")
    if args.search is not None and not args.search.strip():
        raise ValueError("Supply a nonempty search phrase.")
    data = read_catalog(root)
    courses, items, focus = _scope(data, args)
    if focus and (args.remarks or args.search):
        items = {focus["id"]: focus}
    rows, coverage = collect(root, courses, items.values(), cache=not args.no_cache)
    titles = {row.item: row.text for row in rows if row.location == "title"}

    def cite(row):
        item = items[row.item]
        return {**asdict(row), "title": titles[row.item], "course": courses[item["course"]]["path"],
                "kind": item["kind"]}

    for issue in coverage["issues"]:
        issue["title"] = items[issue["item"]]["title"]
    if args.remarks or args.search:
        query = " ".join((args.search or "").casefold().split())
        found = [row for row in rows if (remark(row, items[row.item]) if args.remarks
                                         else query in row.text.casefold())]
        selected = found if args.all else found[:args.limit]
        result = {"passages": [cite(row) for row in selected], "more": len(found) - len(selected)}
    else:
        result = _suggestions(root, data, rows, items, next(iter(courses)), focus and focus["id"], args, cite)
    return {**result, "coverage": coverage}


def _display(side):
    at = side["location"]
    if side["path"]:
        at = f"{side['path']} · {at}"
    else:
        at = f"{side['course']} · {at}"
    print(f"  {side['title']} · {at}")
    if side["location"] != "title":
        print(f"    {side['text']}")


def run(root, args):
    result = report(root, args)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return
    if "action" in result:
        print(f"{result['action']} {result['code']}")
        return
    coverage = result["coverage"]
    issues = coverage["issues"]
    print(f"Read text from {coverage['with_text']}/{coverage['items']} items · "
          f"{coverage['files']} files · {coverage['passages']} passages")
    if issues:
        print(f"{len(issues)} coverage issues" + ("" if args.issues else " · use --issues for details"))
        for issue in issues:
            if args.issues or issue["item"] == args.item or issue["title"] == args.item:
                print(f"  {issue['path'] or issue['title']} · {issue['reason']}")
    for match in result.get("connections", []):
        flags = [match["reason"]]
        if match["remark"]:
            flags.append("possible lecture remark")
        if match["remarks"] > int(match["remark"]) and not args.all:
            flags.append(f"{match['remarks']} possible remarks in this pair · use --all to inspect")
        if match["possible"]:
            flags.append("weaker evidence")
        if match["dismissed"]:
            flags.append("dismissed")
        print(f"\n[{match['code']}] " + " · ".join(flags))
        _display(match["source"])
        _display(match["target"])
    for row in result.get("passages", []):
        _display(row)
    if not result.get("connections") and not result.get("passages"):
        print("Only weaker matches found." if result["more"] else "No matches found in the readable material.")
    if result["more"]:
        possible = result.get("possible", 0)
        detail = f" ({possible} weaker)" if possible else ""
        print(f"\n{result['more']} more results{detail} · use --all to expand")
    if result.get("connections") and not args.all:
        print("Use --all for additional evidence, --save CODE to keep a citation or --dismiss CODE to hide it.")
