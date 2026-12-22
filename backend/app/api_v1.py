"""The public Verity API (mounted at /v1) and the admin endpoints that manage its keys.

Both are built by factories that get the main app's state through `get_state()`, because a
mounted sub-app does not share app.state with the app it is mounted in.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .apikeys import LISTED_PREFIX_CHARS, ApiKey, hash_key, is_admin, new_key
from .pipeline.evidence import usable
from .plans import Plan
from .ratelimit import rate_limit_ip
from .schemas import (
    CheckRecord,
    CheckRequest,
    Label,
    Reliability,
    SearchMode,
    SearchRoute,
    Stance,
    validate_check_request,
)
from .store import FINISHED, new_id, utc_now
from .usage import (
    Quota,
    Refused,
    checks_scope,
    claims_scope,
    day_of,
    key_quota,
    month_of,
)

WAIT_POLL_SECONDS = 0.5
MONTH = r"^\d{4}-(0[1-9]|1[0-2])$"
ADMIN_FAILURES = 10  # wrong admin secrets per IP per window
ADMIN_WINDOW_SECONDS = 600
OVER_LIMIT = "Checkable, but over the number of claims this check could use. Send it on its own."
INVALID_KEY_MESSAGE = "Missing or invalid API key. Send it as 'Authorization: Bearer vrt_...'."
DESCRIPTION = """
Check claims, headlines and articles against the web and the news.

Send `Authorization: Bearer <your API key>` with every request.

**Serverless hosts:** use `?wait=true` there. Without it the check runs in the background after
the response, which a serverless host may pause.
"""


# ---- response shapes (the stable public contract; the internal record can change freely) ----
class V1Source(BaseModel):
    id: int
    url: str
    title: str
    domain: str
    published_date: str | None = None
    reliability: Reliability = "unknown"
    stance: Stance
    quote: str = Field(description="Sentence copied word for word from the source (verified)")
    context: str = Field(
        default="",
        description="A second verified sentence from the same source that may show what the claim "
        "leaves out. Only for MISLEADING, else empty",
    )
    cited: bool = Field(description="The verdict relied on this source")


class V1Claim(BaseModel):
    id: int
    text: str
    verdict: Label
    confidence: int = Field(ge=0, le=100, description="0-100")
    explanation: str
    models_agreed: bool = Field(description="Both independent models reached the same verdict")
    search: SearchRoute = Field(description="Where the sources came from: web, news or mixed")
    failed: bool = Field(
        description="This claim could not be checked (for example, the search was down). It has "
        "no real verdict and is not counted. The other claims of the check are fine"
    )
    checked_at: str = Field(
        description="When this claim was checked. Earlier than the check itself when a recent "
        "result for the same claim was reused. Search results can be a few hours older still. "
        "Send fresh=true to search again"
    )
    sources: list[V1Source]


class V1SkippedClaim(BaseModel):
    text: str
    reason: str


class V1Check(BaseModel):
    id: str
    status: str = Field(description="queued, running, done or error")
    created_at: str
    language: str | None = None
    error: str | None = None
    duration_s: float | None = None
    claims_counted: int | None = Field(
        default=None, description="Claims this check used from your monthly allowance"
    )
    claims: list[V1Claim] = []
    skipped_claims: list[V1SkippedClaim] = []


class V1CheckRequest(BaseModel):
    text: str | None = Field(
        default=None, description="A claim, headline or article text. Send text or url, not both."
    )
    url: str | None = Field(default=None, description="Link to an article to check")
    mode: SearchMode = Field(
        default="auto",
        description="auto: news search for recent events, web for settled facts; "
        "news: news first; web: web search only",
    )
    fresh: bool = Field(
        default=False,
        description="true: search again even if the same claim was checked recently",
    )


class V1Usage(BaseModel):
    key_id: str
    name: str
    rate_per_minute: int
    daily_quota: int = Field(description="Checks per UTC day")
    used_today: int
    remaining_today: int
    month: str = Field(description="The current calendar month in UTC, YYYY-MM")
    monthly_claims: int | None = Field(description="Claims per month; null means no limit")
    claims_used: int = Field(
        description="Claims used this month. A running check counts what it has reserved"
    )
    claims_remaining: int | None


def to_v1(record: CheckRecord) -> V1Check:
    claims = []
    for c in sorted(record.claims, key=lambda c: c.id):
        final = c.result.final
        cited = set(final.cited_source_ids)
        claims.append(
            V1Claim(
                id=c.id,
                text=c.text,
                verdict=final.label,
                confidence=final.confidence,
                explanation=final.explanation,
                models_agreed=c.result.agreed,
                search=c.search,
                failed=c.failed,
                checked_at=c.cached_at or record.created_at,
                sources=[
                    V1Source(
                        id=e.source.id,
                        url=e.source.url,
                        title=e.source.title,
                        domain=e.source.domain,
                        published_date=e.source.published_date,
                        reliability=e.source.reliability,
                        stance=e.stance,
                        quote=e.quote,
                        context=e.context if final.label == "MISLEADING" else "",
                        cited=e.source.id in cited,
                    )
                    for e in usable(c.evidence)
                ],
            )
        )
    duration = record.totals.get("duration_s")
    return V1Check(
        id=record.id,
        status=record.status,
        created_at=record.created_at,
        language=record.language,
        error=record.error,
        duration_s=duration if isinstance(duration, int | float) else None,
        claims_counted=record.claims_counted,
        claims=claims,
        skipped_claims=[
            # A checkable claim is skipped only for lack of room; the model's reason would not say.
            V1SkippedClaim(text=s.text, reason=OVER_LIMIT if s.checkworthy else s.reason)
            for s in record.skipped_claims
        ],
    )


async def _wait_until_finished(store: Any, check_id: str, seconds: float) -> None:
    """Poll the store (not the in-process event bus), so it works whichever instance runs it."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        record = await store.get_check(check_id)
        if record is None or record.status in ("done", "error"):
            return
        await asyncio.sleep(WAIT_POLL_SECONDS)


PlanOf = Callable[[Any, str], Awaitable[Plan]]


async def quota_of_key(state: Any, key: ApiKey, plan_of: PlanOf) -> Quota:
    """An account's key gets that account's plan; other keys have limits of their own."""
    plan = await plan_of(state, key.user_id) if key.user_id else None
    return key_quota(state.settings, key, plan)


# ---- the public API ----
def create_v1_app(
    get_state: Callable[[], Any],
    start: Callable[[Any, CheckRecord, CheckRequest], None],
    plan_of: PlanOf,
) -> FastAPI:
    api = FastAPI(title="Verity API", version="1.0", description=DESCRIPTION)
    bearer = HTTPBearer(auto_error=False, description="Your Verity API key (vrt_...)")

    @api.exception_handler(RequestValidationError)
    async def bad_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "Invalid request body."}, status_code=400)

    async def current_key(
        creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> ApiKey:
        if creds is None or not creds.credentials:
            raise HTTPException(401, INVALID_KEY_MESSAGE, headers={"WWW-Authenticate": "Bearer"})
        key = await get_state().store.get_api_key_by_hash(hash_key(creds.credentials))
        if key is None or key.revoked_at is not None:
            raise HTTPException(401, INVALID_KEY_MESSAGE, headers={"WWW-Authenticate": "Bearer"})
        return key

    async def quota_for(key: ApiKey) -> Quota:
        return await quota_of_key(get_state(), key, plan_of)

    @api.post(
        "/checks",
        status_code=202,
        response_model=V1Check,
        summary="Check a claim, headline or article",
        responses={200: {"description": "Finished (when wait=true and the check completed)"}},
    )
    async def create_check(
        body: V1CheckRequest,
        response: Response,
        key: Annotated[ApiKey, Depends(current_key)],
        wait: bool = False,
    ):
        """Starts a check. Returns 202 with the check `id` to poll at `GET /v1/checks/{id}`.
        With `wait=true` the request holds until the verdict is ready (up to about two
        minutes) and returns 200 with the full result; if it takes longer you get 202 and
        poll as usual."""
        state = get_state()
        try:
            req = validate_check_request(
                CheckRequest(text=body.text, url=body.url, mode=body.mode, fresh=body.fresh),
                state.settings.max_input_chars,
            )
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

        submitted = req.text or req.url or ""
        record = CheckRecord(
            id=new_id(),
            created_at=utc_now().isoformat(),
            status="queued",
            input_type="text" if req.text else "url",
            input_preview=submitted[:300],
            input=submitted,
            api_key_id=key.id,
        )
        try:
            await state.store.admit(record, await quota_for(key), state.settings.max_claims)
        except Refused as e:
            raise HTTPException(e.status, e.message, headers=e.headers) from e
        start(state, record, req)
        if wait:
            await _wait_until_finished(state.store, record.id, state.settings.api_wait_seconds)
        fresh = await state.store.get_check(record.id) or record
        response.status_code = 200 if fresh.status in ("done", "error") else 202
        return to_v1(fresh)

    @api.get("/checks/{check_id}", response_model=V1Check, summary="Get a check")
    async def get_check(check_id: str, key: Annotated[ApiKey, Depends(current_key)]):
        """Status and, once `status` is `done`, the verdict for each claim. Only the key that
        started a check can read it."""
        state = get_state()
        record = await state.store.get_check(check_id)
        if record is None or record.api_key_id != key.id:
            raise HTTPException(404, "Check not found.")
        if record.status not in FINISHED:
            state.checks_open = True  # as for the page of a check
        return to_v1(record)

    @api.get("/usage", response_model=V1Usage, summary="Your key's limits and usage")
    async def usage(key: Annotated[ApiKey, Depends(current_key)]):
        store = get_state().store
        quota = await quota_for(key)
        now, daily = store.now(), quota.caps[0].cap
        used = await store.usage(checks_scope(quota.owner), day_of(now))
        claims = await store.usage(claims_scope(quota.owner), month_of(now))
        cap = quota.monthly_claims
        return V1Usage(
            key_id=key.id,
            name=key.name,
            rate_per_minute=quota.rates[0].limit,
            daily_quota=daily,
            used_today=used,
            remaining_today=max(0, daily - used),
            month=month_of(now),
            monthly_claims=cap,
            claims_used=claims,
            claims_remaining=None if cap is None else max(0, cap - claims),
        )

    return api


# ---- admin: manage keys (protected by ADMIN_SECRET) ----
class NewKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    rate_per_minute: int | None = Field(default=None, ge=1, le=600)
    daily_quota: int | None = Field(default=None, ge=1, le=100_000)
    monthly_claims: int | None = Field(default=None, ge=1, le=10_000_000)


def create_admin_router(get_state: Callable[[], Any], plan_of: PlanOf) -> APIRouter:
    router = APIRouter(prefix="/api/admin", include_in_schema=False)

    async def require_admin(request: Request) -> None:
        state = get_state()
        secret = state.settings.admin_secret
        if not secret:
            raise HTTPException(404, "Not found.")  # key management is switched off
        bucket = f"admin:{rate_limit_ip(request, state.settings.trusted_proxy_hops)}"
        # Counted before the secret is compared, so parallel guesses cannot slip past the limit.
        wait = await state.store.hit(bucket, ADMIN_FAILURES, ADMIN_WINDOW_SECONDS)
        if wait is not None:
            raise HTTPException(429, "Too many attempts.", headers={"Retry-After": str(wait)})
        if not is_admin(request.headers.get("authorization"), secret):
            raise HTTPException(401, "Invalid admin secret.")
        await state.store.clear_hits(bucket)

    @router.post("/keys", status_code=201, dependencies=[Depends(require_admin)])
    async def create_key(body: NewKeyRequest):
        """Creates a key. The plaintext `key` is returned only here; store it now."""
        state = get_state()
        plaintext, key_hash = new_key()
        key = ApiKey(
            id=new_id(),
            name=body.name.strip(),
            prefix=plaintext[:LISTED_PREFIX_CHARS],
            created_at=utc_now().isoformat(),
            rate_per_minute=body.rate_per_minute or state.settings.api_default_rate_per_minute,
            daily_quota=body.daily_quota or state.settings.api_default_daily_quota,
            monthly_claims=body.monthly_claims or state.settings.api_default_monthly_claims,
        )
        await state.store.create_api_key(key, key_hash)
        return {**key.model_dump(), "key": plaintext}

    @router.get("/keys", dependencies=[Depends(require_admin)])
    async def list_keys():
        """Every key with the limits in force now: for an account's key, those of its plan."""
        state = get_state()
        store, now = state.store, state.store.now()
        keys = await store.list_api_keys()
        quotas = [await quota_of_key(state, k, plan_of) for k in keys]
        today, month = await asyncio.gather(
            store.usage_by_scope(day_of(now)), store.usage_by_scope(month_of(now))
        )
        return [
            {
                **k.model_dump(),
                "rate_per_minute": q.rates[0].limit,
                "daily_quota": q.caps[0].cap,
                "monthly_claims": q.monthly_claims,
                "used_today": today.get(checks_scope(q.owner), 0),
                "claims_this_month": month.get(claims_scope(q.owner), 0),
            }
            for k, q in zip(keys, quotas, strict=True)
        ]

    @router.get("/usage", dependencies=[Depends(require_admin)])
    async def usage_report(month: Annotated[str | None, Query(pattern=MONTH)] = None):
        """Claims, claims answered from the cache, and what they cost, per owner for one
        calendar month (default: this one). Owners: `site` (visitors who are not signed in),
        `user:<id>` (accounts) and `key:<id>` (API keys without an account)."""
        store = get_state().store
        month = month or month_of(store.now())
        rows: dict[str, dict] = {}
        for scope, amount in (await store.usage_by_scope(month)).items():
            kind, _, owner = scope.partition(":")
            row = rows.setdefault(owner, {"owner": owner, "claims": 0, "cached": 0, "cost_usd": 0})
            if kind in ("claims", "cached"):
                row[kind] = amount
            elif kind == "cost":
                row["cost_usd"] = round(amount / 1_000_000, 6)
        owners = sorted(rows.values(), key=lambda r: (-r["claims"], r["owner"]))
        return {
            "month": month,
            "claims": sum(r["claims"] for r in owners),
            "cached": sum(r["cached"] for r in owners),
            "cost_usd": round(sum(r["cost_usd"] for r in owners), 6),
            "owners": owners,
        }

    @router.delete("/keys/{key_id}", dependencies=[Depends(require_admin)])
    async def revoke_key(key_id: str):
        if not await get_state().store.revoke_api_key(key_id):
            raise HTTPException(404, "No active key with that id.")
        return {"revoked": True, "id": key_id}

    return router
