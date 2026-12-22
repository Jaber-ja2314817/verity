"""Paid plans through Paddle (the merchant of record: it charges, invoices and handles tax).

Verity creates a checkout, and Paddle reports what became of it through signed webhooks. Those
webhooks are the only thing that changes a plan here: nothing the browser says is trusted. They
can arrive twice or out of order, so each subscription keeps the time of the newest event.
"""

import hashlib
import hmac
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from .accounts import AccountError
from .config import Settings
from .plans import Plan, load_plans, plan_or_free
from .store import Store

log = logging.getLogger("verity")

API_URLS = {
    "sandbox": "https://sandbox-api.paddle.com",
    "production": "https://api.paddle.com",
}
PADDLE_TIMEOUT_S = 20
# How old a webhook's signature may be. Paddle's own SDK allows 5 seconds, less than a cold start
# can take; a replayed event changes nothing here, because it is not newer than the stored one.
SIGNATURE_MAX_AGE_S = 300
WEBHOOK_MAX_BYTES = 1_000_000

# past_due: a payment failed and Paddle is still retrying it. Paddle then cancels or pauses.
ENTITLED = ("active", "trialing", "past_due")
# A cancelled plan ends at ends_at even if Paddle's last webhook never arrives. The days in between
# are for one that is only late.
ENDED_GRACE = timedelta(days=3)
# One checkout at a time per account; long enough for the calls to Paddle (up to four)
# one of them makes.
CHECKOUT_LOCK_S = 5 * PADDLE_TIMEOUT_S
# A transaction the customer has not paid yet, so it can be shown again instead of a second one.
UNPAID = ("draft", "ready")
CANCELED = "canceled"  # of a transaction or a subscription
NO_DECIMALS = ("CLP", "JPY", "KRW", "VND")

UNREACHABLE = "The payment provider could not be reached. Nothing was charged. Please try again."
UNSURE = (
    "The payment provider did not confirm the change. Reload this page in a minute to see "
    "whether it went through before you try again."
)
PAYMENT_OPEN = (
    "An earlier payment for this account is still being processed. Your plan starts as soon as it "
    "is confirmed. Reload this page in a few minutes."
)
CHECKOUT_BUSY = "A checkout is already being opened. Please wait a moment and try again."


@dataclass(frozen=True)
class Subscription:
    id: str
    customer_id: str
    plan_id: str | None
    status: str
    period_end: str | None
    ends_at: str | None  # set once it is cancelled: the plan works until then

    def over(self, now: datetime) -> bool:
        """Cancelled and past its end, also when the webhook that says so never arrived."""
        if self.status == CANCELED:
            return True
        return bool(self.ends_at) and now >= datetime.fromisoformat(self.ends_at) + ENDED_GRACE

    def entitled(self, now: datetime) -> bool:
        return self.status in ENTITLED and not self.over(now)

    @property
    def will_charge(self) -> bool:
        return self.status != CANCELED and self.ends_at is None


SUBSCRIPTION_COLUMNS = "id, customer_id, plan_id, status, period_end, ends_at"


# ---- webhooks (pure functions) ----
def signature_ok(header: str | None, body: bytes, secret: str, now: datetime) -> bool:
    """Paddle-Signature: ts=<unix time>;h1=<HMAC-SHA256 of "<ts>:<body>">. There are several h1
    while the secret is being replaced; one match is enough."""
    parts = [p.partition("=") for p in (header or "").split(";")]
    ts = next((v for k, _, v in parts if k == "ts"), "")
    if not secret or not (ts.isascii() and ts.isdigit()) or len(ts) > 12:
        return False
    if abs(now.timestamp() - int(ts)) > SIGNATURE_MAX_AGE_S:
        return False
    expected = hmac.new(secret.encode(), ts.encode() + b":" + body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected.encode(), v.encode()) for k, _, v in parts if k == "h1")


def _time(value: Any) -> str | None:
    """A Paddle timestamp in one fixed format, so stored times compare correctly as text."""
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value))
    return parsed.astimezone(UTC).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class SubscriptionEvent:
    id: str
    customer_id: str
    user_id: str | None
    price_ids: tuple[str, ...]
    status: str
    period_end: str | None
    ends_at: str | None
    occurred_at: str


def parse_event(body: bytes) -> SubscriptionEvent | None:
    """The subscription in a webhook, or None for the event types Verity does not need. Raises
    ValueError when the body is not what Paddle documents."""
    try:
        event = json.loads(body)
        if not str(event["event_type"]).startswith("subscription."):
            return None
        data = event["data"]
        occurred_at = _time(event["occurred_at"])
        if occurred_at is None:
            raise ValueError("no occurred_at")
        change = data.get("scheduled_change") or {}
        if data["status"] == CANCELED:
            ends_at = _time(data.get("canceled_at")) or occurred_at
        else:
            ends_at = (
                _time(change.get("effective_at")) if change.get("action") == "cancel" else None
            )
        user_id = (data.get("custom_data") or {}).get("user_id")
        return SubscriptionEvent(
            id=str(data["id"]),
            customer_id=str(data["customer_id"]),
            user_id=user_id if isinstance(user_id, str) and user_id else None,
            price_ids=tuple(str(item["price"]["id"]) for item in data["items"]),
            status=str(data["status"]),
            period_end=_time((data.get("current_billing_period") or {}).get("ends_at")),
            ends_at=ends_at,
            occurred_at=occurred_at,
        )
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"unexpected webhook body: {type(e).__name__}") from e


def money(amount: str, currency: str) -> str:
    """Paddle's smallest-unit amount ("2450", "USD") as people write it ("24.50")."""
    units = int(amount)
    return str(units) if currency in NO_DECIMALS else f"{units / 100:.2f}"


class PaddleError(RuntimeError):
    """Paddle refused a request or could not be reached. The text names no customer data."""

    def __init__(self, message: str, *, status: int = 0):
        super().__init__(message)
        self.status = status  # HTTP status of Paddle's answer; 0: there was none


class Paddle:
    """The Paddle API calls Verity makes."""

    def __init__(self, s: Settings, client: httpx.AsyncClient | None = None):
        self.client = client or httpx.AsyncClient(timeout=PADDLE_TIMEOUT_S)
        self.base = API_URLS[s.paddle_environment]
        self.headers = {"Authorization": f"Bearer {s.paddle_api_key}", "Paddle-Version": "1"}

    async def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            res = await self.client.request(
                method, self.base + path, json=body, headers=self.headers
            )
        except httpx.HTTPError as e:
            raise PaddleError(type(e).__name__) from None
        try:
            answer = res.json()
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            answer = {}
        if res.status_code >= 400 or not isinstance(answer.get("data"), dict):
            error = answer.get("error") if isinstance(answer.get("error"), dict) else {}
            raise PaddleError(
                f"HTTP {res.status_code} {error.get('code', '')}".strip(), status=res.status_code
            )
        return answer["data"]

    async def create_transaction(self, price_id: str, user_id: str) -> str:
        """Returns the transaction id. Paddle copies custom_data to the subscription."""
        data = await self._call(
            "POST",
            "/transactions",
            {
                "items": [{"price_id": price_id, "quantity": 1}],
                "custom_data": {"user_id": user_id},
            },
        )
        if not isinstance(data.get("id"), str):
            raise PaddleError("the transaction has no id")
        return data["id"]

    async def transaction(self, transaction_id: str) -> tuple[str, str | None] | None:
        """(status, id of the subscription it started, if any), or None if there is no such
        transaction, for example because it was made in the other Paddle environment."""
        try:
            data = await self._call("GET", f"/transactions/{transaction_id}")
        except PaddleError as e:
            if e.status == 404:
                return None
            raise
        subscription = data.get("subscription_id")
        return str(data.get("status")), str(subscription) if subscription else None

    async def change_transaction(self, transaction_id: str, price_id: str) -> None:
        """Make an unpaid transaction about another price."""
        items = [{"price_id": price_id, "quantity": 1}]
        await self._call("PATCH", f"/transactions/{transaction_id}", {"items": items})

    def _change(self, price_id: str) -> dict:
        return {
            "items": [{"price_id": price_id, "quantity": 1}],
            "proration_billing_mode": "prorated_immediately",
            "on_payment_failure": "prevent_change",
        }

    async def preview_change(self, subscription_id: str, price_id: str) -> tuple[str, str, str]:
        """(charge or credit, amount in the smallest unit, currency) of switching now."""
        path = f"/subscriptions/{subscription_id}/preview"
        data = await self._call("PATCH", path, self._change(price_id))
        try:
            result = data["update_summary"]["result"]
            return str(result["action"]), str(result["amount"]), str(result["currency_code"])
        except (KeyError, TypeError) as e:
            raise PaddleError("the preview has no amount") from e

    async def change_price(self, subscription_id: str, price_id: str) -> None:
        await self._call("PATCH", f"/subscriptions/{subscription_id}", self._change(price_id))

    async def portal_url(self, customer_id: str, subscription_ids: list[str]) -> str:
        data = await self._call(
            "POST",
            f"/customers/{customer_id}/portal-sessions",
            {"subscription_ids": subscription_ids},
        )
        try:
            return str(data["urls"]["general"]["overview"])
        except (KeyError, TypeError) as e:
            raise PaddleError("the portal session has no link") from e


class Billing:
    """Which plan an account has, and changing it. `paddle` is None while billing is off; plans
    already paid for keep working then."""

    def __init__(self, store: Store, settings: Settings, paddle: Paddle | None = None):
        self.store = store
        self.settings = settings
        self.paddle = paddle
        self.plan_of_price = {
            price: plan for plan, prices in settings.paddle_price_ids.items() for price in prices
        }

    # ---- reading ----
    async def subscriptions(self, user_id: str) -> list[Subscription]:
        """Newest first. Subscriptions of the other Paddle environment do not count: plans paid
        with a test card in the sandbox end when the site starts to sell."""
        rows = await self.store.db.all(
            f"SELECT {SUBSCRIPTION_COLUMNS}, environment FROM subscriptions WHERE user_id = ? "
            "ORDER BY occurred_at DESC",
            (user_id,),
        )
        ours = (None, self.settings.paddle_environment)
        return [Subscription(*r[:-1]) for r in rows if self.paddle is None or r[-1] in ours]

    async def current(self, user_id: str) -> tuple[Plan, Subscription | None]:
        """The account's plan (the best one paid for) and the subscription to show and manage.
        That is one that will be charged again if there is any, so it can always be cancelled."""
        subscriptions = await self.subscriptions(user_id)
        now = self.store.now()
        running = [s for s in subscriptions if s.entitled(now)]
        for s in running:
            if s.plan_id not in load_plans():
                log.error("subscription %s has no known plan (%s)", s.id, s.plan_id)

        def price(s: Subscription) -> float:
            return plan_or_free(s.plan_id).price_usd

        best = max(running, key=price, default=None)
        # Among equals max() keeps the first, which is the newest.
        shown = max(
            subscriptions,
            key=lambda s: (s.will_charge, s.entitled(now), price(s)),
            default=None,
        )
        return plan_or_free(best.plan_id if best else None), shown

    async def plan(self, user_id: str) -> Plan:
        return (await self.current(user_id))[0]

    # ---- changing: each asks Paddle, whose webhook then updates the subscription ----
    def _price(self, plan_id: str) -> str:
        """The price sold today: the first one listed for the plan."""
        prices = self.settings.paddle_price_ids.get(plan_id)
        if plan_id not in load_plans() or not prices:
            raise AccountError(400, "There is no such paid plan.")
        return prices[0]

    async def checkout(self, user_id: str, plan_id: str) -> str:
        """The address of the page that takes the payment. An account has one checkout: asking
        again shows the same transaction, so paying in two tabs cannot start two plans."""
        assert self.paddle is not None
        price = self._price(plan_id)
        lock = f"checkout:{user_id}"
        if (wait := await self.store.hit(lock, 1, CHECKOUT_LOCK_S)) is not None:
            raise AccountError(429, CHECKOUT_BUSY, retry_after=min(wait, 5))
        try:
            known = await self.subscriptions(user_id)
            now = self.store.now()
            if any(s.entitled(now) or (s.status == "paused" and not s.over(now)) for s in known):
                raise AccountError(409, "You already have a plan. Change it on your account page.")
            transaction = await self._open_transaction(user_id, price, {s.id for s in known})
        except PaddleError as e:
            log.error("paddle checkout failed: %s", e)
            raise AccountError(502, UNREACHABLE) from None
        finally:
            await self.store.clear_hits(lock)
        return f"{self.settings.public_url}/checkout?_ptxn={transaction}"

    async def _open_transaction(self, user_id: str, price: str, known: set[str]) -> str:
        """The account's unpaid transaction, or a new one. `known`: its subscriptions that have
        been reported to us; a paid transaction of any other is still on its way."""
        assert self.paddle is not None
        db = self.store.db
        last = await db.one(
            "SELECT transaction_id, price_id FROM checkouts WHERE user_id = ?", (user_id,)
        )
        found = await self.paddle.transaction(last[0]) if last else None
        if last and found:
            if found[0] in UNPAID:
                if await self._about(user_id, last[0], last[1], price):
                    return last[0]
                # Refused. It may have been paid this very moment, so look again.
                found = await self.paddle.transaction(last[0]) or (CANCELED, None)
            status, subscription_id = found
            if status not in (*UNPAID, CANCELED) and subscription_id not in known:
                raise AccountError(409, PAYMENT_OPEN)
        transaction = await self.paddle.create_transaction(price, user_id)
        await db.run(
            "INSERT INTO checkouts (user_id, transaction_id, price_id, created_at) "
            "VALUES (?, ?, ?, ?) ON CONFLICT (user_id) DO UPDATE SET "
            "transaction_id = excluded.transaction_id, price_id = excluded.price_id, "
            "created_at = excluded.created_at",
            (user_id, transaction, price, self.store.now().isoformat()),
        )
        return transaction

    async def _about(self, user_id: str, transaction_id: str, old_price: str, price: str) -> bool:
        """Make the account's unpaid transaction about `price`. False: Paddle does not allow it."""
        assert self.paddle is not None
        if old_price == price:
            return True
        sql = "UPDATE checkouts SET price_id = ? WHERE user_id = ?"
        # Unknown until Paddle answers: if the answer is lost, the next checkout must ask again.
        await self.store.db.run(sql, ("", user_id))
        try:
            await self.paddle.change_transaction(transaction_id, price)
        except PaddleError as e:
            if 400 <= e.status < 500 and e.status != 429:  # 429: too many requests for now
                log.warning("paddle did not change a checkout (%s)", e)
                return False
            raise
        await self.store.db.run(sql, (price, user_id))
        return True

    async def _upgradable(self, user_id: str, plan_id: str) -> tuple[Subscription, str]:
        price = self._price(plan_id)
        plan, subscription = await self.current(user_id)
        if subscription is None or not subscription.entitled(self.store.now()):
            raise AccountError(409, "You have no running plan to change. Choose a plan first.")
        if load_plans()[plan_id].price_usd <= plan.price_usd:
            raise AccountError(
                409,
                "To move to a lower plan, cancel under Manage billing. You keep your plan until "
                "the end of the paid period and can then choose another.",
            )
        if subscription.status != "active" or subscription.ends_at:
            raise AccountError(
                409,
                "Your plan can't be changed during a trial, once it is cancelled or while a "
                "payment is open. See Manage billing.",
            )
        return subscription, price

    async def preview_upgrade(self, user_id: str, plan_id: str) -> dict[str, str]:
        assert self.paddle is not None
        subscription, price = await self._upgradable(user_id, plan_id)
        try:
            action, amount, currency = await self.paddle.preview_change(subscription.id, price)
            shown = money(amount if action == "charge" else "0", currency)
        except (PaddleError, ValueError) as e:
            log.error("paddle preview failed: %s", e)
            raise AccountError(502, UNREACHABLE) from None
        return {"amount": shown, "currency": currency}

    async def upgrade(self, user_id: str, plan_id: str) -> None:
        assert self.paddle is not None
        subscription, price = await self._upgradable(user_id, plan_id)
        try:
            await self.paddle.change_price(subscription.id, price)
        except PaddleError as e:
            log.error("paddle upgrade failed: %s", e)
            raise AccountError(502, UNSURE) from None

    async def portal(self, user_id: str) -> str:
        assert self.paddle is not None
        _, subscription = await self.current(user_id)
        if subscription is None:
            raise AccountError(409, "There is no billing for this account yet.")
        try:
            return await self.paddle.portal_url(subscription.customer_id, [subscription.id])
        except PaddleError as e:
            log.error("paddle portal failed: %s", e)
            raise AccountError(502, UNREACHABLE) from None

    # ---- webhooks ----
    async def receive(self, signature: str | None, body: bytes) -> None:
        """Apply one webhook. Raises AccountError(400) when it is not genuine or not readable."""
        secret = self.settings.paddle_webhook_secret
        if not signature_ok(signature, body, secret, self.store.now()):
            raise AccountError(400, "Invalid signature.")
        try:
            event = parse_event(body)
        except ValueError as e:
            log.error("paddle webhook not understood: %s", e)
            raise AccountError(400, "Unexpected body.") from None
        if event is not None:
            await self._apply(event)

    async def _apply(self, e: SubscriptionEvent) -> None:
        plan_id = next(
            (self.plan_of_price[p] for p in e.price_ids if p in self.plan_of_price), None
        )
        if plan_id is None:
            # Keep the plan it had: the customer paid. Fix PADDLE_PRICE_IDS, then resend the event.
            log.error("subscription %s has a price missing in PADDLE_PRICE_IDS", e.id)
        if e.user_id is None:
            log.error("subscription %s does not say which account it is for", e.id)
        await self.store.db.run(
            "INSERT INTO subscriptions (id, user_id, customer_id, plan_id, status, period_end, "
            "ends_at, occurred_at, environment) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET "
            "user_id = COALESCE(excluded.user_id, subscriptions.user_id), "
            "customer_id = excluded.customer_id, "
            "plan_id = COALESCE(excluded.plan_id, subscriptions.plan_id), "
            "status = excluded.status, period_end = excluded.period_end, "
            "ends_at = excluded.ends_at, occurred_at = excluded.occurred_at, "
            "environment = excluded.environment "
            "WHERE subscriptions.occurred_at <= excluded.occurred_at",
            (e.id, e.user_id, e.customer_id, plan_id, e.status, e.period_end, e.ends_at,
             e.occurred_at, self.settings.paddle_environment),
        )  # fmt: skip
        log.info("subscription %s is %s (%s)", e.id, e.status, plan_id)
        if e.user_id:
            await self._warn_about_charges(e.user_id)

    async def _warn_about_charges(self, user_id: str) -> None:
        """Tell the operator about charges a customer cannot have wanted. Neither should happen;
        both need a person to cancel and refund in Paddle."""
        charged = [s.id for s in await self.subscriptions(user_id) if s.will_charge]
        if not charged:
            return
        if await self.store.db.one("SELECT 1 FROM users WHERE id = ?", (user_id,)) is None:
            log.error("cancel in Paddle: %s charges for a deleted account", ", ".join(charged))
        elif len(charged) > 1:
            log.error("one account is charged for several plans: %s", ", ".join(charged))
