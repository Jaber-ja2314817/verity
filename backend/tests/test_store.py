import asyncio
import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from conftest import put_check

from app.apikeys import ApiKey, hash_key
from app.db import PgDb, Schema
from app.schemas import (
    CheckRecord,
    ClaimResult,
    JuryResult,
    Verdict,
)
from app.store import INTERRUPTED_MESSAGE, PgStore, Store, make_store, new_id
from app.tables import SCHEMA
from app.usage import DailyCap, Quota, RateRule, Refused

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
DAY, MONTH = "2026-12-22", "2026-12"


@pytest.fixture
def store(any_store):
    any_store.now = lambda: NOW
    return any_store


def record(id_: str, status: str = "queued", **kw) -> CheckRecord:
    return CheckRecord(
        id=id_,
        created_at="2026-10-14T00:00:00+00:00",
        status=status,
        input_type="text",
        input_preview="hello",
        **kw,
    )


def claim(i: int, **kw) -> ClaimResult:
    v = Verdict(label="TRUE", confidence=90, explanation="e", cited_source_ids=[1])
    result = JuryResult(draft=v, jury=v, agreed=True, debated=False, final=v)
    return ClaimResult(id=i, text=f"claim {i}", queries=[], evidence=[], result=result, **kw)


def quota(owner="key:k1", *, rate=100, daily=100, site=100, claims: int | None = 100) -> Quota:
    return Quota(
        owner=owner,
        rates=(RateRule(f"rate:{owner}", rate, 60, "slow down {seconds}s, {limit} a minute"),),
        caps=(
            DailyCap(f"checks:{owner}", daily, "daily quota used"),
            DailyCap("site", site, "site is full", status=503),
        ),
        monthly_claims=claims,
        claims_message="all {cap} claims used",
    )


async def counts(store: Store, owner="key:k1") -> tuple[int, int, int]:
    """(checks today, site checks today, claims this month)"""
    return (
        await store.usage(f"checks:{owner}", DAY),
        await store.usage("site", DAY),
        await store.usage(f"claims:{owner}", MONTH),
    )


# ---- checks
async def test_check_roundtrip_and_upsert(store):
    cid = new_id()
    await put_check(store, record(cid))
    assert (await store.get_check(cid)) == record(cid)
    assert await store.save_check(record(cid, "running")) is True
    assert (await store.get_check(cid)).status == "running"
    assert await store.save_check(record(cid, "done")) is True
    assert (await store.get_check(cid)).status == "done"
    assert await store.get_check("nope") is None


async def test_a_finished_check_never_changes_again(store):
    await put_check(store, record("a", "running"))
    assert await store.save_check(record("a", "error", error="interrupted")) is True
    assert await store.save_check(record("a", "running")) is False
    assert await store.save_check(record("a", "done")) is False
    assert (await store.get_check("a")).error == "interrupted"


async def test_a_deleted_check_does_not_come_back(store):
    """Its server may have been asleep while the account, and with it the check, was deleted."""
    rec = record("a", input="private")
    await store.admit(rec, quota(), want=3)
    await store.db.run("DELETE FROM checks")
    for status in ("running", "done"):
        rec.status = status
        assert await store.save_check(rec) is False
    assert await store.get_check("a") is None


async def test_record_stored_before_input_field_still_loads(store):
    old = record("old").model_dump()
    for field in ("input", "claim_limit", "claims_counted"):
        del old[field]
    await store.db.run(
        "INSERT INTO checks (id, created_at, status, record_json) VALUES (?, ?, ?, ?)",
        ("old", old["created_at"], "done", json.dumps(old)),
    )
    loaded = await store.get_check("old")
    assert loaded is not None and loaded.input == "" and loaded.input_preview == "hello"


async def test_save_check_serializes_at_call_time(tmp_path):
    store = Store(tmp_path)
    for final in ("running", "done"):
        await put_check(store, record(final))
        rec = record(final, final)
        pending = asyncio.create_task(store.save_check(rec))
        await asyncio.sleep(0)  # the save has started and now waits for its worker thread
        rec.error = "changed while the write waits"
        await pending
        assert (await store.get_check(final)).error is None
    store.close()


async def test_concurrent_saves_keep_call_order(tmp_path):
    store = Store(tmp_path)
    await put_check(store, record("r1"))
    recs = [record("r1", status) for status in ("queued", "running", "done")]
    await asyncio.gather(*(store.save_check(r) for r in recs))
    assert (await store.get_check("r1")).status == "done"
    store.close()


async def test_fail_unfinished_marks_only_open_checks(store):
    for cid, status in [("a", "queued"), ("b", "running"), ("c", "done"), ("d", "error")]:
        await put_check(store, record(cid, status))
    assert await store.has_unfinished()
    assert sorted(await store.fail_unfinished()) == ["a", "b"]
    assert await store.fail_unfinished() == [] and not await store.has_unfinished()
    a, c = await store.get_check("a"), await store.get_check("c")
    assert (a.status, a.error) == ("error", INTERRUPTED_MESSAGE)
    assert c.status == "done"


async def test_fail_checks_marks_only_the_given_open_checks(store):
    await put_check(store, record("a", "running"))
    await put_check(store, record("b", "running"))
    await put_check(store, record("c", "done"))
    assert await store.fail_checks(["a", "c", "missing"], "restarted") == ["a"]
    assert (await store.get_check("a")).status == "error"
    assert (await store.get_check("b")).status == "running"
    assert (await store.get_check("c")).status == "done"


async def test_only_checks_whose_server_went_silent_are_failed(store):
    """However long a check has waited or run: what counts is when its server last spoke."""
    for id_ in ("dead", "alive", "here"):
        await store.admit(record(id_), quota(), want=3)
    store.now = lambda: NOW + timedelta(seconds=290)
    await store.keep_alive(["alive"])
    await store.keep_alive([])
    store.now = lambda: NOW + timedelta(seconds=400)
    assert await store.fail_unfinished(300, running_here={"here"}) == ["dead"]
    assert (await counts(store))[2] == 6  # its claims were given back
    assert (await store.get_check("alive")).status == "queued"


async def test_a_check_from_before_servers_reported_is_judged_by_its_age(store):
    old, young = record("old", "running"), record("young", "running")
    young.created_at = (NOW - timedelta(seconds=299)).isoformat()
    await put_check(store, old)
    await put_check(store, young)
    assert await store.fail_unfinished(300) == ["old"]


# ---- admission: everything is counted, or nothing
async def test_admit_saves_the_check_and_counts_it(store):
    rec = record("a")
    await store.admit(rec, quota(), want=3)
    assert rec.claim_limit == 3
    assert await store.get_check("a") == rec
    assert await store.check_owner("a") == "key:k1"
    assert await counts(store) == (1, 1, 3)


@pytest.mark.parametrize(
    "kw, message, status, retry_after",
    [
        ({"rate": 0}, "slow down 60s, 0 a minute", 429, 60),
        ({"daily": 0}, "daily quota used", 429, 12 * 3600),
        ({"site": 0}, "site is full", 503, 12 * 3600),
        ({"claims": 0}, "all 0 claims used", 429, (9 * 24 + 12) * 3600),
    ],
)
async def test_a_refused_check_counts_nothing(store, kw, message, status, retry_after):
    with pytest.raises(Refused) as e:
        await store.admit(record("a"), quota(**kw), want=3)
    assert (e.value.message, e.value.status, e.value.retry_after) == (message, status, retry_after)
    assert await counts(store) == (0, 0, 0)
    assert await store.get_check("a") is None
    assert await store.db.one("SELECT COUNT(*) FROM rate_windows") == (0,)


async def test_the_last_claims_of_the_month_limit_the_check(store):
    await store.admit(record("a"), quota(claims=4), want=3)
    last = record("b")
    await store.admit(last, quota(claims=4), want=3)
    assert last.claim_limit == 1
    with pytest.raises(Refused, match="still running hold") as held:
        await store.admit(record("c"), quota(claims=4), want=3)
    assert held.value.retry_after == 30  # they may use fewer than they reserved
    assert await counts(store) == (2, 2, 4) and await store.claims_held("key:k1", MONTH) == 4
    await store.save_check(record("a", "done", claims=[claim(1), claim(2), claim(3)]))
    await store.save_check(record("b", "done", claims=[claim(1)]))
    with pytest.raises(Refused, match="all 4 claims used") as used:
        await store.admit(record("c"), quota(claims=4), want=3)
    assert used.value.retry_after == 9 * 86400 + 12 * 3600
    store.now = lambda: datetime(2027, 1, 1, tzinfo=UTC)  # a new month starts at 0
    await store.admit(record("c"), quota(claims=4), want=3)


async def test_a_dead_check_does_not_hold_claims(store):
    """Its server is gone, and no other server may have noticed yet."""
    await store.admit(record("dead"), quota(claims=3), want=3)
    with pytest.raises(Refused, match="still running hold"):
        await store.admit(record("a"), quota(claims=3), want=3)
    store.now = lambda: NOW + timedelta(seconds=310)
    last = record("a")
    await store.admit(last, quota(claims=3), want=3)
    assert last.claim_limit == 3 and await counts(store) == (2, 2, 3)
    assert (await store.get_check("dead")).error == INTERRUPTED_MESSAGE


async def test_a_dead_check_holds_claims_from_none_of_several_requests(store):
    await store.admit(record("dead"), quota(claims=9), want=9)
    store.now = lambda: NOW + timedelta(seconds=310)
    requests = (store.admit(record(f"r{i}"), quota(claims=9), want=3) for i in range(3))
    assert await asyncio.gather(*requests, return_exceptions=True) == [None] * 3
    assert await counts(store) == (4, 4, 9)


async def test_no_monthly_limit_still_counts(store):
    for i in range(3):
        await store.admit(record(f"r{i}"), quota(claims=None), want=3)
    assert (await counts(store))[2] == 9


async def test_concurrent_admissions_never_pass_a_limit(store):
    async def admit(i: int, q: Quota) -> bool:
        try:
            await store.admit(record(f"{q.owner}{i}"), q, want=3)
            return True
        except Refused:
            return False

    for owner, kw, expected in [
        ("key:rate", {"rate": 4}, 4),
        ("key:day", {"daily": 5}, 5),
        ("key:claims", {"claims": 10}, 4),  # 3 + 3 + 3 + 1
    ]:
        q = quota(owner, **kw)
        results = await asyncio.gather(*(admit(i, q) for i in range(12)))
        assert results.count(True) == expected, owner
    assert await store.usage("claims:key:claims", MONTH) == 10
    assert await store.usage("site", DAY) == 13


# ---- settling: a finished check pays only for the claims it answered
async def test_unused_claims_are_given_back(store):
    rec = record("a")
    await store.admit(rec, quota(), want=3)
    rec.status = "running"
    await store.save_check(rec)
    assert (await counts(store))[2] == 3  # still reserved
    rec.status = "done"
    rec.claims = [claim(1), claim(2, failed=True)]
    rec.totals = {"cost_usd": 0.0281234}
    await store.save_check(rec)
    assert await counts(store) == (1, 1, 1)
    assert (await store.get_check("a")).claims_counted == 1
    assert await store.usage("cost:key:k1", MONTH) == 28123  # millionths of a dollar
    assert await store.usage("cached:key:k1", MONTH) == 0


async def test_a_failed_check_costs_no_claims(store):
    rec = record("a")
    await store.admit(rec, quota(), want=3)
    rec.status, rec.claims = "error", [claim(1)]
    await store.save_check(rec)
    assert (await counts(store))[2] == 0
    assert (await store.get_check("a")).claims_counted == 0


async def test_an_interrupted_check_is_settled_once(store):
    await store.admit(record("a"), quota(), want=3)
    await store.admit(record("b"), quota(), want=3)
    results = await asyncio.gather(*(store.fail_checks(["a"], "restarted") for _ in range(5)))
    assert sorted(results) == [[], [], [], [], ["a"]]
    late = record("a", "done", claims=[claim(1)])  # the first server was still alive after all
    assert await store.save_check(late) is False
    assert (await counts(store))[2] == 3  # b's reservation only


async def test_claims_are_settled_in_the_month_they_were_reserved(store):
    rec = record("a")
    await store.admit(rec, quota(), want=3)
    store.now = lambda: datetime(2027, 1, 1, tzinfo=UTC)
    rec.status, rec.claims = "done", [claim(1)]
    await store.save_check(rec)
    assert await store.usage("claims:key:k1", "2026-12") == 1
    assert await store.usage("claims:key:k1", "2027-01") == 0


async def test_reused_claims_are_counted_and_reported(store):
    rec = record("a")
    await store.admit(rec, quota(), want=3)
    rec.status = "done"
    rec.claims = [claim(1, cached_at="2026-12-20T00:00:00+00:00"), claim(2)]
    await store.save_check(rec)
    assert await store.usage_by_scope(MONTH) == {"claims:key:k1": 2, "cached:key:k1": 1}


async def test_history_lists_the_owners_checks_newest_first(store):
    for i, owner in enumerate(["key:a", "key:b", "key:a"]):
        rec = record(f"r{i}")
        rec.created_at = f"2026-12-2{i}T00:00:00+00:00"
        await store.admit(rec, quota(owner), want=1)
    assert [r.id for r in await store.list_checks("key:a")] == ["r2", "r0"]
    assert [r.id for r in await store.list_checks("key:a", limit=1)] == ["r2"]


# ---- caches
async def test_search_cache_hit_expiry_and_pruning(store):
    await store.cache_put("k", {"results": [1]})
    assert await store.cache_get("k", max_age_hours=24) == {"results": [1]}
    assert await store.cache_get("missing", max_age_hours=24) is None
    store.now = lambda: NOW + timedelta(hours=25)
    assert await store.cache_get("k", max_age_hours=24) is None
    await store.cache_put("new", {"results": [2]}, prune_hours=24)
    assert await store.db.all("SELECT key FROM search_cache") == [("new",)]


async def test_each_cached_result_has_its_own_expiry(store):
    await store.result_put("short", '"a"', ttl_hours=6)
    await store.result_put("long", '"b"', ttl_hours=168)
    store.now = lambda: NOW + timedelta(hours=7)
    assert await store.result_get("short") is None and await store.result_get("long") == '"b"'
    await store.result_put("long", '"c"', ttl_hours=1)
    assert await store.result_get("long") == '"c"'
    assert await store.db.one("SELECT COUNT(*) FROM result_cache") == (1,)  # "short" is gone


# ---- rate limits
async def test_sliding_window_is_exact_and_can_be_cleared(store):
    at = NOW

    def clock():
        return at

    store.now = clock
    assert await store.hit("a", 2, 60) is None
    at = NOW + timedelta(seconds=30)
    assert await store.hit("a", 2, 60) is None
    assert await store.hit("a", 2, 60) == 30
    assert await store.hit("b", 2, 60) is None  # another bucket
    at = NOW + timedelta(seconds=59.9)
    assert await store.hit("a", 2, 60) == 1
    at = NOW + timedelta(seconds=60)
    assert await store.hit("a", 2, 60) is None
    assert await store.hit("a", 2, 60) == 30
    await store.clear_hits("a")
    assert await store.hit("a", 2, 60) is None


async def test_concurrent_hits_never_pass_the_limit(store):
    results = await asyncio.gather(*(store.hit("a", 3, 60) for _ in range(12)))
    assert results.count(None) == 3


async def test_sweep_removes_only_expired_windows(store):
    await store.hit("old", 5, 10)
    await store.hit("new", 5, 100)
    store.now = lambda: NOW + timedelta(seconds=50)
    await store.sweep()
    assert await store.db.all("SELECT bucket FROM rate_windows") == [("new",)]


# ---- API keys
def api_key(id_: str, **kw) -> ApiKey:
    return ApiKey(id=id_, name="N", prefix="vrt_abcdef", created_at="2026-11-03T00:00:00+00:00",
                  rate_per_minute=5, daily_quota=2, **kw)  # fmt: skip


async def test_api_keys_are_stored_hashed_and_revoked(store):
    key = api_key("k1", monthly_claims=50)
    await store.create_api_key(key, hash_key("vrt_secret"))
    assert await store.get_api_key_by_hash(hash_key("vrt_secret")) == key
    assert await store.get_api_key_by_hash(hash_key("vrt_other")) is None
    assert await store.list_api_keys() == [key]

    assert await store.revoke_api_key("k1") is True
    assert await store.revoke_api_key("k1") is False  # already revoked
    revoked = await store.get_api_key_by_hash(hash_key("vrt_secret"))
    assert revoked is not None and revoked.revoked_at is not None


async def test_an_account_sees_and_revokes_only_its_own_keys(store):
    for id_, user in [("k1", "u1"), ("k2", "u2"), ("k3", None)]:
        await store.create_api_key(api_key(id_, user_id=user), hash_key(id_))
    assert [k.id for k in await store.list_api_keys("u1")] == ["k1"]
    assert len(await store.list_api_keys()) == 3
    assert await store.revoke_api_key("k2", user_id="u1") is False
    assert await store.revoke_api_key("k3", user_id="u1") is False
    assert await store.revoke_api_key("k1", user_id="u1") is True


# ---- the database layer
async def test_a_failed_transaction_leaves_nothing(store):
    with pytest.raises(RuntimeError):
        async with store.db.tx() as tx:
            await tx.run("DELETE FROM checks")
            await tx.run(
                "INSERT INTO usage_counters (scope, period, amount) VALUES (?, ?, ?)",
                ("x", "y", 1),
            )
            raise RuntimeError("boom")
    assert await store.usage("x", "y") == 0
    await put_check(store, record("still-works"))


async def test_a_failed_clean_up_does_not_fail_the_check(store, monkeypatch):
    async def broken():
        raise RuntimeError("boom")

    monkeypatch.setattr("app.store.SWEEP_EVERY", 1)
    monkeypatch.setattr(store, "sweep", broken)
    await store.admit(record("a"), quota(), want=3)
    assert await store.get_check("a") is not None


async def test_a_cache_the_database_cannot_serve_is_an_empty_cache(store, monkeypatch, caplog):
    """The check has other work that is already paid for."""
    await store.cache_put("k", {"a": 1})
    await store.result_put("k", "1", 1)
    assert await store.cache_get("k", 1) == {"a": 1} and await store.result_get("k") == "1"

    async def away(*_):
        raise ConnectionError("away")

    monkeypatch.setattr(store.db, "run", away)
    monkeypatch.setattr(store.db, "one", away)
    await store.cache_put("k", {"a": 2}, prune_hours=1)
    await store.result_put("k", "2", 1)
    assert await store.cache_get("k", 1) is None and await store.result_get("k") is None
    assert caplog.text.count("could not") == 4


async def test_an_attempt_can_be_taken_back(store):
    assert [await store.hit("b", 2, 60) for _ in range(2)] == [None, None]
    await store.take_back_hit("b")
    await store.take_back_hit("unknown")
    assert await store.hit("b", 2, 60) is None
    assert await store.hit("b", 2, 60) is not None


async def test_a_nul_character_is_no_server_error(store):
    assert await store.get_check("a\0b") is None
    await store.create_api_key(api_key("k\0"), hash_key("x"))
    assert len(await store.list_api_keys()) == 1


async def test_cancelled_calls_do_not_break_the_store(store):
    for i in range(20):
        task = asyncio.create_task(store.admit(record(f"r{i}"), quota(), want=3))
        await asyncio.sleep(i * 0.0005)  # cancel at a different point each time
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    await put_check(store, record("after"))
    assert await store.get_check("after") is not None
    saved = await store.db.one("SELECT COUNT(*) FROM checks WHERE owner IS NOT NULL")
    assert await counts(store) == (saved[0], saved[0], 3 * saved[0])  # all or nothing


OLD_TABLES = """
CREATE TABLE checks (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, status TEXT NOT NULL,
  record_json TEXT NOT NULL);
CREATE TABLE api_keys (id TEXT PRIMARY KEY, name TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE,
  prefix TEXT NOT NULL, created_at TEXT NOT NULL, revoked_at TEXT,
  rate_per_minute INTEGER NOT NULL, daily_quota INTEGER NOT NULL);
"""


async def check_upgraded(store: Store) -> None:
    [key] = await store.list_api_keys()
    assert (key.id, key.monthly_claims, key.user_id) == ("k1", None, None)
    assert (await store.get_check("old")).status == "done"
    assert await store.fail_unfinished() == ["open"]
    await store.admit(record("new"), quota(), want=1)


def old_rows() -> list[tuple[str, tuple]]:
    insert = "INSERT INTO checks VALUES (?, ?, ?, ?)"
    rows = [(insert, (r.id, r.created_at, r.status, r.model_dump_json()))
            for r in (record("old", "done"), record("open", "running"))]  # fmt: skip
    key = ("k1", "N", "h", "vrt_abc", "2026-11-03", None, 5, 100)
    return [*rows, ("INSERT INTO api_keys VALUES (?, ?, ?, ?, ?, ?, ?, ?)", key)]


async def test_a_sqlite_file_from_an_older_version_is_upgraded(tmp_path):
    conn = sqlite3.connect(tmp_path / "verity.db")
    conn.executescript(OLD_TABLES)
    for sql, params in old_rows():
        conn.execute(sql, params)
    conn.commit()
    conn.close()
    for _ in range(2):  # opening an upgraded file again is fine
        store = Store(tmp_path)
        store.close()
    store = Store(tmp_path)
    await check_upgraded(store)
    store.close()


async def test_a_postgres_database_from_an_older_version_is_upgraded(pg_url):
    import psycopg

    with psycopg.connect(pg_url) as conn:
        conn.execute(OLD_TABLES)
        for sql, params in old_rows():
            conn.execute(sql.replace("?", "%s"), params)
    store = PgStore(pg_url)
    await store.init()
    await check_upgraded(store)
    await store.aclose()


async def test_many_instances_can_start_on_an_empty_postgres_at_once(pg_url):
    stores = [PgStore(pg_url) for _ in range(6)]
    await asyncio.gather(*(s.init() for s in stores))
    await put_check(stores[0], record("a"))
    assert await stores[5].get_check("a") is not None
    await asyncio.gather(*(s.aclose() for s in stores))


async def test_limits_are_exact_across_postgres_instances(pg_url):
    stores = [PgStore(pg_url) for _ in range(3)]
    await asyncio.gather(*(s.init() for s in stores))

    async def admit(i: int) -> bool:
        try:
            await stores[i % 3].admit(record(f"r{i}"), quota(rate=9, daily=8, claims=10), want=3)
            return True
        except Refused:
            return False

    results = await asyncio.gather(*(admit(i) for i in range(30)))
    assert results.count(True) == 4  # 3 + 3 + 3 + 1 claims
    assert (await stores[0].usage_by_scope(stores[0].now().date().isoformat()[:7])) == {
        "claims:key:k1": 10
    }
    await asyncio.gather(*(s.aclose() for s in stores))


def test_make_store_picks_the_database(tmp_path):
    local = make_store(tmp_path)
    assert type(local) is Store
    local.close()
    assert isinstance(make_store(tmp_path, "postgresql://localhost/x"), PgStore)


async def test_a_connection_the_database_closed_is_replaced(pg_url):
    """Neon closes them when it goes to sleep."""
    import psycopg

    store = PgStore(pg_url)
    await store.init()
    await asyncio.gather(*(store.usage("x", "y") for _ in range(5)))
    with psycopg.connect(pg_url, autocommit=True) as conn:
        pids = [c.info.backend_pid for c in store.db.pool._pool]
        assert pids
        for pid in pids:
            conn.execute("SELECT pg_terminate_backend(%s)", (pid,))
    for i in range(len(pids) + 1):
        await store.admit(record(f"r{i}"), quota(), want=1)
    await store.aclose()


async def test_the_schema_can_change_while_checks_are_admitted_and_finished(pg_url):
    """A new version starts, several instances at once, on the database of a busy old one."""
    old = PgStore(pg_url)
    await old.init()
    stop, done = asyncio.Event(), 0

    async def busy(n: int) -> None:
        nonlocal done
        while not stop.is_set():
            rec = record(f"r{n}-{done}-{new_id()}")
            await old.admit(rec, quota(f"key:{n}", rate=10**6, daily=10**6, site=10**6,
                                       claims=None), want=3)  # fmt: skip
            rec.status, rec.claims = "done", [claim(1)]
            assert await old.save_check(rec)
            done += 1

    workers = [asyncio.create_task(busy(n)) for n in range(4)]
    for i in range(8):
        schema = Schema(
            SCHEMA.tables,
            (*SCHEMA.columns, ("checks", f"extra{i}", "TEXT")),
            (*SCHEMA.indexes, f"CREATE INDEX IF NOT EXISTS extra{i} ON usage_counters (amount)"),
        )
        new = [PgDb(pg_url, schema) for _ in range(3)]
        await asyncio.gather(*(db.open() for db in new))
        assert await new[0].all(f"SELECT extra{i} FROM checks LIMIT 1") is not None
        await asyncio.gather(*(db.aclose() for db in new))
    stop.set()
    await asyncio.gather(*workers)  # raises if any request was refused or killed
    assert done > 8 and await old.db._schema_is_current()
    await old.aclose()
