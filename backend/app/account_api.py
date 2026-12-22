"""HTTP routes for accounts and billing, used by the website only. docs/ACCOUNTS.md describes them.

The session cookie is only accepted for requests that change something when they also carry the
X-Requested-With header. A page on another site cannot add it, so it cannot act for a visitor.
"""

import asyncio
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .accounts import AccountError, Accounts, User
from .billing import CANCELED, WEBHOOK_MAX_BYTES, Billing
from .plans import Plan, load_plans
from .ratelimit import rate_limit_ip
from .store import FINISHED
from .usage import (
    checks_scope,
    claims_scope,
    day_of,
    month_of,
    next_month,
    user_owner,
)

COOKIE = "verity_session"
CSRF_HEADER, CSRF_VALUE = "x-requested-with", "verity"
HISTORY_LIMIT = 50

Text = Annotated[str, Field(min_length=1, max_length=1000)]


class Credentials(BaseModel):
    email: Text
    password: Text


class SignupBody(BaseModel):
    email: Text
    password: Text | None = None  # only while email is off; else it is chosen from the link


class EmailBody(BaseModel):
    email: Text


class ResetBody(BaseModel):
    token: Text
    password: Text


class NewPasswordBody(BaseModel):
    current_password: Text
    new_password: Text


class PasswordBody(BaseModel):
    password: Text


class KeyBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class PlanBody(BaseModel):
    plan: str = Field(min_length=1, max_length=40)


def is_https(request: Request) -> bool:
    """As the browser sees it: a proxy in front of the app reports it in X-Forwarded-Proto."""
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return (forwarded or request.url.scheme) == "https"


async def member_of(request: Request) -> User | None:
    """The signed-in visitor, for a request that changes something: without the CSRF header the
    cookie is ignored."""
    state = request.app.state
    if not state.settings.accounts_on or request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        return None
    return await state.accounts.user_for(request.cookies.get(COOKIE))


def plan_json(plan: Plan) -> dict:
    return plan.model_dump()


def create_account_router(get_state: Callable[[], Any]) -> APIRouter:
    def accounts() -> Accounts:
        state = get_state()
        if not state.settings.accounts_on:
            raise HTTPException(404, "Accounts are not available on this site.")
        return state.accounts

    def from_our_pages(request: Request) -> None:
        if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            raise HTTPException(403, "This request must come from the Verity website.")

    async def signed_in(request: Request, acc: Annotated[Accounts, Depends(accounts)]) -> User:
        user = await acc.user_for(request.cookies.get(COOKIE))
        if user is None:
            raise HTTPException(401, "Please sign in.")
        return user

    async def no_store(response: Response) -> None:
        response.headers["Cache-Control"] = "no-store"

    Acc = Annotated[Accounts, Depends(accounts)]
    Me = Annotated[User, Depends(signed_in)]
    changes = [Depends(from_our_pages)]
    router = APIRouter(prefix="/api", include_in_schema=False, dependencies=[Depends(no_store)])

    def client(request: Request) -> str:
        return rate_limit_ip(request, get_state().settings.trusted_proxy_hops)

    def set_session(request: Request, response: Response, token: str) -> None:
        response.set_cookie(
            COOKIE, token, max_age=get_state().settings.session_days * 86400, path="/",
            httponly=True, samesite="lax", secure=is_https(request),
        )  # fmt: skip

    def drop_session(request: Request, response: Response) -> None:
        response.delete_cookie(
            COOKIE, path="/", httponly=True, samesite="lax", secure=is_https(request)
        )

    # ---- signing in ----
    @router.post("/auth/signup", dependencies=changes)
    async def signup(body: SignupBody, request: Request, response: Response, acc: Acc):
        token = await acc.signup(body.email, body.password, client(request))
        if token is None:
            return {"status": "check_email"}
        set_session(request, response, token)
        return {"status": "signed_in"}

    @router.post("/auth/login", dependencies=changes)
    async def login(body: Credentials, request: Request, response: Response, acc: Acc):
        token = await acc.login(body.email, body.password, client(request))
        await acc.logout(request.cookies.get(COOKIE))  # the session it replaces
        set_session(request, response, token)
        return {"status": "signed_in"}

    @router.post("/auth/logout", dependencies=changes)
    async def logout(request: Request, response: Response, acc: Acc):
        await acc.logout(request.cookies.get(COOKIE))
        drop_session(request, response)
        return {"status": "signed_out"}

    @router.post("/auth/forgot", dependencies=changes)
    async def forgot(body: EmailBody, request: Request, acc: Acc):
        await acc.forgot(body.email, client(request))
        return {"status": "check_email"}

    @router.post("/auth/reset", dependencies=changes)
    async def reset(body: ResetBody, request: Request, response: Response, acc: Acc):
        keys = await acc.reset(body.token, body.password)
        drop_session(request, response)
        return {"status": "reset", "active_keys": keys}

    # ---- the account ----
    @router.get("/me")
    async def me(request: Request):
        state = get_state()
        if not state.settings.accounts_on:
            return {"user": None}
        user = await state.accounts.user_for(request.cookies.get(COOKIE))
        if user is None:
            return {"user": None}
        store, now, owner = state.store, state.store.now(), user_owner(user.id)
        (plan, sub), claims, held, checks = await asyncio.gather(
            state.billing.current(user.id),
            store.usage(claims_scope(owner), month_of(now)),
            store.claims_held(owner, month_of(now)),
            store.usage(checks_scope(owner), day_of(now)),
        )
        return {
            "user": {"email": user.email, "created_at": user.created_at},
            "plan": plan_json(plan),
            "largest_plan": plan.id == list(load_plans())[-1],
            "usage": {
                "month": month_of(now),
                "claims_used": claims,
                "claims_held": held,  # part of claims_used that running checks may give back
                "claims_remaining": max(0, plan.monthly_claims - claims),
                "claims_reset_at": next_month(now).isoformat(timespec="minutes"),
                "checks_today": checks,
                "checks_remaining_today": max(0, plan.daily_checks - checks),
            },
            "subscription": sub
            and {
                "status": CANCELED if sub.over(now) else sub.status,
                "plan_id": sub.plan_id,
                "period_end": sub.period_end,
                "ends_at": sub.ends_at,
            },
        }

    @router.post("/account/password", dependencies=changes)
    async def change_password(body: NewPasswordBody, request: Request, acc: Acc, user: Me):
        session = request.cookies.get(COOKIE) or ""
        keys = await acc.change_password(
            user, body.current_password, body.new_password, keep=session
        )
        return {"status": "changed", "active_keys": keys}

    @router.delete("/account", dependencies=changes)
    async def delete_account(
        body: PasswordBody, request: Request, response: Response, acc: Acc, user: Me
    ):
        await acc.confirm_password(user, body.password)
        if any(s.will_charge for s in await get_state().billing.subscriptions(user.id)):
            raise AccountError(
                409,
                "Cancel your plan first, under Manage billing. Otherwise you would keep being "
                "charged for it.",
            )
        await acc.delete(user)
        drop_session(request, response)
        return {"status": "deleted"}

    @router.get("/account/checks")
    async def history(user: Me):
        state = get_state()
        records = await state.store.list_checks(user_owner(user.id), HISTORY_LIMIT)
        if any(r.status not in FINISHED for r in records):
            state.checks_open = True  # as for the page of a check
        return [
            {
                "id": r.id,
                "created_at": r.created_at,
                "status": r.status,
                "input_type": r.input_type,
                "input_preview": r.input_preview,
                "labels": [c.result.final.label for c in r.claims if not c.failed],
            }
            for r in records
        ]

    @router.get("/account/keys")
    async def list_keys(user: Me):
        keys = await get_state().store.list_api_keys(user.id)
        shown = {"id", "name", "prefix", "created_at"}
        return [k.model_dump(include=shown) for k in keys if k.revoked_at is None]

    @router.post("/account/keys", status_code=201, dependencies=changes)
    async def create_key(body: KeyBody, acc: Acc, user: Me):
        name = " ".join(body.name.split())
        if not name:
            raise AccountError(400, "Give the key a name.")
        key, plaintext = await acc.create_key(user, name, await get_state().billing.plan(user.id))
        shown = {"id", "name", "prefix", "created_at"}
        return {**key.model_dump(include=shown), "key": plaintext}

    @router.delete("/account/keys/{key_id}", dependencies=changes)
    async def revoke_key(key_id: str, user: Me):
        if not await get_state().store.revoke_api_key(key_id, user_id=user.id):
            raise HTTPException(404, "No active key with that id.")
        return {"status": "revoked"}

    # ---- plans and billing ----
    def billing() -> Billing:
        state = get_state()
        if not state.settings.billing_on:
            raise HTTPException(404, "Billing is not available on this site.")
        return state.billing

    Bill = Annotated[Billing, Depends(billing)]

    @router.get("/plans")
    async def plans():
        """Every plan, also while none can be bought: `billing` says whether they can."""
        s = get_state().settings
        paddle = {"environment": s.paddle_environment, "client_token": s.paddle_client_token}
        return {
            "billing": s.billing_on,
            "plans": [plan_json(p) for p in load_plans().values()],
            "paddle": paddle if s.billing_on else None,
        }

    @router.post("/billing/checkout", dependencies=changes)
    async def checkout(body: PlanBody, bill: Bill, user: Me):
        return {"url": await bill.checkout(user.id, body.plan)}

    @router.post("/billing/upgrade/preview", dependencies=changes)
    async def preview_upgrade(body: PlanBody, bill: Bill, user: Me):
        return await bill.preview_upgrade(user.id, body.plan)

    @router.post("/billing/upgrade", dependencies=changes)
    async def upgrade(body: PlanBody, bill: Bill, user: Me):
        await bill.upgrade(user.id, body.plan)
        return {"status": "upgraded"}

    @router.post("/billing/portal", dependencies=changes)
    async def portal(bill: Bill, user: Me):
        return {"url": await bill.portal(user.id)}

    @router.post("/billing/webhook")
    async def webhook(request: Request, bill: Bill):
        """Called by Paddle: authenticated by its signature, not by a session."""
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > WEBHOOK_MAX_BYTES:
                raise HTTPException(413, "Too large.")
        await bill.receive(request.headers.get("paddle-signature"), bytes(body))
        return {"status": "ok"}

    return router
