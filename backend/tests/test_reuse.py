"""Repeated claims reuse earlier work: no search, no model calls beyond finding the claims."""

from datetime import timedelta

import pytest
from conftest import raw_result
from test_pipeline import (
    PAGE_A,
    QUOTE_A,
    TEXT,
    assess,
    claim,
    deps,  # noqa: F401 - fixture
    queries,
    settings,
    verdict,
)

from app.pipeline import reuse
from app.pipeline.orchestrator import Deps, run_check
from app.schemas import CheckRecord, CheckRequest, ClaimExtraction
from app.search import SearchUnavailable
from app.usage import Quota

WALL = "The Great Wall of China is visible from space."


def queue_claim_check(fake_llm, label="FALSE", time_sensitive=False, stance="refutes") -> None:
    plan = queries("wall space")
    plan.time_sensitive = time_sensitive
    fake_llm.queue("plan_queries[claim 1]", plan)
    fake_llm.queue("assess_evidence[claim 1]", assess((1, stance, QUOTE_A)))
    fake_llm.queue("verdict_draft[claim 1]", verdict(label))
    fake_llm.queue("verdict_jury[claim 1]", verdict(label))


def queue_extraction(fake_llm, text: str = WALL) -> None:
    fake_llm.queue("extract_claims", ClaimExtraction(language="en", claims=[claim(1, text)]))


async def check(deps: Deps, id_: str, owner: str = "site", **req) -> CheckRecord:  # noqa: F811
    req = CheckRequest(**({"text": TEXT} | req))
    record = CheckRecord(
        id=id_, created_at="2026-10-14T00:00:00+00:00", status="queued", input_type="text",
        input_preview="x",
    )  # fmt: skip
    await deps.store.admit(record, Quota(owner=owner, rates=(), caps=()), want=3)
    await run_check(id_, req, deps)
    saved = await deps.store.get_check(id_)
    assert saved is not None and saved.error is None, saved
    return saved


@pytest.fixture(autouse=True)
def page(fake_search):
    fake_search.default = [raw_result("https://a.example/wall", PAGE_A)]


async def test_the_same_text_again_uses_no_model_and_no_search(deps, fake_llm, fake_search):  # noqa: F811
    queue_extraction(fake_llm)
    queue_claim_check(fake_llm)
    first = await check(deps, "one")
    calls, searches = len(fake_llm.calls), len(fake_search.queries)

    second = await check(deps, "two", text=f"  {TEXT} ")
    assert (len(fake_llm.calls), len(fake_search.queries)) == (calls, searches)
    [a], [b] = first.claims, second.claims
    assert a.cached_at is None and b.cached_at is not None
    assert b.result == a.result and b.evidence == a.evidence
    assert (first.claims_counted, second.claims_counted) == (1, 1)  # both answered a claim
    done = [e for e in deps.events.history("two") if e["type"] == "claim_done"]
    assert done[0]["cached_at"] == b.cached_at and done[0]["final"]["label"] == "FALSE"


async def test_the_same_claim_in_another_text_is_reused(deps, fake_llm, fake_search):  # noqa: F811
    queue_extraction(fake_llm)
    queue_claim_check(fake_llm)
    await check(deps, "one")
    searches = len(fake_search.queries)
    other = "the great wall of  China is visible from space"
    queue_extraction(fake_llm, other)
    second = await check(deps, "two", text="Everybody knows it: the wall can be seen from space.")
    assert second.claims[0].cached_at and second.claims[0].text == other
    assert len(fake_search.queries) == searches


async def test_fresh_checks_again_and_renews_the_cache(deps, fake_llm, fake_search):  # noqa: F811
    queue_extraction(fake_llm)
    queue_claim_check(fake_llm)
    await check(deps, "one")
    queue_extraction(fake_llm)
    queue_claim_check(fake_llm, label="TRUE", stance="supports")
    again = await check(deps, "two", fresh=True)
    assert again.claims[0].cached_at is None and again.claims[0].result.final.label == "TRUE"
    third = await check(deps, "three")
    assert third.claims[0].cached_at and third.claims[0].result.final.label == "TRUE"


@pytest.mark.parametrize(
    "label, time_sensitive, hours",
    [("FALSE", False, 168), ("FALSE", True, 6), ("UNVERIFIED", False, 6)],
)
async def test_how_long_a_result_is_kept(deps, fake_llm, label, time_sensitive, hours):  # noqa: F811
    start = deps.store.now()
    deps.store.now = lambda: start
    queue_extraction(fake_llm)
    queue_claim_check(fake_llm, label=label, time_sensitive=time_sensitive)
    first = await check(deps, "one")
    key = reuse.claim_key(claim(1, WALL), "en", "auto", deps)
    deps.store.now = lambda: start + timedelta(hours=hours, seconds=-1)
    assert (await reuse.get_claim(key, claim(1, WALL), deps)).result == first.claims[0].result
    deps.store.now = lambda: start + timedelta(hours=hours, seconds=1)
    assert await reuse.get_claim(key, claim(1, WALL), deps) is None


async def test_results_without_evidence_are_not_kept(deps, fake_llm, fake_search):  # noqa: F811
    fake_search.default = []
    queue_extraction(fake_llm)
    fake_llm.queue("plan_queries[claim 1]", queries("wall space"))
    await check(deps, "one")
    fake_search.default = [raw_result("https://a.example/wall", PAGE_A)]
    queue_claim_check(fake_llm)
    second = await check(deps, "two")  # the claims are reused, the empty result is not
    assert second.claims[0].cached_at is None and second.claims[0].result.final.label == "FALSE"


async def test_failed_claims_are_not_kept_and_not_counted(deps, fake_llm, fake_search):  # noqa: F811
    two = ClaimExtraction(language="en", claims=[claim(1, WALL), claim(2, "Water boils at 100 C.")])
    fake_llm.queue("extract_claims", two)
    queue_claim_check(fake_llm)
    fake_llm.queue("plan_queries[claim 2]", SearchUnavailable("down"))
    first = await check(deps, "one")
    assert [c.failed for c in first.claims] == [False, True] and first.claims_counted == 1
    fake_llm.queue("plan_queries[claim 2]", SearchUnavailable("still down"))
    second = await check(deps, "two")
    assert second.claims[0].cached_at and second.claims[1].failed


async def test_zero_hours_turns_the_claim_cache_off(deps, fake_llm):  # noqa: F811
    deps.settings = settings(claim_cache_hours=0, claim_cache_hours_recent=0)
    for id_ in ("one", "two"):
        queue_claim_check(fake_llm)
        if id_ == "one":
            queue_extraction(fake_llm)
        assert (await check(deps, id_)).claims[0].cached_at is None


async def test_customers_can_be_kept_apart(deps, fake_llm):  # noqa: F811
    deps.settings = settings(share_cache_between_customers=False)
    for owner in ("key:a", "key:b"):
        queue_extraction(fake_llm)
        queue_claim_check(fake_llm)
        assert (await check(deps, f"{owner}1", owner)).claims[0].cached_at is None
        assert (await check(deps, f"{owner}2", owner)).claims[0].cached_at


async def test_the_reserved_claims_limit_the_check(deps, fake_llm):  # noqa: F811
    two = ClaimExtraction(language="en", claims=[claim(1, WALL), claim(2, "Water boils at 100 C.")])
    fake_llm.queue("extract_claims", two)
    queue_claim_check(fake_llm)
    record = CheckRecord(id="x", created_at="2026-10-14", status="queued", input_type="text",
                         input_preview="x")  # fmt: skip
    await deps.store.admit(record, Quota("key:a", (), (), monthly_claims=1), want=3)
    await run_check("x", CheckRequest(text=TEXT), deps)
    saved = await deps.store.get_check("x")
    assert len(saved.claims) == 1 and [c.id for c in saved.skipped_claims] == [2]


async def test_a_check_given_up_on_while_queued_does_not_run(deps, fake_llm):  # noqa: F811
    record = CheckRecord(id="x", created_at="2026-10-14", status="queued", input_type="text",
                         input_preview="x")  # fmt: skip
    await deps.store.admit(record, Quota("key:a", (), ()), want=3)
    real_get = deps.store.get_check

    async def get_then_give_up(check_id):
        found = await real_get(check_id)
        deps.store.get_check = real_get
        await deps.store.fail_checks([check_id], "The server restarted.")
        return found

    deps.store.get_check = get_then_give_up
    await run_check("x", CheckRequest(text=TEXT), deps)
    assert fake_llm.calls == []
    assert deps.events.history("x") == [{"type": "error", "message": "The server restarted."}]


@pytest.mark.parametrize(
    "a, b, same",
    [
        ("Water is wet.", "  water   is WET", True),
        ("It’s “big”.", 'It\'s "big"', True),
        ("The rate was .5% in 2020.", "The rate was 5% in 2020.", False),
        ("120 equals 5!", "120 equals 5", False),
        ("10² is 100", "102 is 100", False),
        ("It rose 1.5%", "It rose 15%", False),
        ("It is not true", "It is true", False),
    ],
)
def test_normalize_claim(a, b, same):
    assert (reuse.normalize_claim(a) == reuse.normalize_claim(b)) is same


async def test_anything_that_changes_the_answer_changes_the_key(deps, monkeypatch):  # noqa: F811
    c = claim(1, WALL)
    deps.news = object()
    keys = {reuse.claim_key(c, "en", mode, deps) for mode in ("auto", "news", "web")}
    keys.add(reuse.claim_key(c, "de", "web", deps))
    for kw in ({"model_judge": "nvidia/other"}, {"thinking_fast": True}, {"source_chars": 9},
               {"tavily_search_depth": "advanced"}, {"news_provider": "tavily"}):  # fmt: skip
        deps.settings = settings(**kw)
        keys.add(reuse.claim_key(c, "en", "web", deps))
    monkeypatch.setattr(reuse, "_prompts_fingerprint", lambda: "a changed prompt")
    keys.add(reuse.claim_key(c, "en", "web", deps))
    assert len(keys) == 10
    deps.news, deps.settings = None, settings()
    monkeypatch.undo()
    assert len({reuse.claim_key(c, "en", m, deps) for m in ("auto", "news", "web")}) == 1
