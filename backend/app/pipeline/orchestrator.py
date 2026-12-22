import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from openai import APIError

from ..config import Settings
from ..events import EventBus
from ..news import NewsUnavailable
from ..schemas import (
    CheckRecord,
    CheckRequest,
    ClaimExtraction,
    ClaimResult,
    ExtractedClaim,
    JuryResult,
    SearchMode,
    SearchRoute,
    Source,
    Verdict,
)
from ..search import IngestError, SearchUnavailable
from ..store import Store
from ..trace import Trace, mark_degraded, use_trace
from . import reuse
from .claims import extract_claims, select_claims
from .evidence import (
    assess_evidence,
    discarded_count,
    find_news_sources,
    find_sources,
    usable,
)
from .ingest import ingest
from .jury import run_jury
from .queries import plan_searches

log = logging.getLogger(__name__)

TIMEOUT_MESSAGE = "The check took too long. Try a shorter text."
GENERIC_MESSAGE = "Something went wrong while checking. Please try again."
SEARCH_DOWN_MESSAGE = "Web search is not responding right now. Please try again in a minute."
MODELS_DOWN_MESSAGE = "The AI models are not available right now. Please try again later."
CLAIM_FAILED = "Checking failed for this claim."
SAVE_RETRY_DELAY_S = 1.0
NO_SOURCES = "No sources found."
NO_USABLE_EVIDENCE = "Sources found but none directly addressed the claim."


def _utc_today() -> str:
    return datetime.now(UTC).date().isoformat()


@dataclass
class Deps:
    settings: Settings
    llm: Any  # app.llm.LLM or FakeLLM: async structured(*, trace, step, model, ...)
    search: Any  # app.search.Search or FakeSearch: async search_web(q), async extract_url(url)
    store: Store
    events: EventBus
    semaphore: asyncio.Semaphore
    today: Callable[[], str] = field(default=_utc_today)
    news: Any = None  # app.news.NewsSearch or a fake: async search_news(q); None = news off


def _settled(label: str, confidence: int, explanation: str) -> JuryResult:
    """A result decided in code (no jury): draft = jury = final."""
    v = Verdict(label=label, confidence=confidence, explanation=explanation, cited_source_ids=[])
    return JuryResult(draft=v, jury=v, agreed=True, debated=False, final=v)


async def run_check(check_id: str, req: CheckRequest, deps: Deps) -> None:
    """Run the whole pipeline for a check whose 'queued' record already exists in the store."""
    record = await deps.store.get_check(check_id)
    if record is None:
        log.error("check_id=%s run_check: no queued record", check_id)
        return

    async with deps.semaphore:
        started = time.perf_counter()
        record.status = "running"
        if not await deps.store.save_check(record):
            await _given_up(check_id, deps)
            return
        trace = Trace(
            prices=deps.settings.prices,
            on_record=lambda e: deps.events.emit(check_id, "model_call", **e.model_dump()),
            credit_price=deps.settings.price_tavily_credit,
        )
        trace.fresh = req.fresh
        use_trace(trace)
        error: str | None = None
        try:
            await asyncio.wait_for(
                _run(record, req, deps, trace), deps.settings.check_timeout_seconds
            )
        except IngestError as e:
            error = str(e)
            log.info("check_id=%s ingest failed: %s", check_id, e)
        except SearchUnavailable:
            error = SEARCH_DOWN_MESSAGE
            log.warning("check_id=%s web search unavailable", check_id, exc_info=True)
        except APIError:  # after the retries: refused key, no credit, model removed, outage
            error = MODELS_DOWN_MESSAGE
            log.exception("check_id=%s: Token Factory refused or did not answer", check_id)
        except TimeoutError:
            error = TIMEOUT_MESSAGE
            log.warning("check_id=%s timed out", check_id)
        except Exception:
            error = GENERIC_MESSAGE
            log.exception("check_id=%s failed", check_id)

        record.claims.sort(key=lambda c: c.id)
        record.trace = list(trace.entries)
        record.totals = trace.totals() | {"duration_s": round(time.perf_counter() - started, 1)}
        record.status = "error" if error else "done"
        record.error = error
        if not await _save_result(record, deps):
            await _given_up(check_id, deps)
            return
        if error:
            deps.events.emit(check_id, "error", message=error)
        else:
            deps.events.emit(check_id, "done", totals=record.totals)
        log.info("check_id=%s finished status=%s", check_id, record.status)


async def _save_progress(record: CheckRecord, deps: Deps) -> None:
    """The claims so far, for whoever opens the check meanwhile. Only the last save counts, so a
    database that is away for a moment does not cost a claim that is already paid for."""
    try:
        await deps.store.save_check(record)
    except Exception:  # noqa: BLE001 - whatever the database driver raises
        log.warning("check_id=%s: progress not saved", record.id, exc_info=True)


async def _save_result(record: CheckRecord, deps: Deps) -> bool:
    try:
        return await deps.store.save_check(record)
    except Exception:  # noqa: BLE001 - one lost connection must not lose the whole check
        log.warning("check_id=%s: result not saved, trying again", record.id, exc_info=True)
        await asyncio.sleep(SAVE_RETRY_DELAY_S)
        return await deps.store.save_check(record)


async def _given_up(check_id: str, deps: Deps) -> None:
    """The stored check had already ended. Another instance took this one for dead, stored it as
    failed and gave its claims back; or the first attempt to save the result did arrive. The
    visitor must hear what the stored record says."""
    stored = await deps.store.get_check(check_id)
    if stored and stored.status == "done":
        deps.events.emit(check_id, "done", totals=stored.totals)
        return
    log.warning("check_id=%s was already finished elsewhere", check_id)
    message = (stored and stored.error) or GENERIC_MESSAGE
    deps.events.emit(check_id, "error", message=message)


async def _run(record: CheckRecord, req: CheckRequest, deps: Deps, trace: Trace) -> None:
    check_id = record.id

    def emit(type_: str, **data) -> None:
        deps.events.emit(check_id, type_, **data)

    text, title = await ingest(req, deps)
    emit("ingest_done", chars=len(text), **({"title": title} if title else {}))

    if not deps.settings.share_cache:
        trace.cache_scope = await deps.store.check_owner(check_id) or ""
    extraction = await _find_claims(text, req, deps, trace)
    limit = record.claim_limit or deps.settings.max_claims
    kept, skipped = select_claims(extraction, limit)
    record.language = extraction.language
    record.skipped_claims = skipped
    emit(
        "claims_found",
        claims=[{"id": c.id, "text": c.text} for c in kept],
        skipped=len(skipped),
        language=extraction.language,
    )
    await _save_progress(record, deps)
    if not kept:
        return

    async def one(claim: ExtractedClaim) -> None:
        result = await _check_or_reuse(claim, extraction.language, req, deps, trace, emit)
        record.claims.append(result)
        await _save_progress(record, deps)

    outcomes = await asyncio.gather(*(one(c) for c in kept), return_exceptions=True)
    failures = [(c, o) for c, o in zip(kept, outcomes, strict=True) if isinstance(o, BaseException)]
    for claim, exc in failures:
        log.error("check_id=%s claim %s failed", check_id, claim.id, exc_info=exc)
    if failures and len(failures) == len(kept):
        raise failures[0][1]
    for claim, _ in failures:
        result = ClaimResult(
            id=claim.id,
            text=claim.text,
            queries=[],
            evidence=[],
            result=_settled("UNVERIFIED", 0, CLAIM_FAILED),
            failed=True,
        )
        record.claims.append(result)
        _emit_done(result, emit)
    if failures:
        await _save_progress(record, deps)


async def _find_claims(text: str, req: CheckRequest, deps: Deps, trace: Trace) -> ClaimExtraction:
    key = reuse.extraction_key(text, deps)
    if not req.fresh and (found := await reuse.get_extraction(key, deps)):
        return found
    extraction = await extract_claims(text, deps, trace)
    await reuse.put_extraction(key, extraction, deps)
    return extraction


async def _check_or_reuse(
    claim: ExtractedClaim,
    language: str,
    req: CheckRequest,
    deps: Deps,
    trace: Trace,
    emit: Callable[..., None],
) -> ClaimResult:
    """An earlier result for the same claim if there is one, else a new check of it."""
    key = reuse.claim_key(claim, language, req.mode, deps)
    if not req.fresh and (found := await reuse.get_claim(key, claim, deps)):
        _emit_done(found, emit)
        return found
    day = deps.today()
    result, recent, relative_date = await _check_claim(claim, language, req.mode, deps, trace, emit)
    await reuse.put_claim(
        key, result, recent=recent, relative_date=relative_date, day=day, deps=deps
    )
    return result


def _emit_done(c: ClaimResult, emit: Callable[..., None]) -> None:
    emit(
        "claim_done",
        claim_id=c.id,
        final=c.result.final.model_dump(),
        agreed=c.result.agreed,
        debated=c.result.debated,
        rechecked=c.result.rechecked,
        cached_at=c.cached_at,
        failed=c.failed,
    )


def wants_news(mode: SearchMode, time_sensitive: bool, deps: Deps) -> bool:
    """News search is used when it is configured and the mode asks for it: always in News mode,
    for recent-event claims in Auto mode, never in Web mode."""
    if deps.news is None or mode == "web":
        return False
    return mode == "news" or time_sensitive


async def gather_sources(
    claim: ExtractedClaim, queries: list[str], news: bool, deps: Deps
) -> tuple[list[Source], SearchRoute]:
    """News route: news API first; if it finds fewer than news_min_sources, one web query tops
    them up (1 Tavily call instead of 3). If the news API fails, the claim uses web search."""
    s = deps.settings
    if news:
        try:
            found = await find_news_sources(queries, deps, claim=claim.text)
        except NewsUnavailable as e:
            log.warning("claim %s: news search unavailable (%s); using web search", claim.id, e)
            mark_degraded()
        else:
            if len(found) >= s.news_min_sources:
                return found, "news"
            try:
                extra = await find_sources(
                    queries[:1],
                    deps,
                    claim=claim.text,
                    start_id=len(found) + 1,
                    exclude=found,
                    max_total=max(0, s.max_sources_per_claim - len(found)),
                )
            except SearchUnavailable:
                if not found:
                    raise
                log.warning("claim %s: web top-up failed; using news sources only", claim.id)
                mark_degraded()
                return found, "news"
            return found + extra, ("mixed" if found and extra else "news" if found else "web")
    return await find_sources(queries, deps, claim=claim.text), "web"


async def _check_claim(
    claim: ExtractedClaim,
    language: str,
    mode: SearchMode,
    deps: Deps,
    trace: Trace,
    emit: Callable[..., None],
) -> tuple[ClaimResult, bool, bool]:
    """Steps 3-8 for one claim, in order. Also returns whether it is about a recent event and
    whether it has words like "today" in it."""
    queries, plan = await plan_searches(claim, deps, trace)
    news = wants_news(mode, plan.time_sensitive, deps)
    emit("queries_planned", claim_id=claim.id, queries=[q.query for q in queries])

    sources, route = await gather_sources(claim, [q.query for q in queries], news, deps)
    emit(
        "sources_found",
        claim_id=claim.id,
        count=len(sources),
        domains=list(dict.fromkeys(x.domain for x in sources)),
        route=route,
    )

    evidence = []
    if not sources:
        result = _settled("UNVERIFIED", 0, NO_SOURCES)
    else:
        evidence = await assess_evidence(
            claim.text, sources, deps, trace, f"assess_evidence[claim {claim.id}]"
        )
        emit(
            "evidence_ready",
            claim_id=claim.id,
            verified=len(usable(evidence)),
            discarded=discarded_count(evidence),
        )
        if not usable(evidence):
            result = _settled("UNVERIFIED", 10, NO_USABLE_EVIDENCE)
        else:
            result, sources, evidence = await run_jury(
                claim.id, claim.text, sources, evidence, language, deps, trace, emit
            )

    checked = ClaimResult(
        id=claim.id,
        text=claim.text,
        queries=queries,
        evidence=evidence,
        result=result,
        search=route,
    )
    _emit_done(checked, emit)
    return checked, news or plan.time_sensitive, plan.relative_date
