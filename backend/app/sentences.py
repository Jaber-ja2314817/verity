"""Where sentences end. Shared by the choice of passages and the quote check, so that neither cuts
"no evidence, the U.S. agency said, that ..." after "U.S."."""

import re

# Never starts inside a run of dots, so that the time grows with the length and not its square.
_END = re.compile(r"(?<![.!?])[.!?]++[\"'”’)\]]*+(?=\s)|\n\s*+")
_NEXT = re.compile(r"\s*(\S)")
# Before a full stop: an initial (U.S., p.m., but not 20 °C) or a common short form.
_ABBREVIATION = re.compile(
    r"\b(?:(?<!°)[^\W\d_]|[JS]r|Mrs?|Ms|Dr|Prof|St|Sen|Rep|Gov|Gen|Lt|Col|Capt|Sgt"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|No|Nr|vs|al|approx|ca|Inc|Ltd|Co|Corp)$"
)
_SHORT_WORD = re.compile(r"\b\w{1,3}$")  # perhaps a short form if a small letter follows
_GERMAN_DATE = re.compile(r"\b\d\d?\.\s+(?:J[aä]n|Feb|Mär|Apr|Mai|Ju[nl]|Aug|Sep|Okt|Nov|Dez|Jahr)")
MIN_WRAPPED = 40  # letters in a line that may go on in the next one; a menu entry has fewer


def sentence_ends(text: str) -> list[int]:
    """The position after each sentence. When in doubt the sentence goes on: a quote that is
    shown with one sentence more is better than one that has lost its "no" or "denied"."""
    ends, line_start = [], 0
    for m in _END.finditer(text):
        start, end, mark = m.start(), m.end(), m[0]
        following = _NEXT.match(text, end)
        goes_on = following is not None and following[1].islower()
        before = max(0, start - 8), start
        if mark[0] == "\n":
            wrapped = start - line_start >= MIN_WRAPPED and text[start - 1] not in ".!?:;"
            line_start = end
            if goes_on and wrapped:
                continue
        elif mark == "." and _ABBREVIATION.search(text, *before):
            continue
        elif mark == "." and _GERMAN_DATE.search(text, max(0, start - 2), end + 8):
            continue
        elif goes_on and (mark[-1] not in ".!?" or _SHORT_WORD.search(text, *before)):
            continue  # "It works!" he said; "etc. and"
        ends.append(end)
    return ends
