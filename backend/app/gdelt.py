"""The GDELT DOC 2.0 API: a query it accepts, its answers, and its rate limit.

Free for commercial use, no key. Whoever shows its results must credit "The GDELT Project" with a
link (see CREDIT). It returns titles and links only, no article text.
"""

import asyncio
import json
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import Any

from .search import STOPWORDS, url_date

URL = "https://api.gdeltproject.org/api/v2/doc/doc"
CREDIT = {"name": "The GDELT Project", "url": "https://www.gdeltproject.org/"}
MAX_DAYS = 90  # it covers about three months
MAX_RECORDS = 250
INTERVAL_S = 5.5  # one request per 5 s is allowed; the rest absorbs network jitter
# Longest wait for a turn. The six requests of one check (3 claims, 2 queries each) just fit;
# whatever does not fit uses web search instead.
MAX_WAIT_S = 30

# ---- the query ----
MAX_KEYWORDS = 5
MAX_NAMES = 4  # names and numbers, when the query has other words too
MIN_WORD = 3  # one too-short word makes GDELT refuse the whole query
MAX_WORD = 30  # longer: a sentence in a script without spaces, which matches nothing
# Dropped with their value: search operators a model may write.
_OPERATORS = re.compile(
    r"\bhttps?://\S+|\b(?:site|domain(?:is)?|source\w*|theme|tone\w*|near\d*|repeat\d*|image\w*"
    r"|intitle|inurl|filetype|lang\w*|before|after|when):\S+",
    re.IGNORECASE,
)
_CLITICS = re.compile(r"['’]s\b|\w+n['’]t\b", re.IGNORECASE)  # Trump's -> Trump; didn't -> nothing
# Words about the search and not about the event, and more words that say little.
_NOISE = STOPWORDS | frozenset(
    "fact facts check checked factcheck debunk debunked myth hoax fake false true claim claims "
    "claimed evidence news article articles report reports reported source sources official "
    "latest recent recently current currently today yesterday now did does may might must should "
    "between during since until still because while said says say".split()
)
_MONTHS = frozenset(  # without "may" (above) and "march", which are also ordinary words
    "january february april june july august september october november december".split()
)


def gdelt_query(query: str, *, days: int, today: date) -> str:
    """At most MAX_KEYWORDS significant words, or "" if there are none. GDELT wants every word of
    a query in the article, so a whole question matches nothing. Names (capitalised words) and
    numbers are kept first, then the other words from the left. Only letters and digits are left,
    so nothing in a model-written query can act as GDELT syntax. Months, and years within the
    `days` searched, are dropped: the time span already limits the dates."""
    text = unicodedata.normalize("NFKC", query)
    text = _CLITICS.sub(" ", _OPERATORS.sub(" ", text))
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)  # 21,196 -> 21196
    text = re.sub(r"\d+[.,]\d+", " ", text)  # 4.75 would become the words 4 and 75
    text = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text)
    dropped = _NOISE | _MONTHS | {str(today.year), str((today - timedelta(days=days)).year)}
    words: dict[str, str] = {}  # by lower case, in order
    for word in text.split():
        if MIN_WORD <= len(word) <= MAX_WORD and word.casefold() not in dropped:
            words.setdefault(word.casefold(), word)
    names = [w for w in words.values() if w != w.lower() or any(c.isdigit() for c in w)]
    others = [w for w in words.values() if w not in names]
    names = names[: MAX_NAMES if others else MAX_KEYWORDS]
    kept = names + others[: MAX_KEYWORDS - len(names)]
    return " ".join(w for w in words.values() if w in kept)


# ---- the answer ----
_BACKSLASH = re.compile(r'\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4})|\\')


def load_json(text: str) -> Any:
    """json.loads that accepts raw control characters and backslashes that escape nothing, both
    of which GDELT sends. ValueError for its error messages, which are plain text or HTML."""
    try:
        return json.loads(text, strict=False)
    except ValueError:
        fixed = _BACKSLASH.sub(lambda m: m[0] if len(m[0]) > 1 else "\\\\", text)
        return json.loads(fixed, strict=False)


def _seen_day(value: object) -> str | None:
    """20261222T101500Z -> 2026-12-22"""
    try:
        return datetime.strptime(str(value), "%Y%m%dT%H%M%SZ").date().isoformat()
    except ValueError:
        return None


def parse_gdelt(response: dict) -> list[dict]:
    """-> [{url, title, snippet, published}] without a snippet, which GDELT does not have. Many
    sites carry the same agency story: only the first article with a given title is kept."""
    out: dict[str, dict] = {}
    for a in response.get("articles") or []:
        if not isinstance(a, dict) or not isinstance(url := a.get("url"), str) or not url:
            continue
        title = " ".join(str(a.get("title") or "").split()) or url
        published = url_date(url) or _seen_day(a.get("seendate"))
        article = {"url": url, "title": title, "snippet": "", "published": published}
        out.setdefault(title.casefold(), article)
    return list(out.values())


# ---- the rate limit ----
class Turns:
    """Turns at least `interval_s` apart, given in the order they were asked for."""

    def __init__(
        self,
        interval_s: float = INTERVAL_S,
        max_wait_s: float = MAX_WAIT_S,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.interval_s = interval_s
        self.max_wait_s = max_wait_s
        self._clock = clock
        self._sleep = sleep
        self._next = float("-inf")

    async def take(self) -> bool:
        """Wait for a turn. False at once, and no turn taken, if it is too far away."""
        now = self._clock()
        turn = max(now, self._next)
        if turn - now > self.max_wait_s:
            return False
        self._next = turn + self.interval_s  # no await before this, so nobody gets the same turn
        await self._sleep(turn - now)
        return True


PROCESS_TURNS = Turns()  # one queue for the whole process
