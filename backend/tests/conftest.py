import os
import secrets
from collections import defaultdict

import pytest
from pydantic import BaseModel

from app.schemas import CheckRecord
from app.store import PgStore, Store
from app.trace import Trace

# e.g. postgresql://postgres@127.0.0.1:5432/postgres. CI sets it; without it, tests that need
# Postgres are skipped. Every test gets an empty schema of its own.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")


class FakeLLM:
    """Stands in for app.llm.LLM. Returns queued objects per step name and records calls."""

    def __init__(self):
        self.queues: dict[str, list[BaseModel | Exception]] = defaultdict(list)
        self.calls: list[dict] = []

    def queue(self, step: str, *results: BaseModel | Exception) -> None:
        self.queues[step].extend(results)

    async def structured(self, *, trace, step, model, system, user, schema, **_):
        self.calls.append({"step": step, "model": model, "system": system, "user": user})
        trace.record(step=step, model=model, usage=None, latency_s=0.0)
        if not self.queues[step]:
            raise AssertionError(f"FakeLLM: nothing queued for step {step!r}")
        result = self.queues[step].pop(0)
        if isinstance(result, Exception):
            raise result
        assert isinstance(result, schema), f"{step}: queued {type(result)}, expected {schema}"
        return result


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def trace() -> Trace:
    return Trace()


class FakeSearch:
    """Stands in for app.search.Search. Fixed results per query, fixed page for extract_url."""

    def __init__(self, results: dict | None = None, page: str = "", default: list | None = None):
        self.results: dict[str, list[dict]] = results or {}
        self.default: list[dict] = default or []  # returned for queries not in results
        self.page = page
        self.queries: list[str] = []
        self.extracted: list[str] = []

    async def search_web(self, query: str) -> list[dict]:
        self.queries.append(query)
        return list(self.results.get(query, self.default))

    async def extract_url(self, url: str) -> str:
        self.extracted.append(url)
        return self.page


def raw_result(url: str, content: str, score: float = 0.5, title: str = "T") -> dict:
    return {"url": url, "title": title, "content": content, "favicon": None, "score": score}


async def put_check(store: Store, record: CheckRecord) -> None:
    """A check without an owner or limits, as if it had been admitted."""
    await store.db.run(
        "INSERT INTO checks (id, created_at, status, record_json) VALUES (?, ?, ?, ?)",
        (record.id, record.created_at, record.status, record.model_dump_json()),
    )


@pytest.fixture
def fake_search() -> FakeSearch:
    return FakeSearch()


@pytest.fixture
def pg_url():
    """The address of an empty Postgres schema that is dropped after the test."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    import psycopg

    name = f"t_{secrets.token_hex(8)}"
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("SET lock_timeout = '10s'")  # a failed test may leave a transaction open
        conn.execute(f"CREATE SCHEMA {name}")
        joiner = "&" if "?" in TEST_DATABASE_URL else "?"
        yield f"{TEST_DATABASE_URL}{joiner}options=-csearch_path%3D{name}"
        conn.execute(f"DROP SCHEMA {name} CASCADE")


@pytest.fixture(params=["sqlite", "postgres"])
async def any_store(request, tmp_path):
    """The same test on both databases."""
    if request.param == "sqlite":
        store = Store(tmp_path)
    else:
        store = PgStore(request.getfixturevalue("pg_url"))
    await store.init()
    yield store
    await store.aclose()


@pytest.fixture(params=["sqlite", "postgres"])
def open_site(request, tmp_path, fake_llm, fake_search, monkeypatch):
    """Starts the app with these settings, on both databases. Returns a site_helpers.Site."""
    from site_helpers import Site
    from test_api import make_settings

    monkeypatch.setattr(
        "app.passwords.LOG_N", 4
    )  # hashing at full cost would take most of the time
    database_url = request.getfixturevalue("pg_url") if request.param == "postgres" else ""
    running = []

    def start(*, mailbox=None, paddle=None, **settings):
        base = {"public_url": "https://verity.example", "admin_secret": "a" * 32}
        s = make_settings(tmp_path, database_url=database_url, **(base | settings))
        site = Site(s, fake_llm, fake_search, mailbox, paddle)
        running.append(site)
        site.client.__enter__()
        return site

    yield start
    for site in running:
        site.client.__exit__(None, None, None)
