"""News search for the Auto and News modes: Tavily, GDELT, GNews or NewsData.io.

Tavily sends the text of each page. The others return a short snippet (GDELT not even that), so
each article page is downloaded here to get text the quote check can verify against. A page that
is blocked, paywalled or not HTML falls back to the snippet; without one the article is dropped.
Results come back in the same RawResult shape as web search results.
"""

import asyncio
import hashlib
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx
from tavily.errors import BadRequestError

from . import gdelt
from .search import RAW_CACHE_CHARS, RawResult, Search, SearchUnavailable, iso_date
from .store import Store
from .trace import cache_scope, may_use_cache
from .webpage import HEADERS, PageReader, PageRefused

if TYPE_CHECKING:
    from .config import Settings

log = logging.getLogger(__name__)

NEWS_TIMEOUT_S = 15
PAGE_CONCURRENCY = 8
MIN_PAGE_CHARS = 300  # shorter than this and the page is probably a consent wall or a stub
QUERY_MAX_CHARS = 200
TAVILY_MAX_RESULTS = 20


class NewsUnavailable(RuntimeError):
    """The news API failed, refused the key, or its quota is used up. Callers fall back to web
    search, so a news outage never fails a check."""


class _HideApiKey(logging.Filter):
    """httpx logs the URL of every request, and GNews and NewsData.io take the key in it."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                re.sub(r"(apikey=)[^&\s]+", r"\1[hidden]", str(a)) if "apikey=" in str(a) else a
                for a in record.args
            )
        return True


logging.getLogger("httpx").addFilter(_HideApiKey())


def news_credit(provider: str) -> dict[str, str] | None:
    """The credit this provider's terms ask for next to its results: a name and a link."""
    return gdelt.CREDIT if provider == "gdelt" else None


def _rank_score(i: int) -> float:
    """News APIs give no relevance score; keep their order (best first)."""
    return max(0.3, 1.0 - 0.07 * i)


def _join_texts(*parts: object) -> str:
    return " ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())


def _is_link(url: object) -> bool:
    try:
        parts = urlsplit(url) if isinstance(url, str) else None
        return bool(parts and parts.scheme in ("http", "https") and parts.hostname)
    except ValueError:
        return False


def parse_gnews(response: Any) -> list[dict]:
    """GNews /search response -> [{url, title, snippet, published}]."""
    out = []
    for a in (response or {}).get("articles") or []:
        if isinstance(a, dict) and a.get("url"):
            out.append(
                {
                    "url": a["url"],
                    "title": a.get("title") or a["url"],
                    "snippet": _join_texts(a.get("description"), a.get("content")),
                    "published": iso_date(a.get("publishedAt")),
                }
            )
    return out


def parse_newsdata(response: Any) -> list[dict]:
    """NewsData.io /latest response -> same shape. Free plans put a paywall notice in content."""
    out = []
    for a in (response or {}).get("results") or []:
        if isinstance(a, dict) and a.get("link"):
            content = a.get("content")
            if "ONLY AVAILABLE IN PAID PLANS" in str(content).upper():
                content = ""
            out.append(
                {
                    "url": a["link"],
                    "title": a.get("title") or a["link"],
                    "snippet": _join_texts(a.get("description"), content),
                    "published": iso_date(a.get("pubDate")),
                }
            )
    return out


PARSERS = {"gnews": parse_gnews, "newsdata": parse_newsdata, "gdelt": gdelt.parse_gdelt}


class TavilyNews(Search):
    """Tavily's news index. Retries, credits, caching and page text work as in web search."""

    def __init__(self, api_key: str, store: Store, *, lookback_days: int, **options: Any):
        super().__init__(api_key, store, **options)
        self.lookback_days = lookback_days

    def _params(self) -> dict[str, Any]:
        return {**super()._params(), "topic": "news", "days": self.lookback_days}

    async def search_news(self, query: str) -> list[RawResult]:
        try:
            return await self.search_web(query)
        except SearchUnavailable as e:
            raise NewsUnavailable(str(e)) from e
        except (BadRequestError, httpx.HTTPError, ValueError) as e:
            raise NewsUnavailable(f"News search failed: {type(e).__name__}") from e


class NewsSearch:
    """GNews, NewsData.io or GDELT: a news API plus the article pages it points to."""

    def __init__(
        self,
        provider: str,
        api_key: str,
        store: Store,
        *,
        max_results: int = 8,
        lookback_days: int = 30,
        cache_hours: float = 24,
        fetch_pages: bool = True,
        client: httpx.AsyncClient | None = None,  # for the news API; tests: with a mock transport
        pages: PageReader | None = None,
        gdelt_turns: gdelt.Turns = gdelt.PROCESS_TURNS,
    ):
        if provider not in PARSERS:
            raise ValueError(f"unknown news provider {provider!r}")
        self.provider = provider
        self.api_key = api_key
        self.store = store
        self.max_results = max_results
        self.lookback_days = lookback_days
        self.cache_hours = cache_hours
        # GDELT has no text of its own, so without the pages it would never find anything.
        self.fetch_pages = fetch_pages or provider == "gdelt"
        # Redirects are not followed: that would send the key to wherever they point.
        self.client = client or httpx.AsyncClient(
            headers={"User-Agent": HEADERS["User-Agent"]}, timeout=NEWS_TIMEOUT_S
        )
        self.pages = pages or PageReader()
        self._page_slots = asyncio.Semaphore(PAGE_CONCURRENCY)
        self._gdelt_turns = gdelt_turns

    def _request(self, query: str) -> tuple[str, dict[str, Any]]:
        q = " ".join(query.split())[:QUERY_MAX_CHARS]
        now = datetime.now(UTC)
        if self.provider == "gdelt":
            days = min(max(self.lookback_days, 1), gdelt.MAX_DAYS)
            return gdelt.URL, {
                "query": gdelt.gdelt_query(q, days=days, today=now.date()),
                "mode": "artlist", "format": "json", "sort": "hybridrel", "timespan": f"{days}d",
                # More than needed, because repeated agency stories are dropped.
                "maxrecords": min(3 * self.max_results, gdelt.MAX_RECORDS),
            }  # fmt: skip
        if self.provider == "gnews":
            since = (now - timedelta(days=self.lookback_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
            return "https://gnews.io/api/v4/search", {
                "q": q, "max": min(self.max_results, 10), "from": since,
                "sortby": "relevance", "apikey": self.api_key,
            }  # fmt: skip
        return "https://newsdata.io/api/1/latest", {
            "q": q, "apikey": self.api_key, "removeduplicate": 1,
        }  # fmt: skip

    def _cache_key(self, url: str, params: dict[str, Any]) -> str:
        """Every request parameter (but not the key, nor the start time, which always changes),
        the settings that shape the results, and the customer when cached results may not be
        shared between customers."""
        params = {k: v for k, v in params.items() if k not in ("apikey", "from")}
        scope = {"scope": s} if (s := cache_scope()) else {}
        blob = json.dumps(
            {"u": url, "p": params, "v": 2, "pages": self.fetch_pages,
             "days": self.lookback_days, "n": self.max_results, **scope},
            sort_keys=True,
        )  # fmt: skip
        return hashlib.sha256(blob.encode()).hexdigest()

    async def search_news(self, query: str) -> list[RawResult]:
        url, params = self._request(query)
        key = self._cache_key(url, params)
        cached = await self.store.cache_get(key, self.cache_hours) if may_use_cache() else None
        if cached is None:
            cached = {"results": await self._fetch(url, params)}
            await self.store.cache_put(key, cached, prune_hours=self.cache_hours)
        return [r for r in cached.get("results") or [] if isinstance(r, dict) and r.get("url")]

    async def _fetch(self, url: str, params: dict[str, Any]) -> list[RawResult]:
        articles = PARSERS[self.provider](await self._call_api(url, params))
        articles = [a for a in articles if _is_link(a["url"])][: self.max_results]
        if self.fetch_pages:
            pages = await asyncio.gather(*(self._page_text(a["url"]) for a in articles))
        else:
            pages = [""] * len(articles)
        results: list[RawResult] = []
        for i, (a, page) in enumerate(zip(articles, pages, strict=True)):
            if not page and not a["snippet"]:
                continue  # a title alone cannot back a quote, so it is not a source
            raw = RawResult(
                url=a["url"], title=a["title"], content=a["snippet"], favicon=None,
                score=_rank_score(i),
            )  # fmt: skip
            if page:
                raw["raw_content"] = page
            if a["published"]:
                raw["published_date"] = a["published"]
            results.append(raw)
        if articles and not results:  # also when this server cannot reach the sites at all
            raise NewsUnavailable("No article found could be read")
        return results

    async def _call_api(self, url: str, params: dict[str, Any]) -> dict:
        """The API's JSON answer. No log line or error here may hold the URL: it can carry the
        API key."""
        if self.provider == "gdelt":
            if not params["query"]:
                raise NewsUnavailable("No keywords in the query")
            if not await self._gdelt_turns.take():
                raise NewsUnavailable("Too many GDELT requests are waiting")
        try:
            res = await asyncio.wait_for(self.client.get(url, params=params), NEWS_TIMEOUT_S)
        except (TimeoutError, httpx.HTTPError) as e:
            raise NewsUnavailable(f"News search failed: {type(e).__name__}") from e
        if res.status_code != 200:
            log.error("news api %s returned HTTP %s", self.provider, res.status_code)
            raise NewsUnavailable(f"News search refused (HTTP {res.status_code})")
        try:
            body = gdelt.load_json(res.text) if self.provider == "gdelt" else res.json()
        except ValueError as e:
            if self.provider == "gdelt":  # it explains a refused query in plain text
                log.warning("gdelt refused %r: %r", params["query"], res.text[:200])
            raise NewsUnavailable("News search returned invalid JSON") from e
        if not isinstance(body, dict):
            raise NewsUnavailable("News search returned unexpected JSON")
        return body

    async def _page_text(self, url: str) -> str:
        """Readable article text, or "" when the page cannot be used."""
        try:
            async with self._page_slots:
                text = await self.pages.text(url)
        except Exception as e:  # noqa: BLE001 - blocked, paywalled or slow pages are routine
            reason = e if isinstance(e, PageRefused) else type(e).__name__
            log.info("article page skipped (%s): %.200r", reason, url)
            return ""
        return text[:RAW_CACHE_CHARS] if len(text) >= MIN_PAGE_CHARS else ""


def news_from_settings(s: "Settings", store: Store) -> TavilyNews | NewsSearch | None:
    """The news client for these settings, or None when NEWS_PROVIDER is empty (news off)."""
    if not s.news_provider:
        return None
    if s.news_provider == "tavily":
        return TavilyNews(
            s.tavily_api_key,
            store,
            lookback_days=s.news_lookback_days,
            depth=s.tavily_search_depth,
            max_results=min(s.news_max_results, TAVILY_MAX_RESULTS),
            raw_content=s.tavily_raw_content,
            chunks_per_source=s.tavily_chunks_per_source,
            cache_hours=s.search_cache_hours,
        )
    return NewsSearch(
        s.news_provider,
        s.news_api_key,
        store,
        max_results=s.news_max_results,
        lookback_days=s.news_lookback_days,
        cache_hours=s.search_cache_hours,
        fetch_pages=s.news_fetch_pages,
    )
