"""Collect current, readable evidence for the selected Dogear courses."""

from contextlib import nullcontext
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path

from . import archive
from .extract import extract, windows
from .imports import _open_source
from .workspace import _relative_parts, _walk, _workspace


@dataclass(frozen=True, slots=True)
class Passage:
    item: str
    location: str
    text: str
    path: str | None = None


def _stamp(stream, path):
    info = os.fstat(stream.fileno())
    # Text parser v2 keeps inline citation labels and Markdown fence boundaries.
    version = 2 if Path(path).suffix.lower() in {".md", ".markdown", ".txt"} else 1
    return [version, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def _read_file(root, path, cache):
    name = hashlib.sha256(path.encode()).hexdigest() + ".json"
    with _open_source(root.joinpath(*_relative_parts(path))) as stream:
        if os.fstat(stream.fileno()).st_nlink != 1:
            raise ValueError("Choose a course file without hard links")
        stamp = _stamp(stream, path)
        if cache is not None:
            try:
                saved = archive._read(cache, name)
            except (OSError, ValueError):
                saved = {}
            if (saved.get("stamp") == stamp and isinstance(saved.get("rows"), list)
                    and all(isinstance(row, list) and len(row) == 2 and all(isinstance(s, str) for s in row)
                            for row in saved["rows"])
                    and isinstance(saved.get("issues"), list)
                    and all(isinstance(s, str) for s in saved["issues"])):
                return saved["rows"], saved["issues"]
        rows, issues = extract(stream, path)
        if _stamp(stream, path) != stamp:
            raise ValueError("File changed during extraction. Run connections again")
        if cache is not None:
            try:
                archive._write(cache, name, {"stamp": stamp, "rows": rows, "issues": issues})
            except OSError:
                issues.append("Could not cache extracted text")
        return rows, issues


def _files(root, course, item, issue):
    if item["path"]:
        yield item["path"]
    if "moodle" not in item:
        return
    state = archive.archive_item(root, item)
    if not state:
        if item["moodle"]["details"].get("type") in archive.KINDS:
            issue("No Moodle archive for this activity")
        return
    if state.get("status") != "complete":
        issue(f"Moodle archive is {state.get('status', 'incomplete')}")
    for entry in state.get("files", []):
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            issue("Skipped an invalid archive file record")
            continue
        if entry.get("role") == "link":
            continue  # No bookmark contents, credentials or network requests.
        path = entry["path"]
        try:
            parts = _relative_parts(path)
        except ValueError:
            issue("Skipped an invalid archive file path")
            continue
        if (parts[:2] != Path(course["path"]).parts
                or parts[2:4] not in (("Resources", "Moodle"), ("Work", "Submitted"))
                or any(p.startswith(".") or not p.isprintable() for p in parts)):
            issue("Skipped an invalid archive file path")
            continue
        yield path


def collect(root, courses, items, *, cache=True):
    """Titles are useful for explicit references, but don't count as source coverage."""
    root = root.expanduser().absolute()
    rows, issues = [], []
    counts = {"items": len(items), "with_text": 0, "files": 0, "issues": issues}
    with _workspace(root) as fd, (
        _walk(fd, (".dogear-index",), create=True) if cache else nullcontext()
    ) as directory:
        for item in items:
            key = item["id"]

            def issue(reason, path=None):
                issues.append({"item": key, "path": path, "reason": reason})

            if item.get("asides"):
                from .asides import passages
                start = len(rows)
                rows.extend(Passage(key, at, part) for at, part in passages(item, issue, include_title=True))
                counts["with_text"] += int(len(rows) > start + 1)
                continue
            rows.append(Passage(key, "title", item["title"]))
            start = len(rows)
            details = item.get("moodle", {}).get("details", {})
            seen = set()
            for field in ("instructions", "description", "intro", "content", "feedback", "online_text"):
                text = details.get(field)
                if isinstance(text, str) and text and text not in seen:
                    seen.add(text)
                    rows.extend(Passage(key, "Moodle " + field.replace("_", " "), part) for part in windows(text))
            paths = set()
            try:
                for path in _files(root, courses[item["course"]], item, issue):
                    if path in paths:
                        continue
                    paths.add(path)
                    try:
                        passages, warnings = _read_file(root, path, directory)
                    except (OSError, ValueError) as error:
                        issue(str(error), path)
                        continue
                    for warning in warnings:
                        issue(warning, path)
                    if passages:
                        counts["files"] += 1
                    rows.extend(Passage(key, at, part, path) for at, part in passages)
            except (OSError, ValueError, KeyError, TypeError):
                issue("Cannot read Moodle archive metadata")
            if len(rows) > start:
                counts["with_text"] += 1
            elif not paths:
                issue("Title only. Attach a file or check the Moodle archive")
    counts["passages"] = len(rows) - len(items)
    return rows, counts
