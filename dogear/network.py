"""A read-only, sparse graph of source-backed candidate links.

The server keeps compact term indexes in memory. A saved link is always an
explicit catalog edit, and both excerpts must still exist when it is made.
"""

from collections import Counter, defaultdict
from dataclasses import asdict
from hashlib import sha256
from itertools import groupby
from threading import Lock
from types import SimpleNamespace

from . import asides, connections, inline, materials, topics
from .library import _regular, _visible
from .workspace import _relative_parts, _walk, _workspace, read_catalog


def _stamp(root, course, item, path=None):
    """Check availability and detect replacements without extracting under the catalog lock."""
    if item.get("asides"):
        stamp = asides.stamp(item)
        return stamp if any(stamp) else None
    if not path:
        # An unfiled title or a Moodle activity can stand on its own.
        if not item["path"] or "moodle" in item:
            return ()
        path = item["path"]
    try:
        if path != item["path"] and path not in materials._files(root, course, item, lambda _: None):
            return None
        parts = _relative_parts(path)
        with _workspace(root) as fd, _walk(fd, parts[:-1]) as parent, _regular(parent, parts[-1]) as stream:
            return materials._stamp(stream, path)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _revisions(items, rows):
    # A title match can outlive a move to another course, or a lecture can
    # be replaced with a different recording containing the very same quote.
    versions = {}
    for key, group in groupby(rows, lambda row: row.item):
        item = items[key]
        lecture = (item["asides"], asides.stamp(item)) if item.get("asides") else None
        versions[key] = (item["course"], item["kind"], item["path"], lecture,
                         item.get("moodle", {}).get("key"), hash(tuple(group)))
    return versions


def _available_title(root, course, item):
    if item.get("asides"):
        # A leftover recording does not establish the identity of a lecture.
        return asides.describe(item)["lecture_version"] != "missing"
    return _stamp(root, course, item) is not None


def _pairs(links):
    return {frozenset((link["source"], link["target"])) for link in links}


def _edges(ranked, items, saved, dismissed):
    """Limit weak clusters without hiding the only lead into an isolated document."""
    degree = Counter()
    bridges = Counter()
    for match in ranked:
        a, b = match.source.item, match.target.item
        cross = items[a]["course"] != items[b]["course"]
        if frozenset((a, b)) in saved or match.code in dismissed:
            continue
        count = bridges if cross else degree
        high, low = max(count[a], count[b]), min(count[a], count[b])
        if cross:
            if high >= 1:
                continue
        elif high >= 3 or low >= 2 or (high >= 2 and low >= 1) or (low and match.score < .28):
            continue
        count.update((a, b))
        yield {"source": a, "target": b, "code": match.code, "reason": match.reason,
               "suggested": True, "cross": cross, "weight": round(match.score, 3)}


class Network:
    def __init__(self, root):
        self.root = root
        self._lock = Lock()
        self._cache = {}
        self._snapshot = {}, {}
        self.progress = {}

    def overview(self):
        # One worker at a time, independent of the file and editor request paths.
        with self._lock:
            try:
                return self._index()
            finally:
                self.progress = {}

    def _index(self):
        data = read_catalog(self.root)
        items = {i["id"]: i for i in data["items"] if _visible(i)}
        groups = defaultdict(list)
        for item in items.values():
            groups[item["course"]].append(item)

        new_cache, docs, revisions = {}, {}, {}
        drafts, paths = [], set()
        total = len(items)
        readable = processed = 0
        gaps, warnings = [], {}
        changed = False
        for course in data["courses"]:
            members = groups[course["id"]]
            self.progress = {"processed": processed, "total": total}
            rows, coverage = materials.collect(self.root, {course["id"]: course}, members)
            with_text = {row.item for row in rows if row.location != "title"}
            empty = [i for i in members if i["id"] not in with_text]
            gaps.extend(i["id"] for i in empty)
            missing = {i["id"] for i in empty if not _available_title(self.root, course, i)}
            if missing:
                rows = [row for row in rows if row.item not in missing]
            for issue in coverage["issues"]:
                warnings.setdefault(issue["item"], issue["reason"][:240])
            # A draft can cite an archived file in a different course. Keep
            # its path for validation without retaining the textbook in RAM.
            paths.update((row.item, row.path) for row in rows if row.path)
            drafts.extend(row for row in rows if row.path and row.path == items[row.item].get("path")
                          and row.path.casefold().endswith((".md", ".markdown", ".txt")))
            versions = _revisions(items, rows)
            revisions.update(versions)
            previous = self._cache.get(course["id"])
            if previous and previous[0] == versions:
                part = previous[1]
            else:
                part = topics.describe(items, rows)
                changed = True
            new_cache[course["id"]] = versions, part
            docs.update(part)
            readable += coverage["with_text"]
            processed += len(members)
        if changed or self._cache.keys() != new_cache.keys():
            self.progress = {"processed": total, "total": total}
            ranked = topics.infer(items, docs)
            # Readers can inspect the previous snapshot throughout a long scan.
            self._snapshot = {m.code: m for m in ranked}, revisions
            self._cache = new_cache

        matches, _ = self._snapshot
        citations = inline.references(drafts, {key: items[key] for key in revisions}, paths=paths)
        saved = _pairs(data["links"]) | _pairs(citations)
        dismissed = data.get("dismissed_connections", [])
        hidden = [matches[code] for code in dismissed if code in matches]
        return {"edges": list(_edges(matches.values(), items, saved, set(dismissed))),
                "inline": citations, "reviewed": readable, "gaps": gaps, "warnings": warnings,
                "total": total, "dismissed": [{"code": m.code, "reason": m.reason,
                 "source": m.source.item, "target": m.target.item}
                for m in hidden if frozenset((m.source.item, m.target.item)) not in saved]}

    def inspect(self, args):
        if not isinstance(args, dict) or not isinstance(args.get("code"), str):
            raise ValueError("Choose a connection to review.")
        matches, revisions = self._snapshot
        match = matches.get(args["code"])
        if not match:
            raise ValueError("This match has changed. Refresh the graph and choose a new connection.")
        data = read_catalog(self.root)
        sides = match.source, match.target
        keys = frozenset(side.item for side in sides)
        # Passage codes survive a refresh with identical excerpts. Bind an
        # open review to the original source revisions and direction too.
        context = tuple((side.item, revisions[side.item]) for side in sides)
        version = sha256(repr((context, match.reason)).encode()).hexdigest()
        stale = "The evidence changed. Refresh the graph and review the new passages."
        if "version" in args and args["version"] != version:
            raise ValueError(stale)
        items = {i["id"]: i for i in data["items"] if i["id"] in keys and _visible(i)}
        if items.keys() != keys:
            raise ValueError("A material is no longer available. Refresh the graph.")
        action = args.get("action")
        if action not in (None, "save", "dismiss", "restore"):
            raise ValueError("Unknown connection review action.")
        if action in ("save", "dismiss") and match.code in data.get("dismissed_connections", []):
            raise ValueError("This suggestion was dismissed. Restore it before reviewing again.")
        # The browser sends a code, never the quote to persist. Recheck only the
        # two documents, including their current archive paths and visibility.
        courses = {c["id"]: c for c in data["courses"]}

        def stamp(side):
            item = items[side.item]
            return _stamp(self.root, courses[item["course"]], item, side.path)

        original = tuple(map(stamp, sides))
        if None in original:
            raise ValueError(stale)
        # A saved quote must come from the original, even if the disk cache was modified.
        rows, _ = materials.collect(self.root, courses, items.values(), cache=action != "save")
        if match.source not in rows or match.target not in rows or _revisions(items, rows) != dict(context):
            raise ValueError(stale)
        if keys in _pairs(data["links"]) or inline.references(rows, items):
            raise ValueError("These materials are already linked. Refresh the graph.")

        def check():
            if original != tuple(map(stamp, sides)):
                raise ValueError(stale)

        if action:
            request = SimpleNamespace(save=action == "save", dismiss=action == "dismiss")
            return connections._review(self.root, data, match, items, request, check=check)

        check()
        titles = {row.item: row.text for row in rows if row.location == "title"}

        def cite(side):
            item = items[side.item]
            return {**asdict(side), "title": titles[side.item], "course": item["course"]}
        return {"source": cite(match.source), "target": cite(match.target),
                "reason": match.reason, "remark": match.cue, "version": version}
