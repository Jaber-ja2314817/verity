import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse

from .account_api import COOKIE, create_account_router, member_of
from .accounts import AccountError, Accounts
from .api_v1 import create_admin_router, create_v1_app
from .billing import Billing, Paddle
from .config import Settings, get_settings, startup_problems
from .events import TERMINAL, EventBus
from .llm import LLM
from .mailer import Mailer, SmtpMailer
from .news import news_from_settings
from .pipeline import orchestrator
from .pipeline.orchestrator import Deps
from .plans import Plan
from .ratelimit import rate_limit_ip
from .schemas import CheckRecord, CheckRequest, validate_check_request
from .search import Search
from .store import (
    ALIVE_EVERY_S,
    INTERRUPTED_MESSAGE,
    STALE_AFTER_S,
    Store,
    make_store,
    new_id,
    utc_now,
)
from .usage import Refused, member_quota, site_quota, user_owner

log = logging.getLogger("verity")

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
EXAMPLES_PATH = BACKEND_DIR / "seed" / "examples.json"
# The frontend falls back to polling when the stream sends no message for 10 s, and SSE
# comment lines do not count as messages, so the keep-alive is a real (ignored) event.
KEEP_ALIVE_SECONDS = 5.0
PING = {"type": "ping"}
SHUTDOWN_GRACE_SECONDS = 5.0

PLACEHOLDER_HTML = (
    "<!doctype html><html><head><meta charset='utf-8'><title>Verity</title></head>"
    "<body><h1>Verity</h1><p>The frontend has not been built yet. "
    "The API is available under /api.</p></body></html>"
)

RunCheck = Callable[[str, CheckRequest, Deps], Awaitable[None]]


APP_DIR = Path(__file__).resolve().parent


def _first_existing(*candidates: Path) -> Path:
    return next((c for c in candidates if c.exists()), candidates[-1])


def _static_dir() -> Path:
    """STATIC_DIR env, else app/static (Docker image), else frontend/dist (local dev)."""
    if env := os.environ.get("STATIC_DIR"):
        return Path(env)
    return _first_existing(APP_DIR / "static", REPO_DIR / "frontend" / "dist")


def _benchmark_path() -> Path:
    """BENCHMARK_PATH env, else /app/eval/... (Docker image), else repo eval/... (local dev)."""
    if env := os.environ.get("BENCHMARK_PATH"):
        return Path(env)
    rel = Path("eval") / "results" / "latest.json"
    return _first_existing(BACKEND_DIR / rel, REPO_DIR / rel)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


def _final_event(record: CheckRecord) -> dict:
    if record.status == "error":
        return {"type": "error", "message": record.error or "The check failed."}
    return {"type": "done", "totals": record.totals}


async def _guarded(coro: Awaitable[None], state: Any, check_id: str) -> None:
    """Run a check; if it crashes outside its own error handling, still finish the record so
    clients waiting on the event stream get an error instead of keep-alives forever."""
    try:
        await coro
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("check_id=%s crashed", check_id)
        final = {"type": "error", "message": orchestrator.GENERIC_MESSAGE}
        try:
            record = await state.store.get_check(check_id)
            if record is not None and record.status in TERMINAL:
                final = _final_event(record)  # its result was saved after all
            elif record is not None:
                record.status = "error"
                record.error = orchestrator.GENERIC_MESSAGE
                await state.store.save_check(record)
        finally:
            state.events.emit(check_id, final.pop("type"), **final)


async def tend_checks(state: Any) -> None:
    """Report the checks running here as alive, and fail those whose server is gone."""
    mine = frozenset(state.active_ids)
    await state.store.keep_alive(mine)
    for check_id in await state.store.fail_unfinished(STALE_AFTER_S, running_here=mine):
        log.warning("check_id=%s was abandoned by its server", check_id)
        state.events.emit(check_id, "error", message=INTERRUPTED_MESSAGE)
    state.checks_open = await state.store.has_unfinished()


async def _tend_checks_forever(state: Any) -> None:
    while True:
        await asyncio.sleep(ALIVE_EVERY_S)
        # On an idle site nothing is asked, so a serverless database can go to sleep.
        if state.checks_open or state.active_ids:
            try:
                await tend_checks(state)
            except Exception:  # noqa: BLE001 - e.g. the database is away; try again next time
                log.warning("could not look after running checks", exc_info=True)


def create_app(
    settings: Settings | None = None,
    *,
    llm: Any = None,
    search: Any = None,
    store: Store | None = None,
    events: EventBus | None = None,
    run_check: RunCheck | None = None,
    news: Any = None,
    mailer: Mailer | None = None,
    paddle: Paddle | None = None,
) -> FastAPI:
    """Build the app. Tests inject fakes; production builds real clients in the lifespan."""
    fakes = (llm, search, store, events, run_check, news, mailer, paddle)
    injected = any(x is not None for x in fakes)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        s = settings or get_settings()
        logging.basicConfig(
            level=s.log_level.upper(),
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )
        if not injected:
            problems = startup_problems(s)
            if problems:
                raise RuntimeError("Verity cannot start: " + "; ".join(problems))
        st = store or make_store(s.data_dir, s.database_url)
        await st.init()
        app.state.settings = s
        app.state.store = st
        app.state.events = events or EventBus()
        app.state.deps = Deps(
            settings=s,
            llm=llm
            or LLM(
                s.nebius_base_url,
                s.nebius_api_key,
                modes=s.structured_modes,
                thinking=s.thinking,
            ),
            search=search
            or Search(
                s.tavily_api_key,
                st,
                depth=s.tavily_search_depth,
                max_results=s.tavily_max_results,
                raw_content=s.tavily_raw_content,
                chunks_per_source=s.tavily_chunks_per_source,
                cache_hours=s.evidence_cache_hours,
                max_input_chars=s.max_input_chars,
            ),
            store=st,
            events=app.state.events,
            semaphore=asyncio.Semaphore(s.max_concurrent_checks),
            news=news if news is not None else news_from_settings(s, st),
        )
        app.state.accounts = Accounts(st, s, mailer or (SmtpMailer(s) if s.email_on else None))
        app.state.billing = Billing(st, s, paddle or (Paddle(s) if s.billing_on else None))
        app.state.run_check = run_check or orchestrator.run_check
        app.state.tasks = set()  # strong references, so running checks are not GC'd
        app.state.active_ids = set()  # ids of the checks running in this process
        # With a shared database, another instance may be running a check right now.
        stale = await st.fail_unfinished(STALE_AFTER_S if s.database_url else 0)
        await st.sweep()
        if stale:
            log.warning("marked %d unfinished checks from a previous run as failed", len(stale))
        app.state.checks_open = True  # look once more: one may have died just before this start
        tending = asyncio.create_task(_tend_checks_forever(app.state))
        log.info("Verity started (fast=%s, judge=%s)", s.model_fast, s.model_judge)
        yield
        tending.cancel()
        tasks = list(app.state.tasks)
        mine = list(app.state.active_ids)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=SHUTDOWN_GRACE_SECONDS)
            if s.database_url:  # shared database: only fail this process's own checks
                await st.fail_checks(mine)
            else:
                await st.fail_unfinished()
        if store is None:
            await st.aclose()

    app = FastAPI(title="Verity", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def bad_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "Invalid request body."}, status_code=400)

    @app.exception_handler(AccountError)
    async def account_error(_: Request, exc: AccountError) -> JSONResponse:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        return JSONResponse({"detail": exc.message}, status_code=exc.status, headers=headers)

    @app.get("/api/health")
    async def health(request: Request) -> dict:
        s: Settings = request.app.state.settings
        return {
            "ok": True,
            "models": {"fast": s.model_fast, "judge": s.model_judge},
            "version": os.environ.get("GIT_SHA", "dev"),
            "news_search": request.app.state.deps.news is not None,
            "news_provider": s.news_provider,  # the page credits GDELT, as its terms ask
            "accounts": s.accounts_on,
            "billing": s.billing_on,
            "email": s.email_on,
        }

    async def admit(
        body: CheckRequest, request: Request
    ) -> tuple[CheckRecord, CheckRequest] | JSONResponse:
        """Validate a new check, count it against the limits and save it. A JSONResponse means
        it was refused."""
        state = request.app.state
        try:
            req = validate_check_request(body, state.settings.max_input_chars)
        except ValueError as e:
            return JSONResponse({"detail": str(e)}, status_code=400)

        submitted = req.text or req.url or ""
        record = CheckRecord(
            id=new_id(),
            created_at=utc_now().isoformat(),
            status="queued",
            input_type="text" if req.text else "url",
            input_preview=submitted[:300],
            input=submitted,
        )
        if user := await member_of(request):
            plan = await state.billing.plan(user.id)
            quota = member_quota(state.settings, user.id, plan)
        else:
            ip = rate_limit_ip(request, state.settings.trusted_proxy_hops)
            quota = site_quota(state.settings, ip)
        try:
            await state.store.admit(record, quota, state.settings.max_claims)
        except Refused as e:
            return JSONResponse(
                {"detail": e.message},
                status_code=e.status,
                headers=e.headers,
            )
        return record, req

    def start(state: Any, record: CheckRecord, req: CheckRequest) -> None:
        coro = state.run_check(record.id, req, state.deps)
        task = asyncio.create_task(_guarded(coro, state, record.id))
        state.tasks.add(task)
        task.add_done_callback(state.tasks.discard)
        state.active_ids.add(record.id)
        state.checks_open = True
        task.add_done_callback(lambda _: state.active_ids.discard(record.id))
        log.info("check %s queued (%s)", record.id, record.input_type)

    async def plan_of(state: Any, user_id: str) -> Plan:
        return await state.billing.plan(user_id)

    app.mount("/v1", create_v1_app(lambda: app.state, start, plan_of))
    app.include_router(create_admin_router(lambda: app.state, plan_of))
    app.include_router(create_account_router(lambda: app.state))

    async def readable(check_id: str, request: Request) -> CheckRecord | None:
        """A website check can be read by anyone with its link, so it can be shared. An API check
        is private to its key, and to the account that owns the key."""
        state = request.app.state
        record = await state.store.get_check(check_id)
        if record is not None and record.status not in TERMINAL:
            state.checks_open = True  # another server runs it, or died with it: look after it
        if record is None or not record.api_key_id:
            return record
        user = await state.accounts.user_for(request.cookies.get(COOKIE))
        if user and await state.store.check_owner(check_id) == user_owner(user.id):
            return record
        return None

    @app.post("/api/checks", status_code=202)
    async def create_check(body: CheckRequest, request: Request):
        admitted = await admit(body, request)
        if isinstance(admitted, JSONResponse):
            return admitted
        start(request.app.state, *admitted)
        return {"id": admitted[0].id}

    @app.post("/api/checks/stream")
    async def create_check_stream(body: CheckRequest, request: Request):
        """Like POST /api/checks, but the check runs inside this request and its events stream
        back, ending with the full record. For serverless hosts (Vercel): work left running after
        a response may be paused, and a later request may reach an instance without this check."""
        admitted = await admit(body, request)
        if isinstance(admitted, JSONResponse):
            return admitted
        record, req = admitted
        state = request.app.state

        async def stream() -> AsyncIterator[str]:
            bus: EventBus = state.events
            queue = bus.subscribe(record.id)  # before the check starts, so no event is missed
            try:
                start(state, record, req)
                yield _sse({"type": "snapshot", "record": record.model_dump()})
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), KEEP_ALIVE_SECONDS)
                    except TimeoutError:
                        yield _sse(PING)
                        continue
                    if event.get("type") in TERMINAL:
                        # The pipeline saves the record before its terminal event; send it so
                        # the client needs no follow-up request (it may reach another instance).
                        final = await state.store.get_check(record.id)
                        if final is not None:
                            yield _sse({"type": "record", "record": final.model_dump()})
                        yield _sse(event)
                        return
                    yield _sse(event)
            finally:
                bus.unsubscribe(record.id, queue)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/checks/{check_id}")
    async def get_check(check_id: str, request: Request):
        record = await readable(check_id, request)
        if record is None:
            return JSONResponse({"detail": "Check not found."}, status_code=404)
        return record

    @app.get("/api/checks/{check_id}/events")
    async def check_events(check_id: str, request: Request):
        state = request.app.state
        if await readable(check_id, request) is None:
            return JSONResponse({"detail": "Check not found."}, status_code=404)

        async def stream() -> AsyncIterator[str]:
            bus: EventBus = state.events
            # Subscribe before reading the record so no event is missed, and take the history
            # in the same step (no await in between) so none is sent twice.
            queue = bus.subscribe(check_id)
            past = bus.history(check_id)
            try:
                record = await state.store.get_check(check_id)
                if record is None:
                    return
                yield _sse({"type": "snapshot", "record": record.model_dump()})
                if record.status in TERMINAL:
                    yield _sse(_final_event(record))
                    return
                # Replay what happened before we subscribed: the record holds no live progress
                # (stages, model calls) until claims finish.
                for event in past:
                    yield _sse(event)
                    if event.get("type") in TERMINAL:
                        return
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), KEEP_ALIVE_SECONDS)
                    except TimeoutError:
                        if check_id in state.active_ids:
                            yield _sse(PING)
                            continue
                        # Another instance runs it: its events never arrive here, so look at
                        # what it has saved.
                        latest = await state.store.get_check(check_id)
                        if latest is None:
                            return
                        changed, record = latest != record, latest
                        yield _sse({"type": "record", "record": record.model_dump()}
                                   if changed else PING)  # fmt: skip
                        if record.status in TERMINAL:
                            yield _sse(_final_event(record))
                            return
                        continue
                    yield _sse(event)
                    if event.get("type") in TERMINAL:
                        return
            finally:
                bus.unsubscribe(check_id, queue)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/examples")
    async def examples():
        return json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))

    @app.get("/api/benchmark")
    async def benchmark():
        path = _benchmark_path()
        if not path.is_file():
            return JSONResponse({"detail": "No benchmark results yet."}, status_code=404)
        return json.loads(path.read_text(encoding="utf-8"))

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse({"detail": "Not found."}, status_code=404)
        dist = _static_dir().resolve()
        index = dist / "index.html"
        if not index.is_file():
            return HTMLResponse(PLACEHOLDER_HTML)
        candidate = (dist / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(dist):
            return FileResponse(candidate)
        return FileResponse(index, media_type="text/html")

    return app


app = create_app()
