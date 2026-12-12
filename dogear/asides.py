"""Read Lecture Asides exports in place and delegate recording to its local CLI.

The catalog stores one stable note reference per chosen course and lecture.
The vault is resolved by the local user, never a path from a request or catalog.
Only current exports participate. Private processing state and deleted transcripts
are not sources.
"""

from contextlib import contextmanager, suppress
from hashlib import sha256
from html import unescape
import json
import os
from pathlib import Path
import re
from uuid import NAMESPACE_URL, uuid5

from . import asides_control, course_settings, records
from .extract import _CLOCK, _TURN, _conversation, windows
from .workspace import _walk, edit_catalog, read_catalog


_PAGES = {"Remarks": "Remarks", "Keynotes": "Keynotes", "Notes": "Notes", "Transcripts": "Transcript"}
_PREFACE = re.compile(r"(?:[ \t]*\n)*(?:---[ \t]*\n(?s:.*?)^(?:---|\.\.\.)[ \t]*\n(?:[ \t]*\n)*)?", re.M)
_HEADER = re.compile(r"# (.+) — (Remarks|Keynotes|Notes|Transcript)\n\n(\d{4}-\d{2}-\d{2})(?: · (.+))?\n")
_EVIDENCE = re.compile(rf"\[\[Transcripts/([a-z0-9-]+)#\^s\d+\|({_CLOCK})\]\]")
_ESCAPE = re.compile(r"\\([\\`*_\[\]|#^~=])")
_QUOTE = re.compile(rf"^> (.+) — (.+), ({_CLOCK})$")
_NAV = re.compile(r"\[\[(?:Notes|Transcripts|Remarks|Keynotes)/[a-z0-9-]+\|(?:Full notes|Full transcript|Remarks|Keynotes)\]\]")
_LIMIT = 8 * 1024 * 1024


def _safe(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _plain(text):
    return _safe(unescape(_ESCAPE.sub(r"\1", text)))


def _heading(text):
    # Obsidian may prepend YAML properties to a synced Lecture Asides export.
    # Keep them out of search and preserve physical line numbers for citations.
    offset = _PREFACE.match(text).end()
    header = _HEADER.match(text, offset)
    return header, header.end() if header else offset


@contextmanager
def _source(fd, parts):
    # Use the same descriptor-relative no-follow and single-link checks as
    # ordinary Dogear files. Never touch a path embedded in a Markdown link.
    from .library import _regular
    with _walk(fd, parts[:-1]) as parent, _regular(parent, parts[-1]) as stream:
        if os.fstat(stream.fileno()).st_uid != os.getuid():
            raise ValueError("Choose a lecture file owned by this account.")
        yield stream


def _preferred():
    if value := os.environ.get("LECTURE_ASIDES_VAULT"):
        return Path(value)
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    with suppress(FileNotFoundError):
        with _source(None, (*config.parts, "lecture-asides", "vault")) as source:
            if value := source.read(4096).decode().strip():
                return Path(value)
    return Path.home() / "Documents" / "Lecture Asides"


def _vault_path():
    try:
        path = _preferred().expanduser()
    except (UnicodeError, RuntimeError):
        raise ValueError("Check the vault location in Lecture Asides.") from None
    if not path.is_absolute() or ".." in path.parts or "\0" in str(path):
        raise ValueError("Choose an absolute vault directory in Lecture Asides.")
    return path


@contextmanager
def _vault():
    with _walk(None, _vault_path().parts) as fd:
        if os.fstat(fd).st_uid != os.getuid():
            raise ValueError("Choose a Lecture Asides vault owned by this account.")
        yield fd


def _id(identifier):
    if not isinstance(identifier, str) or not records.LECTURE_ID.fullmatch(identifier):
        raise ValueError("Choose a valid Lecture Asides lecture.")
    return identifier


def _media(identifier):
    return ("Recordings", _id(identifier), "audio.mp3")


def _paths(identifier):
    for folder in _PAGES:
        yield folder, f"{_id(identifier)}.md"


def _version(fd, parts):
    try:
        with _source(fd, parts) as source:
            info = os.fstat(source.fileno())
            return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    except (OSError, ValueError):
        return None


def _stamp(fd, key):
    paths = ((".lecture-asides", key, "lecture.json"), *_paths(key), _media(key))
    return tuple(_version(fd, p) for p in paths)


def stamp(item):
    """A cheap invalidation key. No second text cache or audio copies."""
    try:
        with _vault() as fd:
            return _stamp(fd, _id(item["asides"]))
    except (OSError, ValueError):
        return ()


def describe(item):
    """Prefer a renamed lecture in the vault without modifying the catalog."""
    entry = None
    try:
        with _vault() as fd:
            entry = _entry(fd, item["asides"])
    except (OSError, ValueError):
        pass
    if not entry:
        return {"title": item.get("title", ""), "audio": False, "lecture_version": "missing"}
    return {key: entry[key] for key in ("title", "audio", "lecture_version")}


def has_audio(item):
    return describe(item)["audio"]


def _entry(fd, identifier):
    """Local metadata takes precedence over a synced Markdown heading."""
    identifier = _id(identifier)
    title = day = course = ""
    with suppress(OSError, ValueError, RecursionError):
        with _source(fd, (".lecture-asides", identifier, "lecture.json")) as source:
            metadata = json.loads(source.read(64 * 1024))
            if isinstance(metadata, dict) and all(isinstance(metadata.get(k), str) for k in ("title", "created", "course")):
                title = _safe(metadata["title"])
                day = _safe(metadata["created"][:10])
                course = _safe(metadata["course"])
    pages = []
    for folder, name in _paths(identifier):
        with suppress(OSError, ValueError):
            with _source(fd, (folder, name)) as source:
                pages.append(_PAGES[folder])
                if not title:
                    header, _ = _heading(source.read(64 * 1024).decode("utf-8-sig", "replace").replace("\r\n", "\n"))
                    if header and header[2] == _PAGES[folder]:
                        title, day, course = _plain(header[1]), header[3], _plain(header[4] or "")
    if title:
        versions = _stamp(fd, identifier)
        return {"lecture": identifier, "title": title, "day": day, "course": course, "pages": pages,
                "audio": bool(versions[-1]), "lecture_version": sha256(repr(versions).encode()).hexdigest()}


def _list(fd):
    identifiers = set()
    for folder in (".lecture-asides", *_PAGES):
        with suppress(FileNotFoundError):
            with _walk(fd, (folder,)) as directory:
                for name in os.listdir(directory):
                    if folder != ".lecture-asides":
                        if not name.endswith(".md"):
                            continue
                        name = name[:-3]
                    if records.LECTURE_ID.fullmatch(name):
                        identifiers.add(name)
    lectures = [entry for key in sorted(identifiers) if (entry := _entry(fd, key))]
    return sorted(lectures, key=lambda row: row["day"], reverse=True)


def _lines(identifier, page, text):
    """One address per displayed line or timed turn, preserving scope and evidence."""
    _, offset = _heading(text)
    start = text.count("\n", 0, offset)
    roles = False
    for n, raw in enumerate(text.splitlines()[start:], start + 1):
        line = " ".join(raw.split())
        if page == "Transcript" and line.startswith("## "):
            roles = line == "## Possible speaker roles"
        if roles and _TURN.search(line):
            roles = False
        if roles or line == "This page includes reviewed name spellings. The original transcription is kept locally.":
            continue
        if (not line or line.startswith(("![[Recordings/", "<!-- lecture-asides:", "Replay ["))
                or page == "Transcript" and line == "## Transcript"
                or line.startswith("[[") and all(_NAV.fullmatch(part) for part in line.split(" · "))
                or line.startswith(("No supported exam, grading,", "No substantive overview points were identified."))):
            continue
        if page == "Transcript" and (turns := list(_TURN.finditer(line))):
            for i, turn in enumerate(turns):
                end = turns[i + 1].start() if i + 1 < len(turns) else len(line)
                words = re.sub(r"\s+\^s\d+$", "", line[turn.end():end])
                speaker = re.match(r"^\*\*(.+?)\*\* — ", words)
                yield {"location": f"{page} · {turn[1]}", "times": [turn[1]], "kind": "turn",
                       "speaker": _plain(speaker[1]) if speaker else "",
                       "text": _plain(words[speaker.end():] if speaker else words)}
            continue
        kind = "text"
        times = [clock for ref, clock in _EVIDENCE.findall(line) if ref == identifier]
        words = _EVIDENCE.sub("", line).strip().removeprefix("- ")
        if match := _QUOTE.fullmatch(words):
            kind, words, times = "quote", f"{match[1]} — {match[2]}", [match[3]]
        elif words.startswith("#"):
            kind, words = "heading", words.lstrip("# ")
        elif words.startswith("**Study implication** — "):
            kind, words = "study", words.removeprefix("**Study implication** — ")
        words = _plain(re.sub(r"^\*\*([a-z]+)\*\* — ", r"\1 — ", words))
        if words:
            location = f"{page} · line {n}" + (" · " + ", ".join(times) if times else "")
            yield {"kind": kind, "text": words, "location": location, "times": times}


def _pages(fd, entry, issue):
    # A portable catalog may be opened on a machine with a different vault.
    # Do not treat a coincidentally named personal Markdown file as a lecture.
    if not entry:
        issue("This lecture is missing from the current Lecture Asides vault.")
        return {}
    identifier = entry["lecture"]
    pages = {}
    for folder, name in _paths(identifier):
        try:
            with _source(fd, (folder, name)) as source:
                body = source.read(_LIMIT + 1)
            if len(body) > _LIMIT:
                raise ValueError("Oversize export")
            page = _PAGES[folder]
            text = body.decode("utf-8-sig").replace("\r\n", "\n")
            if text.count("\n") > 50000:
                raise ValueError("Too many lines")
            if lines := list(_lines(identifier, page, text)):
                pages[page] = lines
        except FileNotFoundError:
            continue
        except (ValueError, OSError):
            issue(f"Cannot read {_PAGES[folder]}. Check the UTF-8 page in Lecture Asides (8 MiB or 50,000 lines).")
    if "Transcript" not in pages:
        issue("No readable transcript. Transcribe the recording in Lecture Asides to search all speaker turns.")
    return pages


def passages(item, issue, *, include_title=False):
    entry, pages = None, {}
    try:
        with _vault() as fd:
            entry = _entry(fd, item["asides"])
            pages = _pages(fd, entry, issue)
    except (ValueError, OSError):
        issue("Cannot open the Lecture Asides vault on this computer.")
    if include_title:
        yield "title", entry["title"] if entry else item["title"]
    for page, rows in pages.items():
        # Keep short questions and corrections together for the same reason as
        # a VTT import. Keep each page distinct from transcript evidence.
        pairs = ((r["times"][0] if r["kind"] == "turn" else r["location"], r["text"]) for r in rows)
        for at, text in _conversation(pairs):
            if not at.startswith(page + " · "):
                at = f"{page} · {at}"
            for part in windows(text):
                yield at, part


def _linked(data, item_id):
    item = records.get_item(data, item_id)
    if not item.get("asides"):
        raise ValueError("Choose a linked lecture.")
    return item


@contextmanager
def recording(root, item_id):
    identifier = _linked(read_catalog(root), item_id)["asides"]
    with _vault() as fd:
        if not _entry(fd, identifier):
            raise ValueError("Lecture unavailable in the current vault.")
        with _source(fd, _media(identifier)) as stream:
            yield stream


def _start(root, args):
    course = next((c for c in read_catalog(root)["courses"] if c["id"] == args.get("course")), None)
    if not course:
        raise ValueError("Choose a Dogear course.")
    title = args.get("title", "")
    if not isinstance(title, str) or len(title) > 200 or title and not title.isprintable():
        raise ValueError("Use a single line of up to 200 characters for the lecture title.")
    label = course_settings.describe(course)["label"]
    state = asides_control.call("start", {"title": title.strip(), "course": label[:120]}, _vault_path())
    # Link immediately so stopping elsewhere, or closing this tab, preserves the course.
    try:
        state.update(action(root, {"op": "link", "course": course["id"], "lecture": state["id"]}))
    except (OSError, ValueError):
        state["warning"] = "Recording started. Dogear could not link it. Refresh and link the lecture manually."
    return state


def action(root, args):
    """Only explicit link and start actions add entries to the catalog."""
    op = args.get("op", "list")
    if op == "start":
        return _start(root, args)
    if op in ("status", "web"):
        return asides_control.call(op, {}, _vault_path())
    if op in ("mark", "stop"):
        return asides_control.call(op, {"id": _id(args.get("id"))}, _vault_path())
    if op == "unlink":
        with edit_catalog(root) as (data, _):
            item = _linked(data, args["item"])
            links = [link for link in data["links"] if item["id"] in (link["source"], link["target"])]
            if links:
                from .library import _visible
                hidden = {row["id"] for row in data["items"] if not _visible(row)}
                if any(link["source"] in hidden or link["target"] in hidden for link in links):
                    key = item["id"] if re.fullmatch("[a-f0-9]{32}", item["id"]) else "LECTURE_ID"
                    raise ValueError(
                        "A saved link involves a hidden Moodle activity. Wait until it is visible or "
                        f"review this workspace’s links with “python3 -m dogear show {key} --json” and "
                        "remove the reference with “python3 -m dogear unlink SOURCE TARGET [--at LOCATION]”.")
                raise ValueError("Remove this lecture’s saved connections before unlinking it.")
            data["items"].remove(item)
        return {}
    try:
        with _vault() as fd:
            if op == "list":
                return {"lectures": _list(fd)}
            if op == "read":
                item = _linked(read_catalog(root), args["item"])
                warnings = []
                entry = _entry(fd, item["asides"])
                pages = _pages(fd, entry, warnings.append)
                return {"pages": pages, "warnings": warnings, "audio": bool(entry and entry["audio"]),
                        "lecture_version": entry["lecture_version"] if entry else "missing"}
            if op != "link":
                raise ValueError("Unknown Lecture Asides action.")
            entry = _entry(fd, args["lecture"])
            if not entry:
                raise ValueError("That lecture is no longer available. Refresh the list.")
    except OSError:
        raise ValueError("Open Lecture Asides and check the vault location in Settings.") from None
    course = args["course"]
    with edit_catalog(root) as (data, _):
        if not any(c["id"] == course for c in data["courses"]):
            raise ValueError("Choose a Dogear course.")
        for item in data["items"]:
            if item["course"] == course and item.get("asides") == entry["lecture"]:
                return {"item": item["id"]}
        # Re-pairing the same lecture restores existing Markdown citations.
        identifier = uuid5(NAMESPACE_URL, f"urn:dogear:{course}:asides:{entry['lecture']}").hex
        data["items"].append({"course": course, "kind": "note", "path": None, "status": None, "due": None,
                              "title": entry["title"], "id": identifier, "asides": entry["lecture"]})
    return {"item": identifier}
