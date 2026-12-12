"""Extract small, locatable passages. Never fetch links or run office macros."""

from html import unescape
import json
from pathlib import Path
import posixpath
import re
import subprocess
import zlib
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


_CLOCK = r"(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?"
_TURN = re.compile(rf"(?:^|\s+·\s+)\[?({_CLOCK})\]?(?:\(#audio-time={_CLOCK}\))?\s*")
_CITATION = re.compile(rf"\[\[Transcripts/[^]\n]+\|({_CLOCK})\]\]")
_CUE = re.compile(rf"^\s*({_CLOCK})\s+-->\s+{_CLOCK}")
_MEDIA = {".mp3", ".m4a", ".wav", ".mp4", ".mov", ".webm", ".ogg", ".flac", ".mkv"}


def _transcript(text):
    """Keep each cue's start, including several speakers in one Lecture Asides block."""
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith(("![[Recordings/", "<!-- lecture-asides:", "Replay [")):
            continue
        # The middle dot inside a Dogear Markdown link separates the title
        # and location. It is not the start of a new speaker turn.
        turns = [] if "](#dogear=" in line else list(_TURN.finditer(line))
        if turns:
            for i, turn in enumerate(turns):
                end = turns[i + 1].start() if i + 1 < len(turns) else len(line)
                words = re.sub(r"\s+\^[\w-]+$", "", line[turn.end():end])
                yield turn[1], unescape(words)
        else:
            times = _CITATION.findall(line)
            location = f"line {number}"
            if times:
                location += " · " + ", ".join(times)
            yield location, _CITATION.sub("", line)


def _subtitles(text):
    for block in re.split(r"\n\s*\n", text):
        lines = block.splitlines()
        for i, line in enumerate(lines):
            if cue := _CUE.match(line):
                yield cue[1], unescape(re.sub(r"<[^>]*>", "", " ".join(lines[i + 1:])))
                break
        else:
            if "-->" in block:
                raise ValueError("Unrecognized subtitle timestamps")


def _seconds(stamp):
    seconds = 0
    for value in stamp.replace(",", ".").split(":"):
        seconds = seconds * 60 + float(value)
    return seconds


def _conversation(sections):
    """Keep the reply to a question in view, including a short 'no' or correction."""
    pending = None
    for location, text in sections:
        if pending:
            start, question = pending
            pending = None
            if re.fullmatch(_CLOCK, location) and 0 <= _seconds(location) - _seconds(start) <= 30:
                yield f"{start}–{location}", f"{question} [{location}] {text}"
                continue
            yield start, question
        if re.fullmatch(_CLOCK, location) and text.rstrip().endswith("?"):
            pending = location, text
        else:
            yield location, text
    if pending:
        yield pending


def _segments(stream):
    data = json.load(stream)
    if not isinstance(data, dict) or not isinstance(data.get("segments"), list):
        raise ValueError("Expected a transcript with timestamped segments")
    for segment in data["segments"]:
        if (not isinstance(segment, dict) or not isinstance(segment.get("text"), str)
                or not isinstance(segment.get("start"), (int, float))
                or not 0 <= segment["start"] < 360000):
            raise ValueError("Invalid transcript segment")
        minutes, seconds = divmod(int(segment["start"]), 60)
        hours, minutes = divmod(minutes, 60)
        stamp = (f"{hours:02}:" if hours else "") + f"{minutes:02}:{seconds:02}"
        yield stamp, segment["text"]


def _pdf(stream, issues):
    try:
        result = subprocess.run(["pdftotext", "-enc", "UTF-8", "-", "-"], stdin=stream,
                                capture_output=True, timeout=90)
    except FileNotFoundError:
        raise ValueError("PDF reader unavailable. Install Poppler's pdftotext") from None
    except subprocess.TimeoutExpired:
        raise ValueError("PDF extraction timed out") from None
    if result.returncode:
        raise ValueError("Cannot read PDF. Check for damage or password protection")
    if b"Error" in result.stderr:
        issues.append("PDF reader reported errors. Check the original")
    pages = result.stdout.decode("utf-8").removesuffix("\f").split("\f")
    for number, page in enumerate(pages, 1):
        yield f"page {number}", page


def _office(stream, suffix):
    """Read only document XML. Presentation order can differ from slide filenames."""
    remaining = 64 * 1024 * 1024
    with ZipFile(stream) as package:
        members = set(package.namelist())

        def xml(name):
            nonlocal remaining
            remaining -= package.getinfo(name).file_size
            if remaining < 0:
                raise ValueError("Office document exceeds the XML size limit")
            raw = package.read(name)
            if b"<!DOCTYPE" in raw.replace(b"\0", b""):
                raise ValueError("Unsupported document type declaration")
            return ElementTree.fromstring(raw)

        def related(name, kind):
            folder, file = posixpath.split(name)
            relationships = f"{folder}/_rels/{file}.rels"
            if relationships not in members:
                return {}
            return {
                row.get("Id"): posixpath.normpath(posixpath.join(folder, row.attrib["Target"])).lstrip("/")
                for row in xml(relationships)
                if row.get("Type", "").endswith("/" + kind) and row.get("TargetMode") != "External"
            }

        def paragraphs(element):
            for paragraph in element.iterfind(".//{*}p"):
                yield "".join(node.text or "" for node in paragraph.iterfind(".//{*}t"))

        if suffix == ".docx":
            for number, words in enumerate(paragraphs(xml("word/document.xml")), 1):
                yield f"paragraph {number}", words
            return
        if suffix == ".odt":
            for number, node in enumerate(xml("content.xml").iterfind(".//{*}p"), 1):
                yield f"paragraph {number}", "".join(node.itertext())
            return
        slides = related("ppt/presentation.xml", "slide")
        order = xml("ppt/presentation.xml").findall("./{*}sldIdLst/{*}sldId")
        for number, slide in enumerate(order, 1):
            key = next((v for k, v in slide.attrib.items() if k.endswith("}id")), None)
            name = slides[key]
            yield f"slide {number}", " ".join(paragraphs(xml(name)))
            for note in related(name, "notesSlide").values():
                yield f"slide {number} · speaker notes", " ".join(paragraphs(xml(note)))


def _sections(stream, suffix, issues):
    if suffix == ".pdf":
        yield from _pdf(stream, issues)
    elif suffix in (".docx", ".pptx", ".odt"):
        try:
            yield from _office(stream, suffix)
        except (BadZipFile, RuntimeError, ElementTree.ParseError, LookupError, EOFError, zlib.error):
            raise ValueError("Unreadable or incomplete Office document") from None
    elif suffix == ".json":
        yield from _segments(stream)
    elif suffix in (".txt", ".md", ".markdown", ".vtt", ".srt"):
        text = stream.read().decode("utf-8-sig").replace("\r\n", "\n")
        if suffix in (".vtt", ".srt"):
            yield from _subtitles(text)
        else:
            yield from _transcript(text)
    elif suffix in _MEDIA:
        raise ValueError("Recording needs a transcript. Add Lecture Asides Markdown, VTT, SRT or Whisper JSON")
    else:
        raise ValueError("Unsupported format. Export as a searchable PDF or plain text")


def windows(text):
    """Overlap long sections so a phrase straddling the cut survives intact."""
    words = text.split()
    for start in range(0, len(words), 60):
        excerpt = " ".join(words[start:start + 72])
        if any(c.isalnum() for c in excerpt):
            yield "".join(c if c.isprintable() else " " for c in excerpt)
        if start + 72 >= len(words):
            break


def extract(stream, name):
    suffix = Path(name).suffix.casefold()
    rows, issues, empty = [], [], []
    for location, text in _conversation(_sections(stream, suffix, issues)):
        if suffix in {".md", ".markdown", ".txt"} and re.fullmatch(r"(?:> *)*(?:`{3,}|~{3,}|<!--|-->)", text):
            rows.append([location, text])
            continue
        if location.startswith(("page ", "slide ")) and "notes" not in location and not any(c.isalpha() for c in text):
            empty.append(location)
        rows.extend([location, part] for part in windows(text))
    if empty:
        issues.append("No readable words on " + ", ".join(empty) + ". Check for image-only material")
    if not rows and not empty:
        issues.append("No readable passages")
    return rows, issues
