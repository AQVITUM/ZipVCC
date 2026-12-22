"""Bounded passage retrieval over sanitized archive text. No persisted query state."""
from collections import Counter
import heapq
import math
import re


COMMON = frozenset("""
    the and that this what how where which with for from please continue
    redacted sensitive content omitted und der die das mit für bitte weiter
    check original earlier previous again about does was can you our did have there before
    find show tell give inspect investigate explain any are were when why who will should would could
    e.g i.e wer wie wann welche welchen welches wo von wem wir ich hatten kam
    its their they former latter now properly recent newest latest current currently last still remind need use using
    """.split())
GENERAL = frozenset("""
    work version status result report issue problem error fail test tests
    help new update run command code file project build change commit compact rule rules
    """.split())
DIRECTIVE = re.compile(
    r"(?i)\b(?:must|never|always|only|no|do not|don['’]t|keep|preserve|avoid|remember|"
    r"decision|decided|agreed|pending|todo|still need|before you|until|instead|actually|correction|change of plan|cancel|"
    r"nie|immer|nur|nicht|muss|müssen|behalten|stattdessen|korrektur)\b"
)
CORRECTION = re.compile(
    r"(?i)\b(?:correction|actually|instead|change of plan|from now on|no longer|replac(?:e|es|ed)|"
    r"supersed(?:e|es|ed)|revok(?:e|ed)|cancel(?:led|ed)?|stattdessen|korrektur|nicht mehr)\b"
)
DECISION = re.compile(r"(?i)\b(?:decision|decided|switch to)\b|^\s*(?:please\s+)?use\b")
HISTORY = re.compile(
    r"(?i)\b(?:before|previous\w*|earlier|original\w*|initial\w*|first|formerly|history|compare|both|all|"
    r"each|every|used to|früher|vorher)\b"
)
REFERENCE = re.compile(r"(?i)\b(?:it|its|they|their|former|latter|that one|the same|this one|that project|that file)\b")
OUTCOME = re.compile(
    r"(?i)\b(?:installed|verified|trusted|delivered|passed|failed|fixed|deployed|running|"
    r"completed|confirmed|success(?:fully)?|exit[ _]?(?:code)?\s*[:=]?\s*\d+)\b"
)
VERSION = re.compile(r"v?(\d+(?:\.\d+)+)")
HASH = re.compile(r"[a-f0-9]{7,40}")
TOKEN = re.compile(r"(?:--)?\w+(?:[./\\-]\w+)*")
QUESTION_LABEL = re.compile(
    r"""(?im)(?:^|(?<=\?\s))[ \t#>*-]*[\[("'`]?"""
    r"""(?:q(?:uestion)?[ \t]*#?\d+|questions?|\d{1,3})["'`*]*"""
    r"(?=[:)\]]|\.(?!\w)|[ \t]+[-–—(\[])"
)
FORMAT_LINE = re.compile(
    r"(?im)^[ \t#>*-]*(?:(?:answer|output|response) (?:format|schema):|"
    r"(?:return|respond|reply|answer) (?:only )?(?:with |in |as )?(?:a )?json\b).*"
)
FORMS = {
    "compact": r"compact(?:s|ed|ing|ions?)?",
    "deploy": r"deploy(?:s|ed|ing|ments?)?",
    "install": r"install(?:s|ed|ing|ations?)?",
    "recover": r"recover(?:s|ed|ing|y)?",
    "fix": r"fix(?:es|ed|ing)?",
    "deliver": r"deliver(?:s|ed|ing|y|ies)?",
    "agree": r"agree(?:s|d|ment)?",
    "fail": r"fail(?:s|ed|ing|ures?)?",
    "instruction": r"instructions?",
    "owner": r"owners?",
    "chose": r"chosen?",
    "decide": r"decide[ds]?",
    "purchase": r"purchase[ds]?",
    "select": r"select(?:s|ed|ing)?",
    "prefer": r"prefer(?:s|red)?",
}

# Keep the original term as one scoring unit even when several synonyms match.
CONCEPTS = (
    ("rollback", "reversal", "revert"), ("instruction", "checklist", "procedure"),
    ("deploy", "rollout"), ("deadline", "due"), ("owner", "responsible", "owns"),
    ("choose", "chose", "decide", "select"), ("price", "cost"), ("purchase", "buy", "bought"),
    ("location", "venue"), ("preference", "prefer", "favorite"),
    ("fix", "repair"), ("remove", "delete"), ("blocker", "obstacle"),
)
ALIASES = {word: group for group in CONCEPTS for word in group}


def sample(text):
    return text if len(text) <= 4096 else text[:2048] + " " + text[-2048:]


def terms(text):
    # A question label or answer placeholder would otherwise force an identifier match.
    text, labeled = QUESTION_LABEL.subn(" ", sample(text))
    if labeled:
        text = FORMAT_LINE.sub("", text)
    # Keep punctuation inside identifiers and separate Han nouns from kana particles.
    text = re.sub(r"(?<=[一-龯])[ぁ-ゟ]+", " ", text)
    words = set()
    for raw in TOKEN.findall(text):
        word = raw.lower()
        if labeled and word in ("not_stated", "not_provided", "not_specified"):
            continue
        if not (3 <= len(word) <= 160 or len(word) == 2 and raw.isupper()) or word in COMMON:
            continue
        if version := VERSION.fullmatch(word):
            word = version[1]
        elif word.isalpha():
            word = next((base for base, pattern in FORMS.items() if re.fullmatch(pattern, word)), word)
        words.add(word)
    return sorted(words, key=lambda w: (identifier(w), w not in GENERAL, len(w), w), reverse=True)[:8]


def identifier(word):
    return (word.startswith("--") or any(c in word for c in "./_\\")
            or any(c.isdigit() for c in word) or bool(HASH.fullmatch(word)))


def live_hint(text):
    """Fixed guidance only. Historical content cannot supply commands or current status."""
    text = sample(text).lower()
    recent = re.search(r"\b(now|currently|current|latest|newest|recent|last|still|live|aktuell|jetzt)\b", text)
    if re.search(r"\b(compact(?:ion|ed)?|reset|handoff)\b", text) and (
            recent or re.search(r"\b(did|succeeded|successful|delivered|worked)\b", text)):
        return (" For current state, verify live when allowed. Check this thread's latest compaction "
                "against vcc/checks/$CODEX_THREAD_ID.json and check requested versions against the active install.")
    state = re.search(r"\b(status|version|build|running|active|installed|deploy\w*|rollout|service|"
                      r"branch|main|release|ci|tests?)\b", text)
    question = re.search(r"\b(is|are|which|what)\b.{0,60}\b(installed|running|deployed|online|up to date|status)\b"
                         r"|\b(are we on|version are we|version is active)\b", text)
    if (recent and state) or question:
        return " For current state, verify live against the active installation or service when allowed."
    return ""


def pattern(term):
    token = FORMS.get(term, re.escape(term))
    if VERSION.fullmatch(term):
        return rf"(?<!\d\.)\bv?{token}\b"
    if HASH.fullmatch(term) and not term.isdigit():
        token += r"[a-f0-9]*"
    # A backup named file.py.bak is not evidence about file.py.
    if term.startswith("--"):
        return rf"(?<![\w-]){token}(?![\w-])"
    suffix = r"(?!\.\w)" if "." in term else ""
    return rf"(?<!\w){token}(?!\w){suffix}"


def index_terms(words):
    """Expand only spare slots in the eight existing index probes."""
    return list(dict.fromkeys([*words, *(alt for w in words for alt in ALIASES.get(w, ()))]))[:8]


def subjects(text, words):
    # Keep mention order for references to the former or latter of two names.
    names = {}
    for raw in TOKEN.findall(sample(text)):
        word = raw.lower()
        if version := VERSION.fullmatch(word):
            word = version[1]
        if word in words and (identifier(word) or (
                raw[0].isupper() and word not in GENERAL and not DIRECTIVE.fullmatch(word)
                and word not in ("review", "compare", "discuss", "let", "consider", "look"))):
            names[word] = None
    return list(names)


def reference(prompt, words):
    if 0 < len(words) <= 4:
        prompt = sample(prompt)
        match = REFERENCE.search(prompt)
        if match and not subjects(prompt, words):
            return match[0].lower()


def followup(words, previous, reference):
    """Require both the prior user subject and a matching attribute."""
    names = subjects(previous, terms(previous))
    if reference in ("former", "latter"):
        if len(names) != 2:
            return [], None
        names = [names[0 if reference == "former" else 1]]
    if len(names) == 1 and names[0] not in words:
        return [names[0], *words], names[0]
    # Without a subject, a bare attribute can pull in an unrelated decision.
    if len(words) == 1 or all(w in ALIASES or w in GENERAL for w in words):
        return [], None
    return words, None


def covered(words, text):
    """A single common subject or an earlier question is insufficient evidence."""
    specific = set(words) - GENERAL
    return ("?" not in text and len(specific) >= 2
            and all(any(re.search(pattern(t), text, re.I) for t in ALIASES.get(w, (w,))) for w in specific))


BOUNDARY = re.compile(r"\n+|(?<=[.!?])\s+")


def passage(text, start, end):
    """Prefer whole sentences or code lines. Clip long lines at whitespace."""
    if len(text) <= 260:
        return 0, text
    left = max(0, start - 96, end - 260)
    if left:
        edge = BOUNDARY.search(text, left, start)
        space = text.find(" ", left, start)
        if edge:
            left = edge.end()
        else:
            left = space + 1 if space >= 0 else start
    right = left + 260
    if right < len(text):
        breaks = [m.start() for m in BOUNDARY.finditer(text, end, right)]
        right = breaks[-1] if breaks else max(end, text.rfind(" ", end, right))
    return left, text[left:right].rstrip()


def ranked(rows, terms, *, live=False, handoff=False, anchor=None, historical=False):
    """Rank the best passage per row with BM25-style weights over this candidate pool."""
    if not terms:
        return []
    # Do not let a synonym duplicate an explicit term or count as a second concept.
    patterns = {}
    seeds = {}
    for term in terms:
        variants = (term,) if term == anchor else ALIASES.get(term, (term,))
        if any(other in patterns for other in variants):
            continue
        patterns[term] = re.compile("|".join(map(pattern, variants)), re.I)
        seeds[term] = variants
    terms = list(patterns)
    ids = {t for t in terms if identifier(t)}
    # When a filename and a line number are present, never match on the number alone.
    ids = {t for t in ids if not t.isdigit()} or ids
    specific = set(terms) - GENERAL
    documents = Counter()
    candidates = []
    newest = total = 0
    for line, role, text in rows:
        total += 1
        newest = max(newest, line)
        # Bound work for repeated terms in a single large tool log.
        windows = {}
        matched = set()
        lower = text.lower() if text.isascii() else None
        for term, regex in patterns.items():
            if lower is not None and term.isascii() and not any(w in lower for w in seeds[term]):
                continue
            for i, match in enumerate(regex.finditer(text)):
                matched.add(term)
                left, excerpt = passage(text, *match.span())
                windows.setdefault(left, (excerpt, match.start()))
                if len(text) <= 260:
                    break
                if i == 2:
                    # Include the final outcome when a log repeats the same label many times.
                    tail = list(regex.finditer(text, max(match.end(), len(text) - 1024)))
                    if tail:
                        left, excerpt = passage(text, *tail[-1].span())
                        windows.setdefault(left, (excerpt, tail[-1].start()))
                    break
        if windows:
            documents.update(matched)
            candidates.append((line, role, windows))
    weights = {t: (1 + math.log((total + 1) / (documents[t] + 0.5))) *
               (2 if t in ids else 0.35 if t in GENERAL else 1) for t in terms}

    def scores():
        for line, role, windows in candidates:
            best = None
            for left, (excerpt, focus) in windows.items():
                counts = {t: n for t, rx in patterns.items() if (n := len(rx.findall(excerpt)))}
                if not counts or (ids and not ids.intersection(counts)):
                    continue
                if anchor and (anchor not in counts or len(counts) == 1):
                    continue
                evidence = bool(OUTCOME.search(excerpt))
                correction = role == "user" and not historical and CORRECTION.search(excerpt)
                decision = role == "user" and DIRECTIVE.search(excerpt)
                # A single short project name is a weak match for a multi-term question.
                if not handoff and not ids and len(specific) > 1 and len(counts) == 1:
                    word = next(iter(counts))
                    if word in ALIASES or len(word) < 8 and word.isascii():
                        continue
                if counts.keys() <= GENERAL and (specific or len(counts) < 2 or not (decision or evidence)):
                    continue
                norm = 0.6 + 0.6 * len(excerpt) / 200
                score = sum(weights[t] * 2.2 * n / (n + norm) for t, n in counts.items())
                score *= 2.5 if correction else 1.7 if decision else 1.3 if evidence else 1
                if any(t in ALIASES and not re.search(pattern(t), excerpt, re.I) for t in counts):
                    score *= 0.85
                if live:
                    score *= 1 + line / max(1, newest)
                    if role not in ("user", "assistant") and evidence:
                        score *= 1.2
                # Give explicit, on-topic user corrections precedence over older decisions.
                complete = counts.keys() >= specific and (len(specific) >= 2 or bool(ids))
                revision = (role == "user" and complete and not historical and "?" not in excerpt
                            and bool(correction or DECISION.search(excerpt)))
                if best is None or score > best[0]:
                    best = score, line, left, excerpt, focus, revision
            if best:
                yield best

    top = heapq.nlargest(3 if handoff else 32, scores())
    if not handoff:
        revised = max((hit[1] for hit in top if hit[-1]), default=0)
        if revised:
            top = [hit for hit in top if hit[1] >= revised]
    return [(line, start, text, focus) for score, line, start, text, focus, _ in top
            if handoff or score >= 0.55 * top[0][0]]


def signature(text):
    """Fold cosmetic differences and repeated retry suffixes, preserving order and changed facts."""
    text = re.sub(r"(?im)\s+(retry|attempt)\s+#?\d+\.?$", "", text)
    return tuple(re.findall(r"\w+(?:[.-]\w+)*|[^\w\s.,:;]", text.lower()))
