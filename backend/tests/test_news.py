import asyncio
import json
import logging
import time
from collections.abc import Callable

import httpx
import pytest
from conftest import FakeLLM, FakeSearch, raw_result
from tavily.errors import BadRequestError, InvalidAPIKeyError, UsageLimitExceededError
from test_pipeline import (
    PAGE_A,
    PAGE_B,
    QUOTE_A,
    QUOTE_B,
    assess,
    claim,
    run,
    settings,
    verdict,
)

from app import search as search_module
from app.events import EventBus
from app.gdelt import Turns
from app.news import (
    NewsSearch,
    NewsUnavailable,
    TavilyNews,
    news_from_settings,
    parse_gnews,
    parse_newsdata,
)
from app.pipeline.evidence import find_news_sources
from app.pipeline.orchestrator import Deps, gather_sources
from app.schemas import (
    CheckRequest,
    ClaimExtraction,
    PlannedQuery,
    QueryPlan,
    validate_check_request,
)
from app.search import RAW_CACHE_CHARS
from app.store import Store
from app.trace import Trace, use_trace
from app.webpage import PageReader

ARTICLE = (
    "<html><head><title>x</title><script>var a = 'ignore me';</script></head><body>"
    "<nav><p>Home | World | Sport | Weather and many other menu items</p></nav>"
    "<article><h1>Wall visible from orbit, claim debunked again</h1>"
    f"<p>{QUOTE_A} Several agencies have repeated this finding over the years.</p>"
    "<p>Photographs taken from the station show cities and airports clearly, but the wall "
    "is far too narrow to pick out without a long lens.</p>"
    "<p>Officials said the finding would be included in the next edition of the guide.</p>"
    "</article><footer><p>Copyright notice and long legal text goes here for the site.</p></footer>"
    "</body></html>"
)
GNEWS = {
    "articles": [
        {
            "title": "Wall debunked",
            "description": "Short description.",
            "content": "Content snippet…",
            "url": "https://news-a.com/2026/10/30/wall",
            "publishedAt": "2026-10-30T08:00:00Z",
        },
        {
            "title": "Second outlet",
            "description": "Other description of the same story.",
            "content": "",
            "url": "https://news-b.org/wall",
            "publishedAt": "2026-10-31T09:00:00Z",
        },
    ]
}


Handler = Callable[[httpx.Request], httpx.Response]


def mock_client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def article_page(text: str = ARTICLE) -> httpx.Response:
    stream = httpx.ByteStream(text.encode())
    return httpx.Response(200, headers={"content-type": "text/html"}, stream=stream)


def page_reader(sites: dict[str, str], seen: list[str] | None = None) -> PageReader:
    """Every host name has a public address; the hosts in `sites` answer with that HTML."""

    async def dns(host: str, port: int) -> list[str]:
        return [host] if host[0].isdigit() else ["93.184.215.14"]

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.headers["host"]
        if seen is not None:
            seen.append(host)
        return article_page(sites[host]) if host in sites else httpx.Response(404)

    return PageReader(resolve=dns, transport=httpx.MockTransport(handler))


def news_api(calls: list[httpx.Request], body: object, status: int = 200) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    return mock_client(handler)


def gnews(tmp_path, calls: list[httpx.Request] | None = None, **kw) -> NewsSearch:
    calls = calls if calls is not None else []
    kw = {
        "client": news_api(calls, GNEWS),
        "pages": page_reader({"news-a.com": ARTICLE}),
        **kw,
    }
    return NewsSearch("gnews", "KEY", Store(tmp_path), **kw)


# ---- parsing
def test_parse_gnews_joins_description_and_content():
    out = parse_gnews(GNEWS)
    urls = [a["url"] for a in out]
    assert urls == ["https://news-a.com/2026/10/30/wall", "https://news-b.org/wall"]
    assert out[0]["snippet"] == "Short description. Content snippet…"
    assert out[0]["published"] == "2026-10-30"
    assert parse_gnews({}) == [] and parse_gnews(None) == []


def test_parse_newsdata_drops_paywall_notice_and_parses_date():
    out = parse_newsdata(
        {
            "results": [
                {
                    "title": "T",
                    "link": "https://n.com/a",
                    "description": "Desc.",
                    "content": "ONLY AVAILABLE IN PAID PLANS",
                    "pubDate": "2026-10-30 08:15:00",
                },
                {"title": "no link"},
            ]
        }
    )
    assert out == [
        {"url": "https://n.com/a", "title": "T", "snippet": "Desc.", "published": "2026-10-30"}
    ]


# ---- GNews and NewsData.io
async def test_news_search_reads_pages_and_falls_back_to_snippet(tmp_path):
    calls: list[httpx.Request] = []

    results = await gnews(tmp_path, calls).search_news("great wall visible from space")

    a, b = results
    assert QUOTE_A in a["raw_content"] and a["published_date"] == "2026-10-30"
    assert "menu items" not in a["raw_content"]
    assert "raw_content" not in b  # page returned 404: only the snippet is left
    assert b["content"] == "Other description of the same story."
    assert a["score"] > b["score"]
    [api] = calls
    assert api.url.params["apikey"] == "KEY" and "great wall" in api.url.params["q"]


async def test_newsdata_search(tmp_path):
    calls: list[httpx.Request] = []
    body = {"results": [{"title": "T", "link": "https://news-a.com/x", "description": "Desc."}]}
    news = NewsSearch("newsdata", "KEY", Store(tmp_path), client=news_api(calls, body),
                      pages=page_reader({"news-a.com": ARTICLE}))  # fmt: skip
    [r] = await news.search_news("wall")
    assert r["content"] == "Desc." and QUOTE_A in r["raw_content"]
    assert calls[0].url.host == "newsdata.io" and calls[0].url.params["apikey"] == "KEY"


async def test_fetch_pages_off_reads_no_page(tmp_path):
    seen: list[str] = []
    news = gnews(tmp_path, pages=page_reader({}, seen), fetch_pages=False)
    assert len(await news.search_news("q")) == 2 and seen == []


@pytest.mark.parametrize("status", [301, 401, 403, 429, 500])
async def test_news_search_error_status_raises_news_unavailable(tmp_path, status):
    news = gnews(tmp_path, client=news_api([], {"errors": ["x"]}, status))
    with pytest.raises(NewsUnavailable) as e:
        await news.search_news("q")
    assert "KEY" not in str(e.value)


@pytest.mark.parametrize("body", ["<html>busy</html>", "", "[1, 2]", '"text"'])
async def test_answer_that_is_not_a_json_object_raises_news_unavailable(tmp_path, body):
    with pytest.raises(NewsUnavailable):
        await gnews(tmp_path, client=news_api([], body)).search_news("q")


@pytest.mark.parametrize("error", [httpx.ConnectError("x"), httpx.ReadTimeout("x")])
async def test_network_error_raises_news_unavailable(tmp_path, error):
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(NewsUnavailable):
        await gnews(tmp_path, client=mock_client(handler)).search_news("q")


async def test_api_key_is_in_no_log_line_and_no_error(tmp_path, caplog):
    """httpx itself logs the URL of every request at INFO level, the app's default."""
    with caplog.at_level(logging.DEBUG):
        await gnews(tmp_path).search_news("q")
        with pytest.raises(NewsUnavailable) as e:
            await gnews(tmp_path, client=news_api([], {}, 401)).search_news("other")
    assert "gnews.io" in caplog.text and "apikey=[hidden]" in caplog.text
    assert "KEY" not in caplog.text and "KEY" not in repr(e.value)


async def test_news_search_does_not_fetch_private_article_urls(tmp_path):
    seen: list[str] = []
    urls = ["http://10.0.0.5/x", "http://u:p@news-a.com/x", "http://news-a.com:8080/x"]
    body = {"articles": [{"title": "T", "description": "d", "url": u} for u in urls]}
    news = gnews(tmp_path, client=news_api([], body), pages=page_reader({}, seen))
    results = await news.search_news("q")
    assert seen == [] and [r.get("raw_content") for r in results] == [None] * 3


async def test_page_made_to_be_slow_does_not_block_the_server(tmp_path):
    """Unclosed brackets take a markdown clean-up hours; pages are not markdown."""
    pages = page_reader({"news-a.com": f"<p>{'[' * 1_400_000}</p>"})
    started = time.monotonic()
    [a, _] = await gnews(tmp_path, pages=pages).search_news("q")
    assert len(a["raw_content"]) == RAW_CACHE_CHARS and time.monotonic() - started < 5


async def test_results_that_are_not_web_links_are_dropped(tmp_path):
    urls = ["javascript:alert(1)", "http://[bad", 7, "https://ok.com/x"]
    body = {"articles": [{"title": "T", "description": "d", "url": u} for u in urls]}
    results = await gnews(tmp_path, client=news_api([], body)).search_news("q")
    assert [r["url"] for r in results] == ["https://ok.com/x"]


# ---- the cache
async def test_half_an_emoji_in_an_article_is_dropped(tmp_path):
    article = GNEWS["articles"][1] | {"title": "Cut \ud83d", "description": "Text \ud83d here."}
    news = gnews(tmp_path, client=news_api([], json.dumps({"articles": [article]})))
    [result] = await news.search_news("q")
    assert (result["title"], result["content"]) == ("Cut ", "Text  here.")


async def test_news_search_is_cached(tmp_path):
    calls: list[httpx.Request] = []
    news = gnews(tmp_path, calls)
    first = await news.search_news("same query")
    assert await news.search_news("same query") == first and len(calls) == 1
    await gnews(tmp_path, calls, lookback_days=7).search_news("same query")
    assert len(calls) == 2


async def test_fresh_check_skips_the_cache_but_refills_it(tmp_path):
    calls: list[httpx.Request] = []
    news = gnews(tmp_path, calls)
    await news.search_news("q")
    trace = Trace()
    trace.fresh = True
    use_trace(trace)
    news.client = news_api(calls, {"articles": GNEWS["articles"][:1]})
    assert len(await news.search_news("q")) == 1 and len(calls) == 2
    trace.fresh = False
    assert len(await news.search_news("q")) == 1 and len(calls) == 2  # the new answer was kept


@pytest.mark.parametrize("provider", ["gnews", "tavily"])
async def test_cached_news_is_kept_apart_per_customer_when_asked(tmp_path, provider):
    calls: list = []
    if provider == "gnews":
        news = gnews(tmp_path, calls)
    else:
        news = tavily_news(tmp_path, FakeTavily(calls))
    trace = Trace()
    use_trace(trace)
    for scope, requests in [("key:1", 1), ("key:1", 1), ("key:2", 2), ("", 3)]:
        trace.cache_scope = scope
        await news.search_news("same query")
        assert len(calls) == requests


# ---- Tavily
TAVILY = {
    "answer": None,
    "results": [
        {
            "url": "https://news-a.com/wall",
            "title": "Wall",
            "content": "Snippet about the wall.",
            "score": 0.9,
            "raw_content": f"# Wall\n\n{QUOTE_A} More text.",
            "published_date": "Fri, 30 Oct 2026 08:00:00 GMT",
        }
    ],
}


class FakeTavily:
    def __init__(self, calls: list, error: Exception | None = None):
        self.calls = calls
        self.error = error

    async def search(self, **params: object) -> dict:
        self.calls.append(params)
        if self.error:
            raise self.error
        return TAVILY


def tavily_news(tmp_path, client: FakeTavily, **kw) -> TavilyNews:
    return TavilyNews("KEY", Store(tmp_path), lookback_days=30, client=client, **kw)


async def test_tavily_news_request_and_page_text(tmp_path):
    calls: list[dict] = []
    trace = Trace()
    use_trace(trace)
    news = tavily_news(tmp_path, FakeTavily(calls), max_results=8)

    [r] = await news.search_news("great wall")

    [params] = calls
    assert params["topic"] == "news" and params["days"] == 30 and params["max_results"] == 8
    assert params["include_answer"] is False and params["include_raw_content"] == "markdown"
    assert QUOTE_A in r["raw_content"] and r["published_date"] == "2026-10-30"
    assert trace.search_credits == 1
    await news.search_news("great wall")
    assert len(calls) == 1 and trace.search_credits == 1  # from the cache: no credit


async def test_tavily_news_and_web_results_are_cached_apart(tmp_path):
    calls: list[dict] = []
    await tavily_news(tmp_path, FakeTavily(calls)).search_news("q")
    web = search_module.Search("KEY", Store(tmp_path), client=FakeTavily(calls))
    await web.search_web("q")
    assert len(calls) == 2 and "topic" not in calls[1]


async def test_tavily_news_advanced_depth_costs_two_credits(tmp_path):
    trace = Trace()
    use_trace(trace)
    await tavily_news(tmp_path, FakeTavily([]), depth="advanced").search_news("q")
    assert trace.search_credits == 2


@pytest.mark.parametrize(
    "error",
    [
        InvalidAPIKeyError("no"),
        UsageLimitExceededError("limit"),
        BadRequestError("query too long"),
        httpx.HTTPStatusError(
            "500", request=httpx.Request("POST", "https://x"), response=httpx.Response(500)
        ),
        httpx.ConnectError("down"),
    ],
)
async def test_tavily_news_failure_raises_news_unavailable(tmp_path, monkeypatch, error):
    monkeypatch.setattr(search_module, "SEARCH_RETRY_DELAY_S", 0)
    trace = Trace()
    use_trace(trace)
    with pytest.raises(NewsUnavailable):
        await tavily_news(tmp_path, FakeTavily([], error)).search_news("q")
    assert trace.search_credits == 0


# ---- GDELT
def gdelt_article(n: int, **kw) -> dict:
    return {
        "url": f"https://site-{n}.com/story",
        "title": f"Story {n}",
        "seendate": "20261222T101500Z",
        "domain": f"site-{n}.com",
        "language": "English",
        **kw,
    }


def gdelt_news(tmp_path, body: object, sites: dict[str, str], calls=None, **kw) -> NewsSearch:
    kw = {"gdelt_turns": Turns(interval_s=0), **kw}
    client = news_api(calls if calls is not None else [], body)
    return NewsSearch("gdelt", "", Store(tmp_path), client=client, pages=page_reader(sites), **kw)


async def test_gdelt_request_and_results(tmp_path):
    calls: list[httpx.Request] = []
    body = {"articles": [gdelt_article(1), gdelt_article(2), gdelt_article(3, title="Story 1")]}
    news = gdelt_news(tmp_path, body, {"site-1.com": ARTICLE}, calls, lookback_days=400)

    results = await news.search_news("Is the Great Wall of China (visible) from:space OR orbit?")

    params = calls[0].url.params
    assert calls[0].url.host == "api.gdeltproject.org"
    assert params["query"] == "Great Wall China visible space"
    assert params["mode"] == "artlist" and params["format"] == "json"
    assert params["timespan"] == "90d" and params["maxrecords"] == "24"
    assert "apikey" not in params
    [r] = results  # the second page could not be read; the third repeats the first title
    assert r["url"] == "https://site-1.com/story" and r["published_date"] == "2026-12-22"
    assert QUOTE_A in r["raw_content"] and r["content"] == ""


async def test_gdelt_reads_pages_even_when_that_is_turned_off(tmp_path):
    body = {"articles": [gdelt_article(1)]}
    news = gdelt_news(tmp_path, body, {"site-1.com": ARTICLE}, fetch_pages=False)
    assert len(await news.search_news("Great Wall")) == 1


async def test_gdelt_without_any_readable_page_is_unavailable_and_not_cached(tmp_path):
    calls: list[httpx.Request] = []
    news = gdelt_news(tmp_path, {"articles": [gdelt_article(1)]}, {}, calls)
    for n in (1, 2):
        with pytest.raises(NewsUnavailable):
            await news.search_news("Great Wall")
        assert len(calls) == n


async def test_gdelt_without_matches_finds_nothing(tmp_path):
    assert await gdelt_news(tmp_path, {}, {}).search_news("Great Wall") == []


async def test_gdelt_error_text_with_status_200_is_unavailable(tmp_path, caplog):
    news = gdelt_news(tmp_path, "The specified phrase is too short.", {})
    with pytest.raises(NewsUnavailable):
        await news.search_news("Great Wall")
    assert "too short" in caplog.text


async def test_gdelt_query_without_keywords_sends_nothing(tmp_path):
    calls: list[httpx.Request] = []
    with pytest.raises(NewsUnavailable):
        await gdelt_news(tmp_path, {}, {}, calls).search_news("is it true?")
    assert calls == []


async def test_gdelt_full_queue_is_unavailable_and_cached_answers_need_no_turn(tmp_path):
    calls: list[httpx.Request] = []
    body = {"articles": [gdelt_article(1)]}
    turns = Turns(interval_s=60, max_wait_s=30)
    news = gdelt_news(tmp_path, body, {"site-1.com": ARTICLE}, calls, gdelt_turns=turns)
    assert await news.search_news("Great Wall")
    assert await news.search_news("Great Wall")
    with pytest.raises(NewsUnavailable, match="waiting"):
        await news.search_news("Another Story")
    assert len(calls) == 1


async def test_only_readable_articles_about_the_claim_count_as_sources(tmp_path, fake_llm):
    """Four articles found: one page is gone, one is about something else, so two count, and the
    web search tops them up."""
    off_topic = "<p>" + "Local football results from the weekend were announced. " * 10 + "</p>"
    second = ARTICLE.replace(QUOTE_A, f"{QUOTE_B} {QUOTE_A}")
    sites = {"site-1.com": ARTICLE, "site-2.com": second, "site-4.com": off_topic}
    body = {"articles": [gdelt_article(n) for n in (1, 2, 3, 4)]}
    web = FakeSearch(default=[raw_result("https://web.org/x", PAGE_B, 0.9)])
    news = gdelt_news(tmp_path, body, sites)
    deps = news_deps(tmp_path, fake_llm, web, news)
    about = claim(1, "The Great Wall of China is visible from space")

    found = await find_news_sources(["Great Wall", "Wall China"], deps, claim=about.text)
    assert [x.domain for x in found] == ["site-1.com", "site-2.com"]
    assert all(x.content for x in found)

    sources, route = await gather_sources(about, ["Great Wall", "Wall China"], True, deps)
    assert route == "mixed" and web.queries == ["Great Wall"]
    assert [x.domain for x in sources] == ["site-1.com", "site-2.com", "web.org"]


async def test_unreadable_gdelt_articles_mean_a_full_web_search(tmp_path, fake_llm):
    web = FakeSearch(default=[raw_result("https://web.org/x", PAGE_A, 0.9)])
    news = gdelt_news(tmp_path, {"articles": [gdelt_article(1)]}, {})
    deps = news_deps(tmp_path, fake_llm, web, news)
    queries = ["Great Wall", "Wall China", "Wall myth"]
    _, route = await gather_sources(claim(1, "Great Wall"), queries, True, deps)
    assert route == "web" and web.queries == queries


# ---- settings
def test_news_from_settings(tmp_path):
    store = Store(tmp_path)
    assert news_from_settings(settings(news_provider=""), store) is None
    s = settings(
        news_provider="tavily", tavily_api_key="TK", tavily_search_depth="advanced",
        tavily_raw_content=False, news_max_results=50, news_lookback_days=10,
    )  # fmt: skip
    tavily = news_from_settings(s, store)
    assert isinstance(tavily, TavilyNews)
    params = tavily._params()
    assert (params["search_depth"], params["max_results"], params["days"]) == ("advanced", 20, 10)
    assert params["include_raw_content"] is False and params["include_answer"] is False
    for provider in ("gdelt", "gnews", "newsdata"):
        news = news_from_settings(settings(news_provider=provider, news_api_key="K"), store)
        assert isinstance(news, NewsSearch) and news.provider == provider
    with pytest.raises(ValueError):
        NewsSearch("other", "K", store)


# ---- request mode
def test_check_request_mode_defaults_to_auto_and_survives_validation():
    assert CheckRequest(text="x" * 30).mode == "auto"
    req = validate_check_request(CheckRequest(text="x" * 30, mode="news"), 5000)
    assert req.mode == "news"
    by_url = validate_check_request(CheckRequest(url="https://a.com/x", mode="web"), 5000)
    assert by_url.mode == "web"
    with pytest.raises(ValueError):
        CheckRequest(text="x", mode="bogus")  # pydantic's ValidationError is a ValueError


# ---- routing in the pipeline
class FakeNews:
    def __init__(self, results: list[dict] | None = None, error: Exception | None = None):
        self.results = results or []
        self.error = error
        self.queries: list[str] = []

    async def search_news(self, query: str) -> list[dict]:
        self.queries.append(query)
        if self.error:
            raise self.error
        return list(self.results)


def plan(*qs: str, time_sensitive: bool) -> QueryPlan:
    return QueryPlan(
        queries=[PlannedQuery(query=q, intent="neutral") for q in qs], time_sensitive=time_sensitive
    )


def news_deps(tmp_path, fake_llm: FakeLLM, web: FakeSearch, news: FakeNews | None, **kw) -> Deps:
    return Deps(
        settings=settings(news_provider="gnews", news_api_key="k", **kw),
        llm=fake_llm,
        search=web,
        store=Store(tmp_path),
        events=EventBus(),
        semaphore=asyncio.Semaphore(3),
        today=lambda: "2026-11-03",
        news=news,
    )


def queue_one_claim(llm: FakeLLM, *, time_sensitive: bool, qs=("q1", "q2", "q3")) -> None:
    llm.queue("extract_claims", ClaimExtraction(language="en", claims=[claim(1, "Wall")]))
    llm.queue("plan_queries[claim 1]", plan(*qs, time_sensitive=time_sensitive))
    llm.queue(
        "assess_evidence[claim 1]",
        assess((1, "refutes", QUOTE_A), (2, "refutes", QUOTE_B), (3, "refutes", QUOTE_A)),
    )
    llm.queue("verdict_draft[claim 1]", verdict("FALSE", 80, cited=(1, 2)))
    llm.queue("verdict_jury[claim 1]", verdict("FALSE", 80, cited=(1, 2)))


THREE_NEWS = [
    raw_result("https://news-a.com/1", PAGE_A, 0.9),
    raw_result("https://news-b.org/2", PAGE_B, 0.8),
    raw_result("https://news-c.net/3", PAGE_A.replace("Intro", "Different intro"), 0.7),
]


async def test_news_mode_with_enough_sources_uses_no_tavily(tmp_path, fake_llm, fake_search):
    news = FakeNews(THREE_NEWS)
    deps = news_deps(tmp_path, fake_llm, fake_search, news)
    queue_one_claim(fake_llm, time_sensitive=False)

    rec = await run(deps, CheckRequest(text="Some long enough claim text.", mode="news"))

    assert rec.status == "done"
    assert rec.claims[0].search == "news"
    assert fake_search.queries == []  # 0 Tavily calls
    assert news.queries == ["q1", "q2"]  # news_queries_per_claim = 2
    found = next(e for e in deps.events.history("chk1") if e["type"] == "sources_found")
    assert found["route"] == "news" and found["count"] == 3


async def test_news_mode_with_few_sources_adds_one_web_query(tmp_path, fake_llm, fake_search):
    news = FakeNews(THREE_NEWS[:1])
    fake_search.default = [raw_result("https://web.org/x", PAGE_B, 0.9)]
    deps = news_deps(tmp_path, fake_llm, fake_search, news)
    queue_one_claim(fake_llm, time_sensitive=False)
    fake_llm.queues["assess_evidence[claim 1]"] = [
        assess((1, "refutes", QUOTE_A), (2, "refutes", QUOTE_B))
    ]

    rec = await run(deps, CheckRequest(text="Some long enough claim text.", mode="news"))

    assert rec.claims[0].search == "mixed"
    assert fake_search.queries == ["q1"]  # one Tavily call, not three
    assert [e.source.id for e in rec.claims[0].evidence] == [1, 2]


async def test_auto_mode_routes_by_time_sensitivity(tmp_path, fake_llm, fake_search):
    news = FakeNews(THREE_NEWS)
    fake_search.default = [raw_result("https://web.org/x", PAGE_A, 0.9)]
    deps = news_deps(tmp_path, fake_llm, fake_search, news)

    queue_one_claim(fake_llm, time_sensitive=True)
    rec = await run(deps, CheckRequest(text="Some long enough claim text."))
    assert rec.claims[0].search == "news" and fake_search.queries == []


async def test_auto_mode_settled_fact_uses_web(tmp_path, fake_llm, fake_search):
    news = FakeNews(THREE_NEWS)
    fake_search.default = [raw_result("https://web.org/x", PAGE_A, 0.9)]
    deps = news_deps(tmp_path, fake_llm, fake_search, news)
    queue_one_claim(fake_llm, time_sensitive=False)
    fake_llm.queues["assess_evidence[claim 1]"] = [assess((1, "refutes", QUOTE_A))]

    rec = await run(deps, CheckRequest(text="Some long enough claim text."))

    assert rec.claims[0].search == "web"
    assert news.queries == [] and fake_search.queries == ["q1", "q2", "q3"]


async def test_web_mode_never_uses_news(tmp_path, fake_llm, fake_search):
    news = FakeNews(THREE_NEWS)
    fake_search.default = [raw_result("https://web.org/x", PAGE_A, 0.9)]
    deps = news_deps(tmp_path, fake_llm, fake_search, news)
    queue_one_claim(fake_llm, time_sensitive=True)
    fake_llm.queues["assess_evidence[claim 1]"] = [assess((1, "refutes", QUOTE_A))]

    rec = await run(deps, CheckRequest(text="Some long enough claim text.", mode="web"))

    assert rec.claims[0].search == "web" and news.queries == []


async def test_news_outage_falls_back_to_web_search(tmp_path, fake_llm, fake_search):
    news = FakeNews(error=NewsUnavailable("quota"))
    fake_search.default = [raw_result("https://web.org/x", PAGE_A, 0.9)]
    deps = news_deps(tmp_path, fake_llm, fake_search, news)
    queue_one_claim(fake_llm, time_sensitive=True)
    fake_llm.queues["assess_evidence[claim 1]"] = [assess((1, "refutes", QUOTE_A))]

    rec = await run(deps, CheckRequest(text="Some long enough claim text.", mode="news"))

    assert rec.status == "done" and rec.claims[0].search == "web"
    assert fake_search.queries == ["q1", "q2", "q3"]


async def test_news_mode_without_news_configured_uses_web(tmp_path, fake_llm, fake_search):
    fake_search.default = [raw_result("https://web.org/x", PAGE_A, 0.9)]
    deps = news_deps(tmp_path, fake_llm, fake_search, None)
    queue_one_claim(fake_llm, time_sensitive=True)
    fake_llm.queues["assess_evidence[claim 1]"] = [assess((1, "refutes", QUOTE_A))]

    rec = await run(deps, CheckRequest(text="Some long enough claim text.", mode="news"))

    assert rec.claims[0].search == "web"


def test_news_provider_without_key_is_a_startup_problem():
    from app.config import startup_problems

    s = settings(news_provider="gnews", news_api_key=" ")
    assert any("NEWS_API_KEY" in p for p in startup_problems(s))
    assert not any("NEWS_API_KEY" in p for p in startup_problems(settings()))
