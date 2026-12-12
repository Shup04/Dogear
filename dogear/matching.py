"""Find evidence in individual passages, never by averaging a whole textbook."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from math import log
import re
import unicodedata

from .materials import Passage


# Academic boilerplate is useful for finding a remark, but poor evidence that
# two files concern the same subject.
_COMMON = set("""
    about above after again against all also and any are around because been before being below between
    both but can cannot could did does doing done down during each either even every few for from further
    get give given going had has have having here how into its just know let like make many may might more
    most much must need not now off once only other our out over own same should some such than that the
    their them then there these they this those through too under until use used using very want was way
    were what when where which while who why will with would you your
    answer assignment chapter class click complete content copyright course date day deadline definition
    department discuss due edition email end exam examination example exercise explain feedback file final
    find first following format grade grading group help homework important include information instruction
    instructor introduction lab laboratory last late lecture link list mark material method midterm moodle name next
    note number one online open overview page part pdf point practice previous problem project question
    quiz read reading report required resource result review school second section see set show slide
    solution start status student study submission submit submitted summary table test text textbook time title
    teacher today topic total transcript two unit university upload value week work write www http https com
""".split())
_WORDS = re.compile(r"[^\W_]+")
_NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()
_REFERENCE = re.compile(
    r"(?<![^\W_])(lab(?:oratory)?|assignment|homework|quiz|midterm|project|exam|worksheet|tutorial|lecture)"
    r"[\s_-]*(?:(?:number|no\.?|#)[\s_-]*)?(\d+(?:\.\d+)*[a-z]?|" + "|".join(_NUMBERS) + r")(?![^\W_]|\.\d)"
)
_SIGNAL = re.compile(
    r"\b(?:aside|exam(?:s|ination)?|midterms?|finals?|tests?|quizzes|quiz|deadlines?|extension|"
    r"due|instead|correction|clarification|changed?|skip|ignore|omit|except|only|optional|"
    r"remember|important|won['’]t|don['’]t need|not (?:required|covered|on)|"
    r"(?:will|won't|not) (?:be )?(?:test|grad|mark)ed|assignment|focus on|lab \d+)\b", re.I
)
_TIME = re.compile(r"\b\d{1,2}:\d{2}\b")
_CITATION = re.compile(r"\]\(#dogear=[^\s)]*\)", re.I)
_SCOPE = re.compile(r"\(Scope unspecified in the transcript\)|\((?:Stated scope|Likely scope from context) — ")


def source_text(text):
    """Ignore generated link syntax and scope labels, retaining the actual subject."""
    if "](#" in text:
        text = _CITATION.sub("]", text)
    return _SCOPE.sub("", text) if "(" in text else text


def remark(row, item):
    """A review cue, not a claim about what the instructor meant."""
    if item.get("asides") and row.location.startswith("Remarks ·"):
        return True
    if row.location == "title" or not (item["kind"] == "note" or _TIME.search(row.location)
                                       or "speaker notes" in row.location):
        return False
    text = source_text(row.text)
    return bool(_SIGNAL.search(text) or _REFERENCE.search(text.casefold()))


def _words(text):
    for token in _WORDS.findall(text):
        if len(token) > 4 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is", "as")):
            token = token[:-1]
        if len(token) >= 3 and token.isalpha() and token not in _COMMON:
            yield token


def _references(text):
    for kind, number in _REFERENCE.findall(text):
        if number in _NUMBERS:
            number = str(_NUMBERS.index(number))
        if kind == "laboratory":
            kind = "lab"
        major, sep, minor = number.partition(".")
        yield f"#{kind} {major.lstrip('0') or '0'}{sep}{minor}"


@dataclass(frozen=True, slots=True)
class Match:
    source: Passage
    target: Passage
    reason: str
    score: float
    possible: bool
    cue: bool

    @property
    def code(self):
        sides = sorted((p.item, p.location, p.path, p.text) for p in (self.source, self.target))
        return sha256(json.dumps(sides).encode()).hexdigest()[:12]


def _compare(a, b, shared, weights, *, cue, same_course):
    """Numbered references need a matching title. Mere class membership scores nothing."""
    if a.location == b.location == "title":
        return None
    named = sorted(key[1:] for key in shared if key.startswith("#"))
    if named and same_course and (a.location == "title") != (b.location == "title"):
        return Match(a, b, f"Mentions {named[0]}", 100 + 10 * cue, False, cue)
    phrases = sorted((key for key in shared if " " in key and not key.startswith("#")),
                     key=lambda key: (-weights[key], key))
    terms = sorted((t for t in shared if " " not in t), key=lambda t: (-weights[t], t))
    if not terms and not phrases:
        return None
    # Cap the reward for long passages. A brief exception can outrank several
    # pages repeating the same vocabulary.
    strength = sum(weights[t] for t in terms[:5]) + 2 * sum(weights[t] for t in phrases[:2])
    strong = (cue or (phrases and weights[phrases[0]] >= 0.95 and strength >= 4)
              or (len(terms) >= 3 and strength >= 5))
    reason = "Related terms · " + ", ".join(phrases[:2] or terms[:5])
    return Match(a, b, reason, strength + 5 * cue, not strong, cue)


def matches(rows, items, primary, focus=None):
    """Use an inverted index, with one comparison per plausible passage pair."""
    keys, cues = [], []
    postings = defaultdict(list)
    documents = defaultdict(set)
    for i, row in enumerate(rows):
        text = unicodedata.normalize("NFKC", source_text(row.text)).casefold()
        words = list(_words(text))
        pairs = {a + " " + b for a, b in zip(words, words[1:]) if a != b}
        keys.append(set(words).union(pairs, _references(text)))
        cues.append(remark(row, items[row.item]))
        for key in keys[-1]:
            postings[key].append(i)
            documents[key].add(row.item)
    # Downweight terms repeated in many different files, and avoid quadratic
    # scans of ubiquitous words. Search and remark review bypass this filter.
    weights = {}
    repeated = {}
    named_titles = {}
    single = set()
    for key, ids in documents.items():
        if len(ids) < 2:
            continue
        if key.startswith("#"):
            weights[key] = 1
            named_titles[key] = [i for i in postings[key] if rows[i].location == "title"]
            continue
        if len(ids) > max(6, len(items) // 5):
            continue
        if len(postings[key]) > max(24, min(100, len(rows) // 50)):
            # A textbook can repeat a topic hundreds of times. Still compare
            # those passages with short documents and individual remarks.
            occurrences = Counter(rows[i].item for i in postings[key])
            special = [i for i in postings[key] if cues[i] or occurrences[rows[i].item] <= 4]
            if not special:
                continue
            repeated[key] = special
        weights[key] = max(1 if len(items) <= 8 else 0.1, 0.5 + log(max(4, len(items) ** 0.6) / len(ids)))
        if " " in key or (len(key) >= 7 and len(ids) <= 3 and len(postings[key]) <= 8):
            single.add(key)
    for index, features in enumerate(keys):
        keys[index] = {key for key in features if key in weights}
    priority = {"assignment": 0, "note": 1, "resource": 2}

    def order(row):
        item = items[row.item]
        return item["course"] != primary, priority[item["kind"]], row.item

    for i, row in enumerate(rows):
        if (focus and row.item != focus) or (not focus and items[row.item]["course"] != primary):
            continue
        # A common single word is not a lead. Compare passages sharing a
        # phrase or two words, but also look for one rare word or a short cue.
        seen = set()
        hits = set()
        for key in keys[i]:
            positions = postings[key]
            if key in named_titles:
                hits.update(positions if row.location == "title" else named_titles[key])
                continue
            if key in repeated:
                hits.update(positions if i in repeated[key] else repeated[key])
                continue
            if key in single or cues[i]:
                hits.update(positions)
            else:
                hits.update(j for j in positions if j in seen or cues[j])
            seen.update(positions)
        for j in hits:
            other = rows[j]
            if row.item == other.item:
                continue
            lecture = items[row.item].get("asides")
            if lecture and lecture == items[other.item].get("asides"):
                continue
            if not focus and j < i and items[other.item]["course"] == primary:
                continue
            common = keys[i] & keys[j]
            if len(common) == 1:
                key = next(iter(common))
                if " " not in key and (len(key) < 6 or weights[key] < 0.95):
                    continue
            a, b = row, other
            if not focus and order(b) < order(a):
                a, b = b, a
            match = _compare(a, b, common, weights, cue=cues[i] or cues[j],
                             same_course=items[a.item]["course"] == items[b.item]["course"])
            if match:
                yield match
