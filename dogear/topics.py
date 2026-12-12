"""Sparse, local topic vectors for the overview. Every edge needs two real passages."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import log, sqrt
import re
from unicodedata import normalize

from .matching import Match, _references, _words, remark, source_text
from .materials import Passage

# Ignore recurring LMS chrome, textbook notices and delivery instructions.
_BOILERPLATE = set("""
    able absence accepted activity additional affect afternoon almost already another april archived
    assessment attach attached attachment attempt attendance august available based bc brightspace
    british building button campus canada cengage closed college columbia common completed condition
    contact copy copying corporation cover criteria curriculum december deemed deliverable detail
    different digital doc document docx doe download downloaded dropbox duplicated editorial education
    eight eleven ensure entire etc evening everyone everything extension extra faculty fall february
    feel fifth figure filename finish firstly firstname five folder follow four fourth free friday full
    general graded grader guideline hand handin hill hour html inc includes including individual inside
    integrity january john july june kamloops label lastname lecturer lesson library licensing limited
    login ltd main march mcgraw message module monday morning mytru naming needed new nine november
    october office opened option original others outline overall overdue paper pass pearson penalty per
    percentage permission phone please policy portal posted pptx preferred prepare prepared prerequisite
    presentation press print printed professor provide provided public publisher publishing purpose
    rationale refer regulations related remaining remove reproduction requested reserve reserved right
    rights river room rubric saturday say scanned schedule scored semester sent september seven shall
    share shared signed single six sons spring staff successful summer sunday suppressed suppression
    surname syllabus take taken task template ten third thompson thomson three thursday times tomorrow
    tru tuesday twelve type version via video view wednesday welcome whole wiley winter within word
    worksheet written yesterday zip
""".split())
_NOISE = re.compile(
    r"(?:(?:©|copyright)\s*(?:©|\(c\))?.{0,95}?(?:all rights reserved\.?|$)|"
    r"may not be (?:copied|scanned).{0,240}|(?:third.party )?content may be suppressed.{0,210}|"
    r"further rights restrictions|https?://\S+|(?<![\w.+-])[\w.+-]+@[\w.-]+)", re.I)
_META = re.compile(
    r"^(?:name|type|course|moodle|updated|activity|url|status|modified|archived|available|opened|closed|due)\s*:"
    r"|(?:graded (?:on|by)|last modified|time remaining|submission status|grading status|attempt number|"
    r"assignment (?:is |was )?(?:overdue|submitted)|(?:submission|feedback) comments|academic integrity|"
    r"faculty of|course (?:outline|syllabus)|credit hours|instructor information)", re.I)
_TOKEN = re.compile(r"[^\W_]+")


def _keys(text):
    clean = normalize("NFKC", _NOISE.sub(" ", source_text(text))).casefold()
    words = {word for word in _words(clean) if len(word) <= 32 and word not in _BOILERPLATE}
    # Require adjacent *original* words in labels. Removing stop words before
    # pairing them can turn unrelated parts of a sentence into a false phrase.
    tokens = _TOKEN.findall(clean)
    allowed = words | {w + "s" for w in words}
    pairs = {a + " " + b for a, b in zip(tokens, tokens[1:])
             if a != b and a in allowed and b in allowed and len(a) + len(b) >= 8}
    return words | pairs


@dataclass
class _Document:
    course: str
    title: Passage
    terms: dict
    citations: dict
    references: dict
    cues: set


def _document(rows, item, anchors):
    counts, citations, references, cues = Counter(), {}, {}, set()
    title = rows[0]
    title_keys = _keys(title.text)
    for row in rows:
        cue = remark(row, item)
        if row is not title and not cue and _META.search(row.text):
            continue
        if cue:
            cues.add(row)
        for name in _references(source_text(row.text).casefold()):
            if name not in references or (cue and references[name] is not title and references[name] not in cues):
                references[name] = row
        features = title_keys if row is title else _keys(row.text)
        # Titles help rank, but a source passage is better evidence for the reader.
        priority = 0 if row is title else 1 + cue + (12 <= len(row.text) <= 400) * 0.4
        for feature in features:
            counts[feature] += 3 if row is title else 1
            if feature not in citations or priority > citations[feature][0]:
                citations[feature] = priority, row
    # Repeated page furniture can be rarer across courses than the subject.
    if len(rows) >= 15:
        for word, count in list(counts.items()):
            if count > len(rows) * 0.52 and word not in title_keys and word not in anchors:
                counts.pop(word)
    # A one-off remark can be the only reason one page of a long textbook
    # matters. Retain vocabulary from course titles and short lecture cues.
    for word in anchors.intersection(counts):
        counts[word] += 4
    terms = dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:350])
    return _Document(item["course"], title, terms, {k: citations[k][1] for k in terms}, references, cues)


def _vectors(docs):
    """Sublinear term frequency and inverse document frequency with a phrase bonus."""
    size = len(docs)
    df = Counter(word for doc in docs.values() for word in doc.terms)
    common = max(7, min(90, int(size * 0.16)))
    vectors = {}
    for key, doc in docs.items():
        weights = {}
        for feature, count in doc.terms.items():
            if df[feature] > common:
                continue
            idf = 1 + log((size + 1) / (1 + df[feature]))
            weights[feature] = (1 + log(count)) * idf * (1.4 if " " in feature else 1)
        ranked = sorted(weights, key=lambda f: (-weights[f], f))
        top = [f for f in ranked if df[f] > 1][:80]
        # Include distinctive unshared vocabulary in the denominator. Two
        # unrelated documents rarely share their whole subject vocabulary.
        unique = [f for f in ranked if df[f] == 1][:40]
        length = sqrt(sum(weights[f] ** 2 for f in top + unique))
        vectors[key] = {f: weights[f] / length for f in top}
    return vectors


def _evidence(a, b, common, affinity, features):
    cross = a.course != b.course
    pair = a.citations[common[0]], b.citations[common[0]]
    if pair == (a.title, b.title):
        return
    x, y = pair
    # The quoted passages must support the label, including cross-course matches.
    for row in pair:
        if row not in features:
            features[row] = _keys(row.text)
    shared = features[x] & features[y]
    shared_keys = [w for w in common if w in shared]
    phrases = [w for w in shared_keys if " " in w]
    terms = [w for w in shared_keys if " " not in w]
    if cross:
        if not phrases or len(set(_words(" ".join(shared_keys)))) < 3 or affinity < 0.13:
            return
    elif not phrases and (len(terms) < 3 or affinity < 0.095):
        return
    if not shared_keys or affinity < 0.055:
        return
    label = phrases[:1] or terms[:3]
    cue = x in a.cues or y in b.cues
    return Match(x, y, "Shared topic · " + ", ".join(label),
                 min(0.99, affinity + 0.1 * bool(phrases) + 0.08 * cue), False, cue)


def _pair(a, b, va, vb, shared, features):
    if a.course == b.course:
        for ref in sorted(a.references.keys() & b.references.keys()):
            x, y = a.references[ref], b.references[ref]
            if (x is a.title) != (y is b.title):
                return Match(x, y, f"Mentions {ref[1:]}", 1.0, False, x in a.cues or y in b.cues)
    words = sorted(shared, key=lambda w: (-va[w]*vb[w], w))
    if not words:
        return
    affinity = sum(va[w] * vb[w] for w in words)
    if affinity < 0.055:
        return
    # Try alternate excerpts when the strongest feature only appears in headings.
    for i in range(min(4, len(words))):
        result = _evidence(a, b, words[i:] + words[:i], affinity, features)
        if result:
            return result


def describe(items, rows):
    by_item = defaultdict(list)
    anchors = set()
    for row in rows:
        by_item[row.item].append(row)
        if row.location == "title" or (len(row.text) <= 360 and remark(row, items[row.item])):
            anchors.update(w for w in _keys(row.text) if " " in w)
    return {key: _document(group, items[key], anchors) for key, group in by_item.items()}


def infer(items, docs):
    """Compare only neighbors that share specific features."""
    vectors = _vectors(docs)
    terms, refs = defaultdict(list), defaultdict(list)
    priority = {"assignment": 0, "note": 1, "resource": 2}
    matches, features = [], {}
    for key in sorted(docs, key=lambda k: (priority[items[k]["kind"]], k)):
        doc, vector = docs[key], vectors[key]
        peers = Counter()
        for feature, weight in vector.items():
            for other in terms[feature]:
                peers[other] += weight * vectors[other][feature]
            terms[feature].append(key)
        named = set()
        for ref in doc.references:
            names = refs[doc.course, ref]
            named.update(names)
            names.append(key)
        for peer in sorted(named | {p for p, v in peers.items() if v >= 0.055}):
            if items[key].get("asides") and items[key]["asides"] == items[peer].get("asides"):
                continue
            other = vectors[peer]
            shared = other.keys() & vector.keys()
            match = _pair(docs[peer], doc, other, vector, shared, features)
            if match:
                matches.append(match)
    return sorted(matches, key=lambda m: (-m.score, m.source.item, m.target.item))
