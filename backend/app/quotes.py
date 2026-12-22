import re
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass
from difflib import SequenceMatcher

from .sentences import sentence_ends
from .words import is_english, lacks_accents, same_word, without_accents


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[^\w\s]", " ", s)  # drop punctuation
    return re.sub(r"\s+", " ", s).strip()


GAP = re.compile(r"\[\s*(?:\.\.\.|…)\s*\]")  # "[...]" joins passages that are not adjacent


def verify_quote(quote: str, source_text: str, min_words: int = 6) -> bool:
    """True if the quote's words appear, in order, inside one passage of the source: a quote
    may not run across a "[...]" gap, since that text is not contiguous on the page."""
    q = normalize(quote)
    if len(q.split()) < min_words:
        return False
    return any(q in normalize(part) for part in GAP.split(source_text))


# ---- quote recovery ----
# Small models copy quotes almost, but not exactly: "1000" for "1,000", a dropped "the", two
# passages glued across "[...]". find_quote maps such a quote back to the exact source text,
# always within one passage. Any difference that could change the meaning (a number, a
# negation, a content word) means no match: the shown quote is always source text, never the
# model's version. The words that may differ are English. On a page in another language only
# accents and "1 000" may, since "cent" is a hundred in French and "on" is ten in Turkish.

_WORD = r"\d+(?:[.,]\d+)*|[^\W\d_]+"
_CURRENCY = "$€£¥₹₽₺₪₩"
# A minus sign stands right before a number and after a space or "(". The dash in 3-5 is none.
_TOKEN = re.compile(rf"{_WORD}|[%{_CURRENCY}]|(?<![\w)\]−–-])[−–-](?=[{_CURRENCY}]?\d)")
_SIGNS = {"%": "percent", "-": "minus", "−": "minus", "–": "minus"}
_ELLIPSIS = re.compile(rf"{GAP.pattern}|\.{{3,}}|…")  # where a model's quote skips text
NEGATIONS = frozenset("not no never nor neither none nobody nothing nowhere cannot without".split())
CONTRACTED = {"can": "can", "won": "will", "shan": "shall"}  # stems of can't, won't, shan't
ARTICLES = frozenset("a an the this that these those".split())
# Words a quote may drop or add without changing its meaning. Not "was" or "by" (was attacked by),
# nor "to" (fell to 5%).
FILLER = ARTICLES | frozenset("and also of in on for with as it its s which who very just".split())
MIN_RATIO = 0.8  # token similarity between the model's quote and the source span
MAX_NEAR_WORDS = 200  # a longer one that is no exact copy is a model that repeats itself
MAX_QUOTE_PARTS = 5  # pieces between "..." that are tried, longest first
MAX_SENTENCE_WORDS = 80  # a match grows to its whole sentence(s) up to this many words


@dataclass
class _Indexed:
    text: str  # NFC form of the source; spans index into it
    words: list[str]
    spans: list[tuple[int, int]]
    unit: list[int]  # sentence number of each word (sentences never cross a gap)
    chunk: list[int]  # passage number of each word, between "[...]" gaps
    english: bool  # accents are left out of `words`, and small differences are allowed


def _word(raw: str) -> str:
    w = _SIGNS.get(raw) or unicodedata.normalize("NFKC", raw).lower().replace("i\u0307", "i")
    return re.sub(r",(?=\d{3}(?!\d))", "", w)  # 1,000 -> 1000; 2.5 and 2,5 stay as they are


def _uncontract(words: list[str]) -> list[str]:
    """isn't -> is not, can't -> can not: the tokens "isn", "t" become "is", "not"."""
    out = list(words)
    for i in range(1, len(out)):
        if out[i] == "t" and out[i - 1].endswith("n") and len(out[i - 1]) > 2:
            out[i - 1], out[i] = CONTRACTED.get(out[i - 1], out[i - 1][:-1]), "not"
    return out


def _words(text: str) -> list[str]:
    raw = [_word(m.group()) for m in _TOKEN.finditer(unicodedata.normalize("NFC", text))]
    return _uncontract(raw)


def _index(source_text: str) -> _Indexed:
    text = unicodedata.normalize("NFC", source_text)
    matches = list(_TOKEN.finditer(text))
    words = _uncontract([_word(m.group()) for m in matches])
    english = is_english(words)
    chunk_cuts = [m.end() for m in GAP.finditer(text)]
    cuts = sorted(chunk_cuts + sentence_ends(text))
    return _Indexed(
        text=text,
        words=[without_accents(w) for w in words] if english else words,
        spans=[m.span() for m in matches],
        unit=[bisect_right(cuts, m.start()) for m in matches],
        chunk=[bisect_right(chunk_cuts, m.start()) for m in matches],
        english=english,
    )


def _quote_parts(quote: str) -> list[str]:
    """The whole quote, then its pieces around "..." / "[...]", longest first."""
    parts = [p for p in _ELLIPSIS.split(quote) if p.strip()]
    if len(parts) < 2:
        return [quote]
    return [quote] + sorted(parts, key=len, reverse=True)[:MAX_QUOTE_PARTS]


def _negations(words: list[str]) -> list[str]:
    return sorted(w for w in words if w in NEGATIONS)


def _replaceable(a: list[str], b: list[str], english: bool) -> bool:
    """True if quote words a in place of source words b cannot change the meaning."""
    if "".join(a) == "".join(b):  # "1 000" and "1000", "long term" and "longterm"
        parts = max(a, b, key=len)[1:]
        if any(p[0].isdigit() for p in a + b):
            return all(re.fullmatch(r"\d{3}(?:[.,]\d+)?", p) for p in parts)  # not "3-5", "35"
        return "cannot" in a + b or not NEGATIONS.intersection(a + b)  # not "not able", "notable"
    if len(a) != len(b):
        return False
    if not english:
        return all(lacks_accents(x, y) for x, y in zip(a, b, strict=True))
    return all(
        same_word(x, y) or ARTICLES.issuperset((x, y)) for x, y in zip(a, b, strict=True)
    )


def _droppable(words: list[str], start: int, end: int, english: bool) -> bool:
    """True if words[start:end], which only the quote or only the source has, mean nothing."""
    dropped = words[start:end]
    if all(w in _CURRENCY for w in dropped):
        return True  # "5 million" for "$5 million"; another symbol would be a replaced word
    if not english or not FILLER.issuperset(dropped):
        return False
    if dropped[0] == "s" and start > 0 and words[start - 1][0].isdigit():
        return False  # 1980s is not 1980
    return not (dropped[-1] == "a" and words[end : end + 1] in (["few"], ["little"]))


def _similarity(q: list[str], span: list[str], english: bool) -> tuple[float, float]:
    """How much of q and span agrees, first counting words in another spelling or form as equal,
    then without them. (0, 0) if any difference could change the meaning."""
    agreeing = 0
    matcher = SequenceMatcher(None, q, span, autojunk=False)
    for tag, a0, a1, b0, b1 in matcher.get_opcodes():
        if tag == "delete" and not _droppable(q, a0, a1, english):
            return 0.0, 0.0
        if tag == "insert" and not _droppable(span, b0, b1, english):
            return 0.0, 0.0
        if tag == "replace" and not _replaceable(q[a0:a1], span[b0:b1], english):
            return 0.0, 0.0
        if tag in ("equal", "replace"):
            agreeing += a1 - a0 + b1 - b0
    return agreeing / (len(q) + len(span)), matcher.ratio()


def _starts_too_late(src: _Indexed, i: int) -> bool:
    """The word before a quote that starts at word i turns its meaning around: "[Not] all the
    passengers were rescued", "[A] few countries agreed"."""
    if i == 0 or src.unit[i - 1] != src.unit[i]:
        return False
    before = src.words[i - 1]
    return before in NEGATIONS or (before == "a" and src.words[i] in ("few", "little"))


def _exact(q: list[str], src: _Indexed) -> tuple[int, int] | None:
    n = len(q)
    for i in range(len(src.words) - n + 1):
        if src.words[i : i + n] == q and src.chunk[i] == src.chunk[i + n - 1]:
            if not _starts_too_late(src, i):
                return i, i + n
    return None


def _units(src: _Indexed) -> list[tuple[int, int]]:
    """Word index ranges of each sentence."""
    bounds = [i for i in range(len(src.words)) if i == 0 or src.unit[i] != src.unit[i - 1]]
    return list(zip(bounds, bounds[1:] + [len(src.words)], strict=True))


def _near(q: list[str], src: _Indexed, min_words: int) -> tuple[int, int] | None:
    """Best span within 1-3 consecutive sentences that differs from q only in minor ways. Of two
    such spans the one with more words exactly as in q."""
    units = _units(src)
    best, best_ratio = None, 0.0
    for k in range(len(units)):
        for lo, hi in ((units[k][0], units[min(k + n, len(units)) - 1][1]) for n in (1, 2, 3)):
            if src.chunk[lo] != src.chunk[hi - 1]:
                break
            if 2 * (hi - lo) <= max(MIN_RATIO, best_ratio) * (len(q) + hi - lo):
                continue  # too short to reach the score, whatever its words are
            sm = SequenceMatcher(None, q, src.words[lo:hi], autojunk=False)
            blocks = [b for b in sm.get_matching_blocks() if b.size]
            if not blocks:
                continue
            # q's words before the first and after the last equal one stand for the source words
            # there: "Labor won" for "Labour won", but not "The deal was" for "No deal was".
            i = max(lo, lo + blocks[0].b - blocks[0].a)
            j = min(hi, lo + blocks[-1].b + len(q) - blocks[-1].a)
            if j - i < min_words or _starts_too_late(src, i):
                continue
            score, ratio = _similarity(q, src.words[i:j], src.english)
            if score > MIN_RATIO and ratio > best_ratio:
                best, best_ratio = (i, j), ratio
    return best


def _pieces(sm: SequenceMatcher, src: _Indexed) -> list[tuple[int, int, int]]:
    """Matching blocks (q start, source start, size), cut where they cross a "[...]" gap."""
    out = []
    for blk in sm.get_matching_blocks():
        a, b, end = blk.a, blk.b, blk.b + blk.size
        while b < end:
            stop = b
            while stop < end and src.chunk[stop] == src.chunk[b]:
                stop += 1
            out.append((a, b, stop - b))
            a, b = a + stop - b, stop
    return out


def _glued(q: list[str], src: _Indexed, min_words: int) -> tuple[int, int] | None:
    """q joins text from different passages, which often overlap ("seen with the [...] seen
    with the naked eye"). Return q's longest piece within one passage that keeps all of q's
    negations, so the shown quote never runs across a gap."""
    sm = SequenceMatcher(None, q, src.words, autojunk=False)
    pieces = [p for p in _pieces(sm, src) if p[2] >= 3]
    covered = {i for a, _, n in pieces for i in range(a, a + n)}
    filler = FILLER if src.english else frozenset()
    if len(pieces) < 2 or not filler.issuperset(w for i, w in enumerate(q) if i not in covered):
        return None
    pairs = zip(pieces, pieces[1:], strict=False)
    if any(src.chunk[x[1] + x[2] - 1] == src.chunk[y[1]] for x, y in pairs):
        return None  # a gap inside one passage means the model skipped real text
    keep = [
        p
        for p in pieces
        if p[2] >= min_words
        and _negations(q[p[0] : p[0] + p[2]]) == _negations(q)
        and not _starts_too_late(src, p[1])
    ]
    if not keep:
        return None
    _, start, size = max(keep, key=lambda p: p[2])
    return start, start + size


def _display(src: _Indexed, i: int, j: int) -> str | None:
    """Source text of words i..j, grown to whole sentences, plus adjacent punctuation such as $, %
    or closing quotes. None if a very long sentence would lose a "not" that way."""
    lo, hi = i, j
    while lo > 0 and src.unit[lo - 1] == src.unit[i]:
        lo -= 1
    while hi < len(src.words) and src.unit[hi] == src.unit[j - 1]:
        hi += 1
    if hi - lo <= MAX_SENTENCE_WORDS:
        i, j = lo, hi
    elif NEGATIONS.intersection(src.words[lo:i] + src.words[j:hi]):
        return None
    elif j - lo <= MAX_SENTENCE_WORDS:
        i = lo  # what comes first often says how to read the rest: "The minister denied that"
    text, start, end = src.text, src.spans[i][0], src.spans[j - 1][1]
    for _ in range(3):
        if start > 0 and _is_punct(text[start - 1]):
            start -= 1
        if end < len(text) and _is_punct(text[end]):
            end += 1
    return " ".join(text[start:end].split())


def _is_punct(c: str) -> bool:
    return not (c.isspace() or c.isalnum())


def find_quote(
    quote: str, source_text: str, min_words: int = 6, min_words_number: int = 4
) -> str | None:
    """Return the exact source text the model's quote stands for, or None if there is none.
    Tries an exact word match, then a near match within a sentence, then glued chunks; for a
    quote with "..." it also tries each piece, longest first. A quote with a number (a table
    row such as "15 April 1912 | sank") may be shorter, but must then match exactly."""
    src = _index(source_text)
    if not src.words:
        return None
    for part in _quote_parts(quote):
        q = [without_accents(w) if src.english else w for w in _words(part)]
        size = len(re.findall(_WORD, part))  # without signs such as % and $
        has_number = any(c.isdigit() for w in q for c in w)
        if size < (min_words_number if has_number else min_words):
            continue
        span = _exact(q, src)
        if span is None and min_words <= size and len(q) <= MAX_NEAR_WORDS:
            span = _near(q, src, min_words) or _glued(q, src, min_words)
        text = _display(src, *span) if span else None
        if text and verify_quote(text, source_text, min(size, min_words)):  # belt and braces
            return text
    return None
