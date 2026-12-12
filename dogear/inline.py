"""Read explicit Dogear editor citations without changing the catalog."""

import re
from urllib.parse import parse_qsl

from .library import _visible


# Recognize insertCitation's single-line Markdown, including escaped punctuation.
# Consume escapes and image openers before the link alternative can match them.
_TOKEN = re.compile(
    r"\\.|!\[|`+|<!--|-->|"
    r"\[((?:\\.|[^\\\[\]\n]){1,1024})\]\(#(dogear=[a-zA-Z0-9*_.+%&=:/~-]{1,8192})\)"
)
_FENCE = re.compile(r"^(?:> *)*(`{3,}(?=[^`]*$)|~{3,})")


def _links(rows, items):
    current = fence = None
    comment = False
    for row in rows:
        source = items.get(row.item)
        if (not row.path or not source or row.path != source.get("path")
                or source.get("kind") not in ("note", "assignment")
                or not row.path.casefold().endswith((".md", ".markdown", ".txt"))
                or "/Work/Submitted/" in row.path or not _visible(source)):
            continue
        if current != row.item:
            current, fence, comment = row.item, None, False
        marker = _FENCE.match(row.text)
        if fence:
            if marker and marker[1].startswith(fence) and not row.text[marker.end():].strip():
                fence = None
            continue
        if marker and not comment:
            fence = marker[1]
            continue
        if not comment and "<!--" not in row.text and "](#dogear=" not in row.text:
            continue
        code = None
        for token in _TOKEN.finditer(row.text):
            if comment:
                comment = token[0] != "-->"
            elif code:
                if code == token[0]:
                    code = None
            elif token[0].startswith("`"):
                code = token[0]
            elif token[0] == "<!--":
                comment = True
            elif token[1]:
                yield row, token[1], token[2]


def _params(query):
    if re.search(r"%(?![0-9a-fA-F]{2})", query):
        return None
    try:
        fields = parse_qsl(query, strict_parsing=True, keep_blank_values=True,
                           errors="strict", max_num_fields=3)
    except ValueError:
        return None
    params = dict(fields)
    if (len(params) != len(fields) or params.keys() - {"dogear", "at", "path"}
            or any(not value.strip() or not value.isprintable() for value in params.values())):
        return None
    return params


def _short(text):
    text = " ".join(text.split())
    return text if len(text) <= 180 else text[:179] + "…"


def references(rows, items, *, paths=None):
    """Return the first occurrence of each directed reference to a distinct location."""
    seen, edges = set(), []
    # An archive path is trustworthy only when observed on that target.
    if paths is None:
        paths = {(row.item, row.path) for row in rows if row.path}
    for row, label, query in _links(rows, items):
        params = _params(query)
        if not params:
            continue
        key = params["dogear"]
        target = items.get(key)
        lecture = items[row.item].get("asides")
        if (not target or not _visible(target) or key == row.item
                or (lecture and lecture == target.get("asides"))):
            continue
        path = params.get("path")
        if path != target.get("path") and (key, path) not in paths:
            path = None
        at = _short(params["at"]) if "at" in params else None
        identity = row.item, key, path, at
        text = _short(re.sub(r"\\([\\\[\]*_`~])", r"\1", label))
        if not text or identity in seen:
            continue
        seen.add(identity)
        evidence = {
            "source": {"item": row.item, "path": row.path, "location": row.location, "text": text},
            "target": {"item": key, "path": path, "location": at},
        }
        edges.append({"source": row.item, "target": key, "locator": at, "inline": True,
                      "reason": "Inline citation", "evidence": evidence})
    return edges
