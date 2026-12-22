"""Runs claims through the app's own pipeline and records what happened.

For each claim the shared steps (plan queries, search, assess evidence) run once, so both modes
judge the same sources and quotes. Then:
  single = the draft verdict of MODEL_FAST alone (same code checks, no jury, no debate)
  jury   = the full jury step: draft + independent MODEL_JUDGE verdict, debate on disagreement
The shared steps count in the cost and time of both modes.

With stages on, each claim also gets a "gold" run: the pipeline is handed the page we know to
settle the claim instead of search results, and may not search. This measures reading and
judging without search.

This never calls run_check, so the app's cache of finished claims is not used.
"""

import asyncio
import dataclasses
import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from app.config import Settings
from app.events import EventBus
from app.llm import LLM
from app.news import news_from_settings
from app.pipeline.evidence import assess_evidence, usable
from app.pipeline.jury import run_jury
from app.pipeline.orchestrator import Deps, gather_sources, wants_news
from app.pipeline.queries import plan_searches
from app.pipeline.verdict import verdict
from app.schemas import Evidence, ExtractedClaim, Source
from app.search import (
    ADVANCED_CREDITS,
    BASIC_CREDITS,
    EXTRACT_CREDITS,
    RAW_CACHE_CHARS,
    IngestError,
    RawResult,
    Search,
    collect_sources,
    page_date,
    url_date,
)
from app.store import Store
from app.trace import Trace, use_trace

from .claims import Claim

MODES = ("single", "jury")
LANGUAGE = "en"
GOLD_CACHE_HOURS = 30 * 24  # the same page text in every run, so runs can be compared
MAX_FAILED_IN_A_ROW = 5  # then stop: the key or the credit is probably used up

Record = dict[str, Any]


def make_deps(settings: Settings) -> Deps:
    store = Store(settings.data_dir)
    return Deps(
        settings=settings,
        llm=LLM(
            settings.nebius_base_url,
            settings.nebius_api_key,
            modes=settings.structured_modes,
            thinking=settings.thinking,
        ),
        search=Search(
            settings.tavily_api_key,
            store,
            depth=settings.tavily_search_depth,
            max_results=settings.tavily_max_results,
            raw_content=settings.tavily_raw_content,
            chunks_per_source=settings.tavily_chunks_per_source,
            cache_hours=settings.evidence_cache_hours,
            # Only extract_url uses this, and only for evidence pages here: read as much of
            # such a page as search results give (it keeps twice this many characters).
            max_input_chars=RAW_CACHE_CHARS // 2,
        ),
        store=store,
        events=EventBus(),
        semaphore=asyncio.Semaphore(1),
        news=news_from_settings(settings, store),
    )


# ---------------------------------------------------------------- search clients


def is_own_test_set(url: str) -> bool:
    """The claims, their labels and second opinions on them are public on GitHub, also in tests,
    documents and commits. Found by the search, they would hand the pipeline our own answers. So
    no page of this repository, or of a copy with the same name, may be a source, and neither may
    the website, which shows checked claims."""
    url = url.lower()
    if "github" in url and "/eval/" in url:
        return True  # perhaps a copy with another name, or an archived page
    parts = urlsplit(url)
    host = parts.hostname or ""
    if "github" in host:
        return "verity" in parts.path.split("/")
    return host.startswith("verity") and host.endswith(".vercel.app")


class CountedSearch:
    """The app's search client for one step of one claim. Counts the web searches and how many
    of them came from the cache (those cost no credit), and drops our own test set from the
    results."""

    def __init__(self, inner: Any, trace: Trace):
        self.inner = inner
        self.trace = trace
        self.searches = 0
        self.cached = 0

    async def search_web(self, query: str) -> list[RawResult]:
        # In a task of its own: the trace it sets there does not replace the claim's.
        results, credits = await asyncio.create_task(self._search(query))
        self.trace.search_credits += credits
        self.searches += 1
        self.cached += credits == 0
        return [r for r in results if not is_own_test_set(r["url"])]

    async def _search(self, query: str) -> tuple[list[RawResult], float]:
        own = Trace()
        own.fresh = self.trace.fresh
        use_trace(own)
        return await self.inner.search_web(query), own.search_credits

    async def extract_url(self, url: str) -> str:
        return await self.inner.extract_url(url)


class NoSearch:
    """For the verdicts of gold runs: the jury's extra search round finds nothing."""

    async def search_web(self, query: str) -> list[RawResult]:
        return []


# ---------------------------------------------------------------- one claim


class Step:
    """One measured part of a run: its own trace, search counts and time."""

    def __init__(self, deps: Deps, *, fresh: bool):
        self.trace = Trace(
            prices=deps.settings.prices, credit_price=deps.settings.price_tavily_credit
        )
        self.trace.fresh = fresh
        use_trace(self.trace)  # for the clients that count credits themselves
        self.search = CountedSearch(deps.search, self.trace)
        self.deps = dataclasses.replace(deps, search=self.search)
        self._started = time.perf_counter()
        self.duration_s = 0.0

    def stop(self) -> None:
        self.duration_s = time.perf_counter() - self._started


def _usage(*steps: Step) -> dict[str, Any]:
    """What the steps used together. Model and search cost stay apart; `cost_usd` is both."""
    model_costs = [e.cost_usd for s in steps for e in s.trace.entries]
    model = None if None in model_costs else round(sum(model_costs), 6)
    credits = round(sum(s.trace.search_credits for s in steps), 2)
    search = round(sum(s.trace.search_credits * s.trace.credit_price for s in steps), 6)
    return {
        "model_calls": len(model_costs),
        "model_cost_usd": model,
        "search_credits": credits,
        "search_cost_usd": search,
        "cost_usd": None if model is None else round(model + search, 6),
        "duration_s": round(sum(s.duration_s for s in steps), 2),
    }


def _billed(*steps: Step) -> dict[str, float]:
    """What a record adds to the totals of the run. The shared steps happen once, so only the
    first record of a claim carries them; failed claims are paid for too."""
    return {
        "searches": sum(s.search.searches for s in steps),
        "searches_cached": sum(s.search.cached for s in steps),
        "billed_credits": round(sum(s.trace.search_credits for s in steps), 2),
        "billed_model_usd": round(sum(e.cost_usd or 0 for s in steps for e in s.trace.entries), 6),
    }


@dataclass
class Prepared:
    """The shared steps of one claim: the same sources and evidence for both modes."""

    sources: list[Source]
    evidence: list[Evidence]
    settled: tuple[str, int] | None = None  # (label, confidence) decided in code, no verdict call


async def _assess(claim: ExtractedClaim, sources: list[Source], step: Step) -> Prepared:
    """The evidence step, and the two cases the app settles without a verdict call."""
    if not sources:
        return Prepared([], [], ("UNVERIFIED", 0))
    evidence = await assess_evidence(
        claim.text, sources, step.deps, step.trace, f"assess_evidence[claim {claim.id}]"
    )
    return Prepared(sources, evidence, None if usable(evidence) else ("UNVERIFIED", 10))


async def prepare_search(claim: ExtractedClaim, step: Step, search: str) -> Prepared:
    deps = step.deps
    queries, plan = await plan_searches(claim, deps, step.trace)
    news = wants_news(search, plan.time_sensitive, deps)
    sources, _ = await gather_sources(claim, [q.query for q in queries], news, deps)
    return await _assess(claim, sources, step)


async def gold_page(url: str, deps: Deps) -> str:
    """Text of an evidence page, through the search client and kept for a month. Raises
    IngestError when it cannot be read, after one more try."""
    key = f"bench:gold:{hashlib.sha256(url.encode()).hexdigest()}"
    if text := await deps.store.result_get(key):
        return text
    try:
        text = await deps.search.extract_url(url)
    except IngestError:
        text = await deps.search.extract_url(url)
    await deps.store.result_put(key, text, GOLD_CACHE_HOURS)
    return text


async def prepare_gold(claim: ExtractedClaim, url: str, step: Step) -> Prepared:
    """The evidence page as the only source, cut to the passages that match the claim in the
    same way as a search result."""
    text = await gold_page(url, step.deps)
    page = RawResult(url=url, title=url, content=text, favicon=None, score=1.0, raw_content=text)
    page["published_date"] = url_date(url) or page_date(text)
    budget = step.deps.settings.source_chars
    sources = collect_sources(
        [[page]], max_per_domain=1, max_total=1, source_chars=budget, claim=claim.text
    )
    return await _assess(claim, sources, step)


async def run_mode(claim: ExtractedClaim, prep: Prepared, mode: str, step: Step) -> Record:
    """The verdict step of one mode: what it decided, on which evidence."""
    evidence, explanation = prep.evidence, ""
    agreed = debated = None
    if prep.settled:
        label, confidence = prep.settled
        if mode == "jury":
            agreed, debated = True, False
    elif mode == "single":
        v = await verdict(
            claim.text, usable(evidence), LANGUAGE, step.deps, step.trace,
            model=step.deps.settings.model_fast, step=f"verdict_draft[claim {claim.id}]",
        )  # fmt: skip
        label, confidence, explanation = v.label, v.confidence, v.explanation
    else:
        result, _, evidence = await run_jury(
            claim.id, claim.text, prep.sources, evidence, LANGUAGE, step.deps, step.trace,
            emit=lambda *a, **k: None,
        )  # fmt: skip
        v = result.final
        label, confidence, explanation = v.label, v.confidence, v.explanation
        agreed, debated = result.agreed, result.debated
    return {
        "predicted": label,
        "confidence": confidence,
        "explanation": explanation,
        "agreed": agreed,
        "debated": debated,
        "evidence": [
            {"url": e.source.url, "stance": e.stance, "verified": e.quote_verified,
             "quote": e.quote, "context": e.context}
            for e in evidence
        ],
    }


async def evaluate(
    item: Claim, run: str, modes: list[str], deps: Deps, *, search: str = "web", fresh: bool = True
) -> list[Record]:
    """One claim, one run ("search" or "gold"): the shared steps once, then each mode. Errors
    are recorded, not raised."""
    claim = ExtractedClaim(id=1, text=item["claim"], checkworthy=True, reason="benchmark")

    def record(mode: str, billed: dict, **found: Any) -> Record:
        return {"id": item["id"], "run": run, "mode": mode, **billed, **found}

    def failed(mode: str, billed: dict, e: Exception) -> Record:
        return record(mode, billed, predicted=None, error=f"{type(e).__name__}: {str(e)[:300]}")

    shared = Step(deps, fresh=fresh)
    try:
        if run == "gold":
            prep = await prepare_gold(claim, item["evidence_url"], shared)
            deps = dataclasses.replace(deps, search=NoSearch())
        else:
            prep = await prepare_search(claim, shared, search)
    except IngestError:
        skipped = "the evidence page could not be read"
        return [record(m, _billed(), predicted=None, skipped=skipped) for m in modes]
    except Exception as e:  # noqa: BLE001 - recorded per claim, the run continues
        first, *others = modes
        return [failed(first, _billed(shared), e)] + [failed(m, _billed(), e) for m in others]
    shared.stop()
    out = []
    for mode in modes:
        step = Step(deps, fresh=fresh)
        to_pay = [step] if out else [shared, step]
        try:
            result = await run_mode(claim, prep, mode, step)
        except Exception as e:  # noqa: BLE001
            out.append(failed(mode, _billed(*to_pay), e))
            continue
        step.stop()
        out.append(record(mode, _billed(*to_pay), **result, **_usage(shared, step), error=None))
    return out


# ---------------------------------------------------------------- many claims

Unit = tuple[Claim, str]  # a claim and the run it still needs


def pending_units(
    claims: list[Claim], modes: list[str], stages: bool, records: list[Record]
) -> list[Unit]:
    """What is left to run. A claim with a failed mode runs again in every mode, so that both
    modes are always compared on the same evidence."""
    done = {(r["id"], r["run"], r["mode"]) for r in records if not r.get("error")}
    runs = ["search", "gold"] if stages else ["search"]
    return [
        (c, run)
        for c in claims
        for run in runs
        if (run == "search" or c.get("evidence_url"))
        and any((c["id"], run, m) not in done for m in modes)
    ]


async def run_all(
    units: list[Unit],
    modes: list[str],
    deps: Deps,
    *,
    concurrency: int,
    on_record: Callable[[Record], None] | None = None,
    search: str = "web",
    fresh: bool = True,
) -> list[Record]:
    """Run the units at most `concurrency` at a time. Stops early when units keep failing."""
    slots = asyncio.Semaphore(concurrency)
    records: list[Record] = []
    failed_in_a_row = 0

    async def one(item: Claim, run: str) -> None:
        nonlocal failed_in_a_row
        async with slots:
            if failed_in_a_row >= MAX_FAILED_IN_A_ROW:
                return
            found = await evaluate(item, run, modes, deps, search=search, fresh=fresh)
            failed = any(r.get("error") for r in found)
            failed_in_a_row = failed_in_a_row + 1 if failed else 0
            for r in found:
                records.append(r)
                if on_record:
                    on_record(r)

    await asyncio.gather(*(one(*unit) for unit in units))
    return records


def estimate_credits(units: list[Unit], modes: list[str], s: Settings) -> tuple[float, float]:
    """Fewest and most Tavily credits the units can use: the planned searches, plus the jury's
    extra searches when every claim needs them, plus reading the evidence pages."""
    per_search = ADVANCED_CREDITS if s.tavily_search_depth == "advanced" else BASIC_CREDITS
    searches = sum(1 for _, run in units if run == "search")
    low = searches * s.queries_per_claim * per_search + (len(units) - searches) * EXTRACT_CREDITS
    extra = searches * s.max_extra_queries * per_search if "jury" in modes else 0
    return round(low, 1), round(low + extra, 1)
