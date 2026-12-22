import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from conftest import put_check
from fastapi.testclient import TestClient

from app import main
from app.events import EventBus
from app.main import INTERRUPTED_MESSAGE, create_app
from app.pipeline.orchestrator import GENERIC_MESSAGE
from app.schemas import CheckRecord
from app.store import Store
from app.usage import Quota
from tests.test_api import GOOD_TEXT, _read_events, _record, make_settings


def make_app(tmp_path, fake_llm, fake_search, run_check=None, store=None, bus=None):
    store = store or Store(tmp_path)
    bus = bus or EventBus()

    async def noop(check_id, req, deps):
        return None

    app = create_app(
        make_settings(tmp_path),
        llm=fake_llm,
        search=fake_search,
        store=store,
        events=bus,
        run_check=run_check or noop,
    )
    return app, store, bus


def test_event_bus_keeps_bounded_history():
    bus = EventBus(max_checks=2)
    for cid in ("a", "b", "c"):
        bus.emit(cid, "ingest_done", chars=1)
    assert bus.history("a") == []
    assert [e["type"] for e in bus.history("c")] == ["ingest_done"]


def test_sse_replays_earlier_events_then_streams_live(tmp_path, fake_llm, fake_search):
    app, store, bus = make_app(tmp_path, fake_llm, fake_search)
    with TestClient(app) as client:
        client.portal.call(put_check, store, _record("running"))
        bus.emit("abc123", "ingest_done", chars=10)
        bus.emit("abc123", "model_call", step="extract_claims")
        original = bus.subscribe

        def subscribe_then_finish(check_id):
            q = original(check_id)
            asyncio.get_running_loop().call_soon(lambda: bus.emit(check_id, "done", totals={}))
            return q

        bus.subscribe = subscribe_then_finish
        events = _read_events(client, "abc123")
    store.close()
    assert [e["type"] for e in events] == ["snapshot", "ingest_done", "model_call", "done"]


def test_sse_sends_ping_events_while_idle(tmp_path, fake_llm, fake_search, monkeypatch):
    monkeypatch.setattr(main, "KEEP_ALIVE_SECONDS", 0.01)
    app, store, bus = make_app(tmp_path, fake_llm, fake_search)
    with TestClient(app) as client:
        client.portal.call(put_check, store, _record("running"))
        original = bus.subscribe

        def subscribe_then_finish_later(check_id):
            q = original(check_id)
            done = lambda: bus.emit(check_id, "done", totals={})  # noqa: E731
            asyncio.get_running_loop().call_later(0.1, done)
            return q

        bus.subscribe = subscribe_then_finish_later
        events = _read_events(client, "abc123")
    store.close()
    types = [e["type"] for e in events]
    assert types[0] == "snapshot" and types[-1] == "done"
    assert "ping" in types


def test_crashed_run_check_finishes_record_with_error(tmp_path, fake_llm, fake_search):
    async def crash(check_id, req, deps):
        raise RuntimeError("store exploded")

    app, store, bus = make_app(tmp_path, fake_llm, fake_search, run_check=crash)
    with TestClient(app) as client:
        check_id = client.post("/api/checks", json={"text": GOOD_TEXT}).json()["id"]
        client.portal.call(asyncio.sleep, 0.05)
        record = client.get(f"/api/checks/{check_id}").json()
        events = _read_events(client, check_id)
    store.close()
    assert (record["status"], record["error"]) == ("error", GENERIC_MESSAGE)
    assert bus.history(check_id)[-1] == {"type": "error", "message": GENERIC_MESSAGE}
    assert events[-1] == {"type": "error", "message": GENERIC_MESSAGE}


def test_a_crash_after_the_result_was_saved_ends_with_the_result(tmp_path, fake_llm, fake_search):
    async def crash(check_id, req, deps):
        record = await deps.store.get_check(check_id)
        record.status, record.totals = "done", {"model_calls": 4}
        await deps.store.save_check(record)
        raise ConnectionError("the answer to the save was lost")

    app, store, bus = make_app(tmp_path, fake_llm, fake_search, run_check=crash)
    with TestClient(app) as client:
        check_id = client.post("/api/checks", json={"text": GOOD_TEXT}).json()["id"]
        client.portal.call(asyncio.sleep, 0.05)
        assert client.get(f"/api/checks/{check_id}").json()["status"] == "done"
    store.close()
    assert bus.history(check_id)[-1] == {"type": "done", "totals": {"model_calls": 4}}


def test_startup_fails_checks_left_running_by_previous_process(tmp_path, fake_llm, fake_search):
    store = Store(tmp_path)
    app, _, _ = make_app(tmp_path, fake_llm, fake_search, store=store)
    asyncio.run(put_check(store, _record("running")))
    with TestClient(app) as client:
        record = client.get("/api/checks/abc123").json()
    store.close()
    assert (record["status"], record["error"]) == ("error", INTERRUPTED_MESSAGE)


def test_shutdown_cancels_running_checks_and_fails_them(tmp_path, fake_llm, fake_search):
    started = []

    async def hang(check_id, req, deps):
        started.append(check_id)
        await asyncio.sleep(3600)

    app, store, _ = make_app(tmp_path, fake_llm, fake_search, run_check=hang)
    with TestClient(app) as client:
        check_id = client.post("/api/checks", json={"text": GOOD_TEXT}).json()["id"]
        client.portal.call(asyncio.sleep, 0.01)
        assert started == [check_id]
    record = asyncio.run(store.get_check(check_id))
    store.close()
    assert record.status == "error" and record.error == INTERRUPTED_MESSAGE


async def test_checks_of_a_dead_server_are_failed_and_those_running_here_are_not(any_store):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    any_store.now = lambda: now
    for id_ in ("dead", "here"):
        record = CheckRecord(id=id_, created_at=now.isoformat(), status="queued",
                             input_type="text", input_preview="x")  # fmt: skip
        await any_store.admit(record, Quota("key:a", (), ()), 3)
    state = SimpleNamespace(store=any_store, events=EventBus(), active_ids={"here"},
                            checks_open=True)  # fmt: skip
    await main.tend_checks(state)
    assert await any_store.has_unfinished() and state.checks_open

    now += timedelta(seconds=310)
    await main.tend_checks(state)
    assert (await any_store.get_check("dead")).error == INTERRUPTED_MESSAGE
    assert state.events.history("dead") == [{"type": "error", "message": INTERRUPTED_MESSAGE}]
    assert (await any_store.get_check("here")).status == "queued" and state.checks_open
    # Its server is still reporting, so another one leaves it alone too.
    assert await any_store.fail_unfinished(300) == []

    await any_store.fail_checks(["here"])
    state.active_ids = set()
    await main.tend_checks(state)
    assert state.checks_open is False  # nothing left to ask the database about


async def test_looking_after_checks_survives_a_database_that_is_away(monkeypatch):
    calls = []

    async def tend(state):
        calls.append(state)
        raise ConnectionError("away")

    monkeypatch.setattr(main, "tend_checks", tend)
    monkeypatch.setattr(main, "ALIVE_EVERY_S", 0.001)
    state = SimpleNamespace(checks_open=True, active_ids=set())
    task = asyncio.create_task(main._tend_checks_forever(state))
    await asyncio.sleep(0.05)
    assert len(calls) > 1 and not task.done()
    state.checks_open = False
    await asyncio.sleep(0.01)
    seen = len(calls)
    await asyncio.sleep(0.02)
    assert len(calls) == seen  # an idle site leaves the database alone
    task.cancel()


def test_events_of_a_check_that_another_server_runs(tmp_path, fake_llm, fake_search, monkeypatch):
    """Its events never arrive here, so what it has saved is shown, and the stream ends."""
    monkeypatch.setattr(main, "KEEP_ALIVE_SECONDS", 0.05)
    app, store, _ = make_app(tmp_path, fake_llm, fake_search)
    with TestClient(app) as client:
        client.portal.call(put_check, store, _record("running"))
        real, looks = store.get_check, []

        async def get_check(check_id):
            looks.append(check_id)
            if len(looks) == 4:
                await store.save_check(_record("running", language="en"))
            if len(looks) == 6:
                await store.save_check(_record("done", language="en", totals={"model_calls": 4}))
            return await real(check_id)

        monkeypatch.setattr(store, "get_check", get_check)
        events = _read_events(client, "abc123")
        assert app.state.checks_open  # it is looked after, in case that server is gone
    store.close()
    types = [e["type"] for e in events]
    assert types == ["snapshot", "ping", "record", "ping", "record", "done"]
    assert events[2]["record"]["language"] == "en" and events[2]["record"]["status"] == "running"
    assert events[4]["record"]["status"] == "done" and events[5]["totals"] == {"model_calls": 4}
