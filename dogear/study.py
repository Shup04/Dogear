"""Rank original passages using the vocabulary of a single course."""

from collections import Counter
from dataclasses import asdict, replace
from math import log, sqrt
import re
from unicodedata import normalize

from .extract import _CLOCK, _seconds
from .inline import _TOKEN as _INLINE_TOKEN
from .matching import _CITATION, _REFERENCE, _TIME, _references, _words, remark, source_text
from .materials import collect
from .views import select_course
from .workspace import read_catalog


# Assessment words are deliberately stop words for general topic matching.
# In a question such as "What's not on the final?" they carry all the intent.
_ASSESSMENT = re.compile(r"\b(final(?! (?:value|step|state|output|answer)\b)|midterm|quiz|exam|test)"
                         r"(?:s|zes|ination)?\b")
_SPECIFIC = {"final", "midterm", "quiz"}
_CUES = {
    "Exception": re.compile(r"\b(?:skip|ignore|omit|optional|except(?:ions?)?(?! handling)|excluded?|exempt|"
                            r"correction|instead|won['’]t|don['’]t need|do not need|"
                            r"(?:not|isn['’]t|aren['’]t) (?:(?:going to )?be )?"
                            r"(?:on|required|covered|tested|needed|included?)|"
                            rf"(?:need|have to|required|{_ASSESSMENT.pattern})\b[^?]{{0,240}}\? "
                            rf"\[{_CLOCK}\] (?:no|nope))\b"),
    "Deadline": re.compile(r"\b(?:due(?! to\b)|deadlines?|extension|extended|postponed|submit by)\b"),
    "Example": re.compile(r"\b(?:examples?|for instance|worked solution|sample problem)\b"),
    "Definition": re.compile(r"\b(?:define[sd]?|definition|means|refers? to|known as)\b"),
}
_SPOKEN = re.compile(r"\b(?:(?:(?:quick|little|brief(?:ly)?) )?(?:asides?|remarks?|mention(?:ed)?)|"
                     r"prof(?:essor)?|lecturer?|instructor|teacher|transcript|said|say)\b")
_ASKING = set("""
    calculate tell cover covered tested anything something she her him his
    demonstrate worked define defined give skip ignore omit exclude excluded optional
    correction extension need know won don doesn didn shouldn
""".split())
_CALENDAR = set("""
    monday tuesday wednesday thursday friday saturday sunday january february march april may
    june july august september october november december
""".split())
_ADMIN = re.compile(r"^(?:graded (?:by|on)|last modified|submission status|grading status|attempt number|"
                    r"time remaining|feedback comments|submission comments)\b")
_NOTICE = re.compile(r"(?:copyright\s*(?:©\s*)?|©\s*)\d{4}\b.{0,120}?(?:all rights reserved\.?|$)"
                     r"|(?:may not be (?:copied|scanned)|content may be suppressed).{0,220}")


def _plain(text):
    return " ".join(normalize("NFKC", text).casefold().split())


def _tokens(text):
    return [*_words(text), *_references(text)]


def _content(text):
    """Filter recurring administrative lines for ranking only. Never edit the cited text."""
    # A generated citation names a source. Its title isn't another passage about it.
    if "](#dogear=" in text:
        text = _INLINE_TOKEN.sub(lambda token: " " if token[1] else token[0], text)
    text = _plain(source_text(text))
    return "" if _ADMIN.search(text) else _NOTICE.sub(" ", text).strip()


def _cue(text):
    return next((name for name, pattern in _CUES.items() if pattern.search(text)), None)


def _lecture(row, item):
    return item.get("asides") or _TIME.search(row.location) or "speaker notes" in row.location


def _signal(row, item):
    text = _content(row.text)
    if remark(replace(row, text=text), item):
        return "Lecture remark" if _lecture(row, item) else "Possible remark"
    return _cue(text) or ("Assessment note" if _ASSESSMENT.search(text) else None)


def _context(terms, frequency, tokens, direct):
    """Expand a query with words often found beside its terms in the best hits.

    Each passage contributes a vote per nearby word. Divide by its overall
    frequency so repeated headers carry less weight than distinctive terms.
    """
    votes = Counter()
    for _, index in sorted(direct, reverse=True)[:10]:
        words = tokens[index]
        nearby = set()
        for i, word in enumerate(words):
            if word in terms:
                nearby.update(words[max(0, i - 4):i + 5])
        votes.update(word for word in sorted(nearby - terms - _CALENDAR)
                     if len(word) >= 5 and word.isalpha() and frequency[word] > 1)
    association = Counter({word: count / sqrt(frequency[word]) for word, count in votes.items()})
    return dict(association.most_common(8))


def _rank(rows, query, semantic, items):
    assessment = set(_ASSESSMENT.findall(query))
    scope = assessment & _SPECIFIC
    references = set(_references(query))
    intent = _cue(query)
    # Keep the number inseparable from the task. "Lab three" and "three
    # trials for lab four" should not match on the word "three".
    subject, spoken = _SPOKEN.subn(" ", _REFERENCE.sub(" ", query))
    if intent == "Exception" and (assessment or references or spoken):
        subject = _CUES[intent].sub(" ", subject)
    if not intent and not assessment and not references:
        if re.search(r"\bwhat does .+ mean\b", subject):
            subject = re.sub(r"\bmean\b(?=\W*$)", "", subject)
            intent = "Definition"
        elif re.search(r"\bwhat(?: is| are|['’]s)\b", subject):
            intent = "Definition"
    terms = (set(_words(subject)) - _ASKING) | references
    topics = terms - _CALENDAR
    # An assignment often names itself only in its title. Return real
    # instructions or an opening passage, never a title posing as evidence.
    named = {key for key, item in items.items() if query == _plain(item["title"])
             or terms.intersection(_references(_plain(item["title"])))}
    literal = re.compile(r"(?<!\w)" + re.escape(query) + r"(?!\w)")
    tokens = []
    exact = set()
    exams = set()
    opening = {}
    frequency = Counter()
    direct = []
    texts = []
    for i, row in enumerate(rows):
        text = _content(row.text)
        if assessment:
            # An exception for a different assessment isn't evidence, even if
            # the same topic would otherwise bring it back via expansion.
            mentioned = _ASSESSMENT.findall(text)
            if not (scope or assessment).isdisjoint(mentioned):
                exams.add(i)
            elif scope and not _SPECIFIC.isdisjoint(mentioned):
                text = ""
        texts.append(text)
        words = _tokens(text)
        if literal.search(text):
            exact.add(i)
        if text and row.item in named:
            opening.setdefault(row.item, i)
        tokens.append(words)
        frequency.update(set(words))
    # Weight distinctive terms and short, specific matches. Literal phrases
    # also work for formulae and identifiers dropped by the English tokenizer.
    weights = {word: 1 + log((1 + len(rows)) / (1 + frequency[word])) for word in terms}
    for i, words in enumerate(tokens):
        row, text = rows[i], texts[i]
        hits = terms.intersection(words)
        if not text or (references and references.isdisjoint(hits) and row.item not in named):
            continue
        # A date can narrow the subject, but can't stand in for it.
        if terms and hits.isdisjoint(topics or terms) and i not in exact and row.item not in named:
            continue
        cue = intent and _CUES[intent].search(text)
        if terms and not topics and intent == "Deadline" and not cue:
            continue
        exam = i in exams
        if not hits and i not in exact:
            # Intent alone is not evidence of a specific subject. Allow broad
            # assessment questions, and look inside tasks named by their title.
            broad = exam if assessment else cue and intent in {"Deadline", "Exception"}
            if not (row.item in named and cue) and (terms or not broad):
                continue
        score = sum(weights[word] for word in sorted(hits)) / sqrt(1 + len(words) / 32)
        if row.item in named:
            opening.pop(row.item, None)
            score += 2
            hits.update(references)
        coverage = len(hits) / len(terms) if terms else 1
        if spoken and _lecture(row, items[row.item]):
            score += 2 * coverage ** 2
        if cue:
            score += 4 * coverage ** 2
        if exam:
            score += 2
        if (cue or exam) and remark(replace(row, text=text), items[row.item]):
            score += 1.5
        direct.append((score + 4 * (i in exact), i))
    direct.extend((2, i) for i in opening.values())

    indirect = []
    if semantic and topics and direct and not references:
        context = _context(topics, frequency, tokens, direct)
        matched = {i for _, i in direct}
        for i, words in enumerate(tokens):
            if i in matched:
                continue
            shared = context.keys() & words
            if not shared:
                continue
            score = sum(context[word] for word in sorted(shared))
            # Avoid inferring a topic from a single coincidental word in
            # just one other excerpt.
            if len(shared) >= 2 or score >= 1:
                indirect.append((score, i))
    for related, hits in ((False, direct), (True, indirect)):
        for score, i in sorted(hits, key=lambda pair: -pair[0]):
            yield related, score, i


_OVERVIEW = re.compile(
    r"(?:can you |could you |please )?(?:quiz me(?: one question at a time)?|summari[sz]e|"
    r"(?:give me a )?summary|explain|help me study|what are the (?:main|key) (?:points|ideas|takeaways))"
    r"(?: (?:(?:on|of|from|in) )?(?:this|that|these|the|my|it)(?: (?:whole |entire )?(?:course|"
    r"document|file|notes|materials?|lectures?|transcript|slides?|pdf|chapter|main ideas?|key ideas?))?)?"
    r"(?: with an example)?[.!?]*")
_FOLLOW_UP = re.compile(
    r"(?:can you |could you |please )?(?:why(?: is that)?|how|tell me more|(?:give|show)(?: me)? (?:an?|another) "
    r"(?:example|hint)|explain (?:that|it)(?: again| more simply| in simpler terms)?|make (?:it|that) simpler|"
    r"next(?: question)?|another (?:one|question)|hint|i don['’]?t know|try again)[.!?]*")
_QUIZ_ANSWER = re.compile(r"(?:(?:option |answer )?[a-f]|yes|no|true|false|[-+]?\d+(?:\.\d+)?)[.)!?]*")
_TOPIC = re.compile(r"^(?:can you |could you |please )?(?:quiz me(?: one question at a time)? (?:on|about)|"
                    r"summari[sz]e|(?:give me a )?summary of) (.+?)[.!?]*$")
_LOCATION = re.compile(r"\b(?:(page|slide|line|paragraph)s?|p[pg]?(?:\.|\s))\s*#?(\d{1,6})\b"
                       r"(?:\s*(?:[-–—]|to|through)\s*(\d{1,6})\b)?")
_AT = re.compile(rf"(?:^|\b(?:at|around|timestamp) )({_CLOCK})\b")
_CUE_TIME = re.compile(rf"(?:^| · )({_CLOCK})(?:–{_CLOCK})?$")


def _sample(rows, limit, indexes=None):
    """Spread a broad study prompt across the material, skipping duplicate or empty lines."""
    if indexes is None:
        indexes = range(len(rows))
    unique = {}
    for i in indexes:
        key = _content(rows[i].text)
        if key and any(c.isalnum() for c in key):
            unique.setdefault(key, i)
    indexes = list(unique.values())
    if len(indexes) > limit:
        step = (len(indexes) - 1) / max(1, limit - 1)
        indexes = [indexes[round(n * step)] for n in range(limit)]
    for i in indexes:
        yield False, 1, i


def _chat_rank(rows, query, items, limit):
    """Limit explicit locations first, then select relevant or representative starting points."""
    # The file toolbar drafts a block quote. References inside it are part of
    # the selected passage, not instructions to jump to another page.
    if "\n\n> " in query:
        quote = _plain(query.split("\n\n> ", 1)[1].replace("\n> ", " "))
        return rows, _rank(rows, quote, True, items) if quote else []
    query = _plain(query)
    if _OVERVIEW.fullmatch(query):
        return rows, _sample(rows, limit)
    topic = _TOPIC.fullmatch(query)
    if topic:
        query = topic[1]
    location = _LOCATION.search(query)
    if location:
        unit = location[1] or "page"
        if (unit == "slide" and len({(row.item, row.path) for row in rows}) == 1
                and not any(row.location.startswith("slide ") for row in rows)):
            unit = "page"  # A slide deck exported as a single PDF.
        first, last = int(location[2]), int(location[3] or location[2])
        label = re.compile(rf"{unit} (\d+)\b")
        rows = [row for row in rows if (hit := label.match(row.location)) and first <= int(hit[1]) <= last]
        query = (query[:location.start()] + query[location.end():]).strip(" .?!")
        if not query or _OVERVIEW.fullmatch(query):
            return rows, _sample(rows, limit)
    elif (at := _AT.search(query)) and not _CUES["Deadline"].search(query):
        target = _seconds(at[1])
        times = [(target - _seconds(hit[1]), i) for i, row in enumerate(rows)
                 if (hit := _CUE_TIME.search(row.location))]
        if times:
            # The spoken phrase may begin just before the requested timestamp.
            starts = [(False, 31 - offset, i) for offset, i in times if 0 <= offset <= 30]
            return rows, sorted(starts, key=lambda hit: -hit[1])
    if topic or location:
        # Keep the strongest matches. For many equally relevant mentions, spread them
        # across the document. A location can stand on its own without a keyword.
        ranked = list(_rank(rows, query, False, items))
        if location and not ranked:
            return rows, _sample(rows, limit)
        if len(ranked) > limit:
            best = ranked[0][1]
            hits = sorted(i for _, score, i in ranked if score >= best * 0.5)
            return rows, _sample(rows, limit, hits)
        return rows, ranked
    return rows, _rank(rows, query, True, items)


def _consecutive(left, right):
    if (left.item, left.path) != (right.item, right.path):
        return False
    if left.location == right.location:
        return True
    line = re.fullmatch(r"(line|paragraph) (\d+)", left.location)
    if line:
        return right.location == f"{line[1]} {int(line[2]) + 1}"
    a, b = _CUE_TIME.search(left.location), _CUE_TIME.search(right.location)
    return (a and b and left.location[:a.start()] == right.location[:b.start()]
            and 0 <= _seconds(b[1]) - _seconds(a[1]) <= 30)


def _excerpt(rows, start, selected):
    """Keep the citation anchored at the first line, cue or page of a bounded excerpt."""
    row = rows[start]
    text = _CITATION.sub("]", row.text)
    for i in range(start + 1, len(rows)):
        if len(text) >= 1200 or i in selected or not _consecutive(rows[i - 1], rows[i]):
            break
        following = rows[i]
        if not _content(following.text) or following.text.startswith("#"):
            break
        part = _CITATION.sub("]", following.text)
        if following.location == rows[i - 1].location:
            # extract.windows overlaps successive windows by twelve words.
            words = part.split()
            if len(words) >= 12 and text.split()[-12:] == words[:12]:
                part = " ".join(words[12:])
        text += "\n" + part
    return replace(row, text=text[:1200])


def chat_sources(root, course, query, *, item=None, path=None, previous=()):
    """Return up to six excerpts from an explicitly selected course, item or file."""
    if path is not None and (item is None or not isinstance(path, str) or not path):
        raise ValueError("Choose a file on the selected material.")
    # Retain the topic through a run of follow-ups or short quiz answers. Only
    # the student's messages guide retrieval, never model-generated text.
    if isinstance(previous, str):
        previous = [previous] if previous else []
    topic = ""
    for question in (*previous, query):
        if not isinstance(question, str) or not question.strip():
            raise ValueError("Enter a question or a search phrase.")
        text = _plain(question)
        if topic and (_FOLLOW_UP.fullmatch(text) or ("quiz me" in _plain(topic) and _QUIZ_ANSWER.fullmatch(text))):
            continue
        topic = question
    result = _search(root, course, topic, limit=6, chat=True, item_id=item, path=path)
    return result["passages"]


def search(root, course, query, *, exclude=None, limit=12, semantic=True):
    """Find cited course passages, optionally leaving out the current draft."""
    return _search(root, course, query, exclude=exclude, limit=limit, semantic=semantic)


def _search(root, course, query, *, limit, exclude=None, semantic=True, chat=False, item_id=None, path=None):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Enter a question or a search phrase.")
    if not isinstance(course, str) or not course:
        raise ValueError("Choose a course to search.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Choose a result limit between 1 and 100.")
    data = read_catalog(root)
    selected = select_course(data, course)
    if chat and selected["id"] != course:
        raise ValueError("Choose a course by its ID.")
    items = {item["id"]: item for item in data["items"]
             if item["course"] == selected["id"] and item["id"] != exclude
             and (item_id is None or item["id"] == item_id)
             and (not exclude or item["path"] != exclude)
             and item.get("moodle", {}).get("details", {}).get("visible") is not False}
    if item_id is not None and not items:
        raise ValueError("Choose a visible material in the selected course.")
    collected, coverage = collect(root, {selected["id"]: selected}, items.values())
    rows = []
    for row in collected:
        if row.location == "title":
            if items[row.item].get("asides"):
                items[row.item] = {**items[row.item], "title": row.text}
        elif (not exclude or row.path != exclude) and (path is None or row.path == path):
            rows.append(row)
    if chat:
        rows, ranked = _chat_rank(rows, query, items, limit)
    else:
        ranked = _rank(rows, _plain(query), semantic, items)

    # Prefer multiple sources over several nearly identical pages of one
    # source while keeping all direct hits ahead of expanded suggestions.
    seen, used, candidates = set(), set(), []
    for related, score, i in ranked:
        row = rows[i]
        key = _content(row.text)
        if key in seen:
            continue
        seen.add(key)
        source = (related, row.item)
        # Another strong remark can still outrank a weak hit in a new file.
        candidates.append((related, -score * (0.72 if source in used else 1), i))
        used.add(source)
    candidates.sort(key=lambda result: result[:2])
    selected_rows = {i for _, _, i in candidates[:limit]}
    passages = []
    for related, _, i in candidates[:limit]:
        row = _excerpt(rows, i, selected_rows) if chat else rows[i]
        passages.append({**asdict(row), "title": items[row.item]["title"], "course": selected["path"],
                         "related": related, "signal": _signal(row, items[row.item])})
    return {"passages": passages, "coverage": coverage}
