"""Where sentences end. Shared by the choice of passages and the quote check, so that neither cuts
"no evidence, the U.S. agency said, that ..." after "U.S."."""

import re
from bisect import bisect_right
from typing import NamedTuple

from .words import DENIALS, NEGATIONS, is_english

# A footnote mark after the full stop: [1], [a], [[1]](https://...#cite_note-1)
_NOTE = r"\[\\?\[?[^\[\]\n\\]{1,30}\\?\]?\](?:\([^()\s]*(?:\([^()\s]*\)[^()\s]*)?\))?"
# Never starts inside a run of dots, so that the time grows with the length and not its square.
_END = re.compile(
    rf"((?<![.!?])[.!?]++[\"'”’)\]]*+)(?:{_NOTE})*+(?=\s)"
    r"|([।॥۔؟。！？]++[\"'”’)\]」』]*+)|\n\s*+"
)
_NEXT = re.compile(r"\s*(\S)")
# Before a full stop: an initial (U.S., p.m., but not 20 °C) or a common short form.
_SHORT_FORM = re.compile(
    r"\b(?:(?<!°)[^\W\d_]|[JS]r|Mrs?|Ms|Messrs|Dr|Prof|Rev|Hon|St|Mt|Ft|Sens?|Reps?|Gov|Govt|Pres"
    r"|Dept|Hosp|Mass|Mgr|govt|Gen|Maj|Adm|Lt|Col|Capt|Sgt|Supt|Det|Sec"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec"
    r"|No|Nr|Rs|vs|al|approx|ca|Inc|Ltd|Co|Corp|Bros|Univ)$"
)
_SHORT_BEFORE_NUMBER = re.compile(r"(?i)\b(?:art|ch|cap|fig|max|min|pp|sec|vol|§)$")
_SHORT_WORD = re.compile(r"\b(?:\w{1,3}|\d+)$")  # perhaps a short form if a small letter follows
_GERMAN_DATE = re.compile(r"\b\d\d?\.\s+(?:J[aä]n|Feb|Mär|Apr|Mai|Ju[nl]|Aug|Sep|Okt|Nov|Dez|Jahr)")
# On pages in other languages also "die 3. Impfung", "Karl III." and these short forms.
_FOREIGN_FORM = re.compile(
    r"(?i)\b(?:abs|aprox|art|av|avv|bzw|dhr|dott|dra?|ee|em|env|evtl|fr|gem|hr|ing|jf|kl|ks|lt|mevr|mil|milj|mio"
    r"|mld|mln|mons|mrd|nr|núm|on|pág|prof|rp|sig|sog|sra?|srta|st|str|tis|tp|ts|tsd|usw|uu|čl"
    r"|гг|долл|им|ім|млн|млрд|проф|ст|тыс|ул)$|[^\W\d_][^\S\n]+(?:\d{1,2}|(?-i:[IVX]{1,5}))$"
)
MIN_WRAPPED = 40  # letters in a line that may go on in the next one; a menu entry has fewer
_DENIAL = re.compile(rf"(?i)\b(?:{'|'.join(sorted(NEGATIONS | DENIALS))})\b|n['’]t\b")
# No line of its own ends like this. "In" only counts in a full line: "Log in" is a menu entry.
_OPEN = re.compile(
    r"(?i)(?:,|\b(?:an?|and|are|be|been|by|for|from|had|has|have|is|no|not|of|or|than|that|the|to"
    r"|was|were|with)|(?<=[^\n]{38})\bin)$"
)
# The start of a list item
_ITEM = re.compile(r"[^\S\n]*(?:[-*•–+]|\(?(?:\d{1,2}|[a-z])[.)])[^\S\n]")
_MARK = re.compile(r"\w+")
# Within four lines comes a full stop, or a colon at the end of a line: running text, and not a
# list of headlines or dates.
_PROSE = re.compile(
    r"(?m)(?:.+\n){0,3}.*(?:\w{3}[\"'”’)\]]*(?:[.!?]|[:：]$)"
    r"|[^\s.\"'”’)\]][\"'”’)\]]*[.!?](?=[\"'”’)\]]*$)|[।۔؟。！？])[\"'”’)\]」』]*(?:\s|$)"
)
MAX_WRAPPED = 1000  # letters of a sentence over several lines
LOOK_BACK = 300  # letters of a sentence that are searched for a denial


def sentence_ends(text: str) -> list[int]:
    """The position after each sentence. When in doubt the sentence goes on: a quote that is
    shown with one sentence more is better than one that has lost its "no" or "denied"."""
    ends, line_start, english = [], 0, is_english(text)
    for m in _END.finditer(text):
        start, end, mark = m.start(), m.end(), m[1] or m[2] or "\n"
        following = _NEXT.match(text, end)
        first = following[1] if following else ""
        before = max(0, start - 10), start
        if mark == "\n":
            full = start - line_start >= MIN_WRAPPED and text[start - 1] not in ".!?:;|।۔؟。！？"
            line_start = end
            if first.isalnum() and m[0].count("\n") == 1 and not _ITEM.match(text, end):
                if _OPEN.search(text, *before) or full and first.islower():
                    continue
                top = ends[-1] if ends else 0
                wrapped = full and start - top < MAX_WRAPPED and _PROSE.match(text, end)
                if wrapped and not english:
                    continue
                if (wrapped or first.islower()) and _DENIAL.search(
                    text, max(top, start - LOOK_BACK), start
                ):
                    continue
        elif mark == ".":
            if _SHORT_FORM.search(text, *before):
                continue
            if first.islower() and _SHORT_WORD.search(text, *before):
                continue
            if first.isdigit() and _SHORT_BEFORE_NUMBER.search(text, *before):
                continue
            if _GERMAN_DATE.search(text, max(0, start - 2), end + 8):
                continue
            if not english and _FOREIGN_FORM.search(text, *before):
                continue
        elif first.islower():
            continue  # "It works!" he said; was faked in a studio... is false
        ends.append(end)
    return ends


# ---- lists whose opening line says that the items are not true, or only claimed ----

_HEADING = re.compile(r"[\s#]*")
_DOUBT = re.compile(
    rf"{_DENIAL.pattern}|\b(?:claim(?:s|ed)?|rumou?rs?|conspirac(?:y|ies)|misinformation|lies?"
    r"|falsch\w*|nicht|kein\w*|unwahr\w*|myth(?:os|en|es)|behaupt\w*|gerücht\w*"
    r"|faux|fausses?|pas|aucune?|rumeurs?|intox|affirmations?"
    r"|fals[aeio]s?|bulos?|mitos?|rumores|ningun[ao]?|ningún|mentiras?|afirmaciones|niegan?"
    r"|boatos?|não|nenhum\w*|bufal[ae]|non|nessun\w*|miti|smentit\w*"
    r"|onjuist\w*|onwaar|niet|geen|yanlış\w*|değil\w*|yalan\w*|iddia\w*|asılsız"
    r"|fałszyw\w*|nie|mity|hoaks|tidak|salah|ложн\w*|не|нет|миф\w*|слух\w*|фейк\w*"
    r"|ليست?|لم|لا|نفت|نفى)\b"
    r"|خاطئ|كاذب|زائف|شائع|مضلل|ادعاء|مزاعم|خراف|غير صحيح|नहीं|झूठ|गलत|दाव|मिथक|غلط|جھوٹ|نہیں"
)


# Words in an opening line that do not turn around what follows: "10 facts you didn't know"
_NO_DOUBT = re.compile(
    r"(?i)\bno\.? ?\d+\b|\bnon-|\bnot only\b|\bwith or without\b|\bwithout (?:undue )?delay\b"
    r"|(?:\bnot|n['’]t)(?: yet)? know\b(?!(?: yet)? (?:if|whether|that)\b)"
    r"|(?:^\W*|\b(?:able|eligible|entitled|how|need|right|want|wish) )to claim\b(?! that\b)"
    r"|\b(?:fil|mak|submitt?)(?:e|ing)? a claim\b(?! that\b)"
    r"|\bwhat is claimed is:|\b(?:I|we) claim:"
)
_NEGATION = re.compile(rf"(?i)\b(?:{'|'.join(sorted(NEGATIONS))})\b|n['’]t\b")


class DoubtedList(NamedTuple):
    opening: int
    first_item: int
    end: int
    needed: bool  # an item may never be shown without the opening line


def _doubtful_opening(text: str, ends: list[int], start: int, end: int) -> tuple[int, bool] | None:
    """Where the sentence of an opening line starts, if it casts doubt on what follows, and
    whether what follows needs it. Below a heading such as "No tax on tips" it does not."""
    i = bisect_right(ends, start)
    top = ends[i - 1] if i else 0
    opening = _NO_DOUBT.sub(" ", text[max(top, end - LOOK_BACK) : end])
    if not _DOUBT.search(opening):
        return None
    title = text[start] == "#" and not opening.rstrip().endswith((":", "："))
    needed = not title or _DOUBT.search(_NEGATION.sub(" ", opening)) is not None
    return _HEADING.match(text, top).end(), needed


def doubted_lists(text: str, ends: list[int]) -> list[DoubtedList]:
    """The lists below a line such as "The following claims are false:" or "## Myths". Without
    that line an item says the opposite. A line such as "Claim:" also counts for one sentence of
    plain text below it."""
    lists: list[DoubtedList] = []
    opener = None  # the line before, if it may open a list; whether it ends in a colon; its mark
    growing = None  # if the last list may have more items: a mark that ends it
    margin = column = 0  # spaces before its first item, and where the text of that item starts
    last = 0  # the end of the line before
    for line in re.finditer(r"[^\n]+", text):
        if line[0].isspace():
            continue
        start, end = line.span()
        item = _ITEM.match(text, start)
        mark = _MARK.sub(lambda m: "1" if m[0].isdigit() else "a", item[0].strip()) if item else ""
        indent = len(line[0][: len(line[0]) - len(line[0].lstrip())].expandtabs(4))
        near, last = text.count("\n", last, start) < 2, end
        if growing is not None:
            if item:  # "2." after "1. This is false: (a) ... (b) ..." is no item of that list
                more = len(item[0]) >= column and (mark != growing or indent > margin)
            else:
                more = indent > margin + (not near)
            if more:
                needed = lists[-1].needed
                if not needed and line[0].rstrip().endswith((":", "：")):  # a list in the list
                    needed = _doubtful_opening(text, ends, start, end) is not None
                lists[-1] = lists[-1]._replace(end=end, needed=needed)
                continue
        growing = None
        if opener is not None and (item or opener[2]):
            if found := _doubtful_opening(text, ends, *opener[:2]):
                i = bisect_right(ends, start)
                stop = end if item or i == len(ends) else ends[i]
                lists.append(DoubtedList(found[0], start, stop, found[1]))
                if item:
                    growing, margin = opener[3] if mark != opener[3] else "", indent
                    column = len(item[0])
                opener = None
                continue
        colon = line[0].rstrip().endswith((":", "："))
        opens = colon or line[0].startswith("#")
        ending = _OPEN.search(text, max(start, end - 10), end)
        opens = opens or ending and not (item and ending[0].lower() in (",", "and", "or"))
        opener = (start, end, colon, mark) if opens else None
    return lists
