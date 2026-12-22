import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from site_helpers import EMAIL, PASSWORD
from test_config_trace_schemas import BILLING
from test_config_trace_schemas import settings as plain_settings

from app.accounts import AccountError
from app.billing import (
    CHECKOUT_LOCK_S,
    PADDLE_TIMEOUT_S,
    Billing,
    Paddle,
    money,
    parse_event,
    signature_ok,
)
from app.config import startup_problems
from app.plans import PLANS_PATH, load_plans

SECRET = BILLING["paddle_webhook_secret"]
START = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


# ---- signatures. The first case is the test vector of Paddle's own SDK.
SDK_SECRET = "pdl_ntf_01hbpjmytsa32fhr36nqgc3kgb_WvRO0eL4Bj9rgYYIBZY6wZhG4EHy9jzh"
SDK_HEADER = (
    "ts=1696195954;h1=dummy;h1=d96299976a6eb066f484d7fde011ac56fc32b38fc9940bc419d6e537fdc6ef02"
)
SDK_TIME = datetime.fromtimestamp(1696195954, UTC)


def test_paddles_own_test_vector():
    assert signature_ok(SDK_HEADER, b"hello-world", SDK_SECRET, SDK_TIME)


@pytest.mark.parametrize(
    "header, body, secret, late_s",
    [
        (SDK_HEADER, b"hello-world!", SDK_SECRET, 0),
        (SDK_HEADER, b"hello-world", "other", 0),
        (SDK_HEADER, b"hello-world", "", 0),
        (SDK_HEADER, b"hello-world", SDK_SECRET, 301),
        (SDK_HEADER, b"hello-world", SDK_SECRET, -301),
        (SDK_HEADER.replace("1696195954", "1696195955"), b"hello-world", SDK_SECRET, 0),
        ("ts=1696195954;h1=dummy", b"hello-world", SDK_SECRET, 0),
        ("ts=1696195954", b"hello-world", SDK_SECRET, 0),
        ("ts=²;h1=é", b"hello-world", SDK_SECRET, 0),
        ("", b"hello-world", SDK_SECRET, 0),
        (None, b"hello-world", SDK_SECRET, 0),
    ],
)
def test_other_signatures_are_refused(header, body, secret, late_s):
    assert not signature_ok(header, body, secret, SDK_TIME + timedelta(seconds=late_s))


@pytest.mark.parametrize(
    "amount, currency, shown",
    [("2450", "USD", "24.50"), ("5", "EUR", "0.05"), ("0", "USD", "0.00"), ("900", "JPY", "900")],
)
def test_money(amount, currency, shown):
    assert money(amount, currency) == shown


# ---- the plans file
def plans_file(tmp_path, *changes: dict | None):
    """A copy of plans.json with changes to its first plans, in order; None removes a plan."""
    plans = json.loads(PLANS_PATH.read_text(encoding="utf-8"))["plans"]
    changed = [p | c for p, c in zip(plans, changes, strict=False) if c is not None]
    path = tmp_path / "plans.json"
    path.write_text(json.dumps({"plans": changed + plans[len(changes) :]}), encoding="utf-8")
    return path


def test_another_plan_needs_only_the_file(tmp_path):
    path = plans_file(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    more = {"id": "max", "name": "Max", "price_usd": 298, "monthly_claims": 8000}
    data["plans"].append(data["plans"][-1] | more)  # the same limits and price per claim are fine
    path.write_text(json.dumps(data), encoding="utf-8")
    assert list(load_plans(path)) == ["free", "plus", "pro", "business", "max"]


def test_the_claims_a_message_asks_for_are_enough(tmp_path):
    assert load_plans(plans_file(tmp_path, {}, {}, {"monthly_claims": 1021}))


@pytest.mark.parametrize(
    "changes, reason",
    [
        ([None], "the first plan must be 'free' with price 0"),
        ([{"price_usd": 1}], "the first plan must be 'free' with price 0"),
        ([{}, {"id": "free"}], "plan ids must be unique"),
        ([{}, {"price_usd": 0}], "'plus' must cost more than 'free', the plan before it: $0 is"),
        ([{}, {}, {"price_usd": 12}], "'pro' must cost more than 'plus', the plan before it: $12"),
        ([{}, {}, {}, {"price_usd": 48.5}], "'business' must cost more than 'pro'"),
        ([{}, {"api_keys": 0}], "its api_keys is lower: 0 instead of at least 1"),
        ([{}, {}, {"daily_checks": 49}], "'pro' costs more than 'plus' but its daily_checks is"),
        ([{}, {}, {"rate_per_minute": 9}], "rate_per_minute is lower: 9 instead of at least 10"),
        ([{}, {}, {"monthly_claims": 249}], "monthly_claims is lower: 249 instead of at least"),
        (
            [{}, {}, {"monthly_claims": 1000}],
            "a claim costs more with 'pro' than with 'plus': at $49, 'pro' needs at least 1021 "
            "monthly_claims instead of 1000",
        ),
        ([{}, {}, {"monthly_claims": 1020}], "needs at least 1021 monthly_claims instead of 1020"),
        ([{"summary": ""}], "plans.0.summary: String should have at least 1 character"),
        ([{}, {"monthly_claims": 0}], "plans.1.monthly_claims: Input should be greater than"),
    ],
)
def test_a_wrong_plans_file_says_what_is_wrong(tmp_path, changes, reason):
    with pytest.raises(ValueError) as e:
        load_plans(plans_file(tmp_path, *changes))
    assert str(e.value).startswith("plans.json: ") and reason in str(e.value)


def test_the_app_does_not_start_with_a_wrong_plans_file(tmp_path, monkeypatch):
    path = plans_file(tmp_path, {}, {"price_usd": 0})
    monkeypatch.setattr("app.config.load_plans", lambda: load_plans(path))
    for settings in (plain_settings(), plain_settings(**BILLING)):
        [problem] = startup_problems(settings)
        assert "'plus' must cost more than 'free'" in problem


# ---- a stand-in for Paddle
class FakePaddle:
    """Answers the API calls and signs webhooks like Paddle does."""

    def __init__(self):
        self.requests: list[tuple[str, str, dict]] = []
        self.error: Exception | tuple[int, dict] | None = None
        self.result = {"action": "charge", "amount": "2450", "currency_code": "USD"}
        self.transactions: dict[str, dict] = {}
        self.slow_s = 0.0

    async def handle(self, request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(self.slow_s)
        return self.answer(request)

    def answer(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer k"
        assert request.headers["paddle-version"] == "1"
        assert request.url.host == "sandbox-api.paddle.com"
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        self.requests.append((request.method, path, body))
        if isinstance(self.error, Exception):
            raise self.error
        if self.error:
            return httpx.Response(self.error[0], json=self.error[1])
        if path == "/transactions":
            id_ = f"txn_{len(self.transactions) + 1}"
            self.transactions[id_] = {"id": id_, "status": "draft", "subscription_id": None, **body}
            return httpx.Response(201, json={"data": self.transactions[id_]})
        if path.startswith("/transactions/"):
            found = self.transactions.get(path.removeprefix("/transactions/"))
            if found is None:
                return httpx.Response(404, json={"error": {"code": "not_found"}})
            if request.method == "PATCH":
                if found["status"] not in ("draft", "ready"):
                    return httpx.Response(400, json={"error": {"code": "transaction_immutable"}})
                found.update(body)
            return httpx.Response(200, json={"data": found})
        if path.endswith("/preview"):
            return httpx.Response(200, json={"data": {"update_summary": {"result": self.result}}})
        if path.endswith("/portal-sessions"):
            urls = {"general": {"overview": "https://portal.example/x"}}
            return httpx.Response(201, json={"data": {"urls": urls}})
        return httpx.Response(200, json={"data": {"id": "sub_1"}})

    def client(self) -> Paddle:
        transport = httpx.MockTransport(self.handle)
        return Paddle(plain_settings(**BILLING), httpx.AsyncClient(transport=transport))


def event(status="active", *, price="pri_1", at=START, user="u", sub="sub_1", kind=None, **data):
    body = {
        "event_id": "evt_1",
        "event_type": kind or f"subscription.{'updated' if status == 'active' else status}",
        "occurred_at": at.isoformat().replace("+00:00", "Z"),
        "data": {
            "id": sub,
            "status": status,
            "customer_id": "ctm_1",
            "items": [{"quantity": 1, "price": {"id": price}}],
            "custom_data": {"user_id": user} if user else None,
            "current_billing_period": {
                "starts_at": "2026-12-22T00:00:00Z",
                "ends_at": "2027-01-22T00:00:00Z",
            },
            "scheduled_change": None,
            "canceled_at": None,
            **data,
        },
    }
    return json.dumps(body).encode()


def test_parse_event():
    e = parse_event(
        event(scheduled_change={"action": "cancel", "effective_at": "2027-01-22T00:00:00Z"})
    )
    assert (e.id, e.customer_id, e.user_id, e.price_ids) == ("sub_1", "ctm_1", "u", ("pri_1",))
    assert e.period_end == e.ends_at == "2027-01-22T00:00:00.000000+00:00"
    paused = parse_event(
        event(scheduled_change={"action": "pause", "effective_at": "2027-01-22T00:00:00Z"})
    )
    assert paused.ends_at is None  # not cancelled
    over = parse_event(
        event("canceled", canceled_at="2027-01-22T00:00:00Z", current_billing_period=None)
    )
    assert over.ends_at.startswith("2027-01-22") and over.period_end is None
    assert parse_event(event(kind="transaction.completed")) is None


def test_event_times_compare_as_text():
    times = ["2026-12-22T12:00:00Z", "2026-12-22T12:00:00.5Z", "2026-12-22T12:00:00.621022Z",
             "2026-12-22T14:00:01+02:00"]  # fmt: skip
    found = [parse_event(event().replace(b"2026-12-22T12:00:00Z", t.encode(), 1)).occurred_at
             for t in times]  # fmt: skip
    assert found == sorted(found) and len(set(found)) == 4


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"[]",
        b"{}",
        b'{"event_type": "subscription.updated"}',
        event(items=None),
        event().replace(b"T12:00:00Z", b"x"),
    ],
)
def test_unreadable_events_are_errors(body):
    with pytest.raises(ValueError):
        parse_event(body)


# ---- the whole flow
@pytest.fixture
def shop(open_site):
    """A site with billing on and one signed-in member."""
    fake = FakePaddle()
    site = open_site(paddle=fake.client(), rate_limit_per_ip=100, **BILLING)
    site.paddle = fake
    site.signup()
    [(site.user_id,)] = site.db(site.store.db.all, "SELECT id FROM users")

    def deliver(body: bytes, secret=SECRET, age_s=0):
        ts = str(int(site.store.now().timestamp()) - age_s)
        h1 = hmac.new(secret.encode(), f"{ts}:".encode() + body, hashlib.sha256).hexdigest()
        return site.client.post(
            "/api/billing/webhook", content=body, headers={"Paddle-Signature": f"ts={ts};h1={h1}"}
        )

    def subscribed(status="active", **kw):
        r = deliver(event(status, user=kw.pop("user", site.user_id), **kw))
        assert r.status_code == 200, r.text
        return site.me()

    site.deliver, site.subscribed = deliver, subscribed
    return site


def test_plans_and_health(shop, open_site):
    data = shop.get("/plans").json()
    assert data["billing"] and [p["id"] for p in data["plans"]] == list(load_plans())
    assert data["paddle"] == {"environment": "sandbox", "client_token": "c"}
    assert shop.get("/health").json()["billing"] is True


def test_without_billing_all_plans_are_shown_but_none_can_be_bought(open_site):
    site = open_site()
    data = site.get("/plans").json()
    assert data["billing"] is False and data["paddle"] is None
    assert [p["id"] for p in data["plans"]] == ["free", "plus", "pro", "business"]
    assert all(p["summary"] for p in data["plans"])
    site.signup()
    for plan in load_plans():
        for path in ("checkout", "upgrade", "upgrade/preview", "portal", "webhook"):
            assert site.post(f"/billing/{path}", {"plan": plan}).status_code == 404
    assert site.me()["plan"]["id"] == "free"


def test_buying_a_plan(shop):
    r = shop.post("/billing/checkout", {"plan": "plus"})
    assert r.json() == {"url": "https://verity.example/checkout?_ptxn=txn_1"}
    method, path, body = shop.paddle.requests[-1]
    assert (method, path) == ("POST", "/transactions")
    assert body["items"] == [{"price_id": "pri_1", "quantity": 1}]
    assert body["custom_data"] == {"user_id": shop.user_id} and EMAIL not in json.dumps(body)
    assert shop.me()["plan"]["id"] == "free"  # nothing is granted before the webhook

    me = shop.subscribed()
    assert me["plan"]["id"] == "plus" and me["usage"]["claims_remaining"] == 250
    assert me["subscription"] == {
        "status": "active", "plan_id": "plus",
        "period_end": "2027-01-22T00:00:00.000000+00:00", "ends_at": None,
    }  # fmt: skip
    assert shop.post("/billing/checkout", {"plan": "pro"}).status_code == 409


def test_an_account_has_one_open_checkout(shop):
    """Two tabs, both paid, would be two plans that are both charged every month."""
    first = shop.post("/billing/checkout", {"plan": "plus"}).json()
    assert shop.post("/billing/checkout", {"plan": "plus"}).json() == first
    assert shop.post("/billing/checkout", {"plan": "pro"}).json() == first  # now about Pro
    assert list(shop.paddle.transactions) == ["txn_1"]
    assert shop.paddle.transactions["txn_1"]["items"] == [{"price_id": "pri_2", "quantity": 1}]


def test_paid_but_not_reported_yet(shop):
    """Between the payment and Paddle's webhook a second checkout would sell a second plan."""
    shop.post("/billing/checkout", {"plan": "plus"})
    shop.paddle.transactions["txn_1"] |= {"status": "paid"}
    r = shop.post("/billing/checkout", {"plan": "plus"})
    assert r.status_code == 409 and "being processed" in r.json()["detail"]
    shop.paddle.transactions["txn_1"] |= {"status": "completed", "subscription_id": "sub_1"}
    assert shop.post("/billing/checkout", {"plan": "plus"}).status_code == 409
    shop.subscribed()
    assert "already have a plan" in shop.post("/billing/checkout", {"plan": "pro"}).text
    # That subscription is known and over: buying again starts a new transaction.
    shop.subscribed("canceled", at=START + timedelta(days=1))
    r = shop.post("/billing/checkout", {"plan": "plus"})
    assert r.json()["url"].endswith("_ptxn=txn_2")


@pytest.mark.parametrize("gone", ["canceled", None])
def test_a_checkout_that_is_gone_is_replaced(shop, gone):
    shop.post("/billing/checkout", {"plan": "plus"})
    if gone:
        shop.paddle.transactions["txn_1"]["status"] = gone
    else:  # for example made in the sandbox, before the switch to production
        shop.paddle.transactions = {"other": {}, "txn_x": {}}
    r = shop.post("/billing/checkout", {"plan": "plus"})
    assert r.status_code == 200 and not r.json()["url"].endswith("_ptxn=txn_1")


def test_a_checkout_paddle_will_not_change_is_replaced(shop):
    shop.post("/billing/checkout", {"plan": "plus"})
    real = shop.paddle.answer

    def locked(request):
        if request.method == "PATCH":
            return httpx.Response(400, json={"error": {"code": "transaction_locked"}})
        return real(request)

    shop.paddle.answer = locked
    r = shop.post("/billing/checkout", {"plan": "pro"})
    assert r.json()["url"].endswith("_ptxn=txn_2")


def test_a_checkout_whose_change_was_not_answered_is_changed_again(shop):
    """Or a visitor who goes back to Plus would be shown a checkout that charges for Pro."""
    shop.post("/billing/checkout", {"plan": "plus"})
    real = shop.paddle.answer

    def lost(request):
        response = real(request)
        if request.method == "PATCH":
            raise httpx.ReadTimeout("no answer")
        return response

    shop.paddle.answer = lost
    assert shop.post("/billing/checkout", {"plan": "pro"}).status_code == 502
    assert shop.paddle.transactions["txn_1"]["items"][0]["price_id"] == "pri_2"
    shop.paddle.answer = real
    assert shop.post("/billing/checkout", {"plan": "plus"}).json()["url"].endswith("_ptxn=txn_1")
    assert shop.paddle.transactions["txn_1"]["items"][0]["price_id"] == "pri_1"


def test_a_checkout_that_is_paid_while_it_is_changed(shop):
    """In another tab. Opening a second one would sell a second plan."""
    shop.post("/billing/checkout", {"plan": "plus"})
    real = shop.paddle.answer

    def paid_just_now(request):
        if request.method == "PATCH":
            shop.paddle.transactions["txn_1"]["status"] = "paid"
        return real(request)

    shop.paddle.answer = paid_just_now
    r = shop.post("/billing/checkout", {"plan": "pro"})
    assert r.status_code == 409 and "being processed" in r.json()["detail"]
    assert list(shop.paddle.transactions) == ["txn_1"]


def test_when_paddle_is_too_busy_no_second_checkout_is_opened(shop):
    shop.post("/billing/checkout", {"plan": "plus"})
    real = shop.paddle.answer

    def busy(request):
        if request.method == "PATCH":
            return httpx.Response(429, json={"error": {"code": "too_many_requests"}})
        return real(request)

    shop.paddle.answer = busy
    assert shop.post("/billing/checkout", {"plan": "pro"}).status_code == 502
    assert list(shop.paddle.transactions) == ["txn_1"]


async def test_the_checkout_lock_outlasts_all_calls_to_paddle(any_store):
    """Reading, changing, reading again and creating a transaction."""
    fake = FakePaddle()
    billing = Billing(any_store, plain_settings(**BILLING), fake.client())
    await billing.checkout("u", "plus")
    real = fake.answer

    def locked(request):
        if request.method == "PATCH":
            fake.requests.append(("PATCH", "", {}))
            return httpx.Response(400, json={"error": {"code": "transaction_locked"}})
        return real(request)

    fake.answer, fake.requests = locked, []
    await billing.checkout("u", "pro")
    assert [method for method, *_ in fake.requests] == ["GET", "PATCH", "GET", "POST"]
    assert CHECKOUT_LOCK_S > len(fake.requests) * PADDLE_TIMEOUT_S


async def test_two_checkouts_at_once_make_one_transaction(any_store):
    fake = FakePaddle()
    fake.slow_s = 0.05
    billing = Billing(any_store, plain_settings(**BILLING), fake.client())
    asked = [billing.checkout("u", "plus") for _ in range(4)]
    results = await asyncio.gather(*asked, return_exceptions=True)
    urls = [r for r in results if isinstance(r, str)]
    busy = [r for r in results if isinstance(r, AccountError)]
    assert len(urls) == 1 and [e.status for e in busy] == [429] * 3
    assert await billing.checkout("u", "plus") == urls[0] and len(fake.transactions) == 1


def test_a_cancelled_plan_ends_without_a_last_webhook(shop):
    end = {"action": "cancel", "effective_at": "2027-01-22T00:00:00Z"}
    shop.subscribed(scheduled_change=end)
    shop.set_time(datetime(2027, 1, 24, 12, tzinfo=UTC))
    shop.login()
    me = shop.me()  # a late webhook costs nobody their plan
    assert (me["plan"]["id"], me["subscription"]["status"]) == ("plus", "active")
    shop.set_time(datetime(2027, 1, 25, 12, tzinfo=UTC))
    me = shop.me()
    assert (me["plan"]["id"], me["subscription"]["status"]) == ("free", "canceled")
    assert shop.post("/billing/checkout", {"plan": "pro"}).status_code == 200


def test_plans_bought_in_the_sandbox_end_when_selling_starts(shop):
    """Anyone can pay there with a test card."""
    shop.subscribed()
    billing = Billing(shop.store, plain_settings(**BILLING), shop.paddle.client())
    assert shop.db(billing.plan, shop.user_id).id == "plus"
    live = plain_settings(**BILLING, paddle_environment="production")
    billing = Billing(shop.store, live, Paddle(live))
    plan, subscription = shop.db(billing.current, shop.user_id)
    assert plan.id == "free" and subscription is None


def test_a_subscription_that_will_be_charged_is_the_one_shown(shop, caplog):
    """If an account does end up with two, the one to cancel must be reachable."""
    end = {"action": "cancel", "effective_at": "2027-01-22T00:00:00Z"}
    shop.subscribed(sub="sub_pro", price="pri_2", scheduled_change=end)
    me = shop.subscribed(sub="sub_plus", at=START - timedelta(days=1))
    assert me["plan"]["id"] == "pro" and me["subscription"]["plan_id"] == "plus"
    shop.post("/billing/portal")
    assert shop.paddle.requests[-1][2] == {"subscription_ids": ["sub_plus"]}
    assert "ERROR" not in caplog.text  # only one of them is charged
    shop.subscribed(sub="sub_pro", price="pri_2", at=START + timedelta(days=1))
    assert "sub_pro" in caplog.text and "sub_plus" in caplog.text


def test_a_charge_for_a_deleted_account_is_reported(shop, caplog):
    shop.delete("/account", {"password": PASSWORD})
    assert shop.deliver(event(user=shop.user_id)).status_code == 200
    assert "sub_1" in caplog.text and "ERROR" in caplog.text


def test_the_plans_limits_apply(shop):
    shop.subscribed()
    for i in range(3):
        assert shop.post("/account/keys", {"name": f"k{i}"}).status_code == 201
    r = shop.post("/account/keys", {"name": "k4"})
    assert r.status_code == 409 and "3 API keys" in r.json()["detail"]
    codes = [shop.check().status_code for _ in range(11)]
    assert codes == [202] * 10 + [429]  # 10 per minute on Plus, 5 on Free


def test_buying_the_largest_plan(shop):
    assert shop.post("/billing/checkout", {"plan": "business"}).status_code == 200
    assert shop.paddle.requests[-1][2]["items"] == [{"price_id": "pri_3", "quantity": 1}]
    me = shop.subscribed(price="pri_3")
    assert me["plan"] == load_plans()["business"].model_dump()
    assert me["largest_plan"] is True
    assert me["usage"]["claims_remaining"] == 4000


@pytest.mark.parametrize("plan", ["free", "gold", ""])
def test_only_paid_plans_can_be_bought(shop, plan):
    assert shop.post("/billing/checkout", {"plan": plan}).status_code == 400
    assert shop.paddle.requests == []


def test_billing_needs_a_session_and_the_header(shop):
    stranger = shop.browser()
    assert shop.post("/billing/checkout", {"plan": "plus"}, client=stranger).status_code == 401
    assert shop.client.post("/api/billing/checkout", json={"plan": "plus"}).status_code == 403


@pytest.mark.parametrize(
    "status, plan",
    [("trialing", "plus"), ("past_due", "plus"), ("paused", "free"), ("canceled", "free")],
)
def test_which_states_keep_the_plan(shop, status, plan):
    shop.subscribed()
    me = shop.subscribed(status, at=START + timedelta(days=1))
    assert me["plan"]["id"] == plan and me["subscription"]["status"] == status


def test_cancelling_keeps_the_plan_until_the_end(shop):
    end = {"action": "cancel", "effective_at": "2027-01-22T00:00:00Z"}
    me = shop.subscribed(scheduled_change=end)
    assert me["plan"]["id"] == "plus" and me["subscription"]["ends_at"].startswith("2027-01-22")
    shop.subscribed("canceled", at=START + timedelta(days=31), canceled_at="2027-01-22T00:00:00Z")
    assert shop.me()["plan"]["id"] == "free"
    assert shop.post("/billing/checkout", {"plan": "pro"}).status_code == 200  # may come back


def test_late_and_repeated_webhooks_change_nothing(shop):
    shop.subscribed("canceled", at=START + timedelta(hours=1))
    assert shop.subscribed("active", at=START)["plan"]["id"] == "free"  # older, arrived later
    me = shop.subscribed("canceled", at=START + timedelta(hours=1))
    assert me["subscription"]["status"] == "canceled"
    assert len(shop.db(shop.store.db.all, "SELECT id FROM subscriptions")) == 1


def test_forged_and_stale_webhooks_are_refused(shop):
    body = event(user=shop.user_id)
    assert shop.deliver(body, secret="wrong").status_code == 400
    assert shop.deliver(body, age_s=600).status_code == 400
    assert shop.client.post("/api/billing/webhook", content=body).status_code == 400
    assert shop.deliver(b"[]").status_code == 400
    assert shop.deliver(b"x" * 1_000_001).status_code == 413
    assert shop.me()["plan"]["id"] == "free"


def test_other_events_are_accepted_and_ignored(shop):
    assert shop.deliver(event(kind="transaction.completed")).status_code == 200
    assert shop.me()["subscription"] is None


def test_an_unknown_price_never_takes_a_paid_plan_away(shop):
    shop.subscribed()
    me = shop.subscribed(price="pri_unknown", at=START + timedelta(days=31))
    assert me["plan"]["id"] == "plus"


def test_an_unknown_price_grants_nothing(shop):
    me = shop.subscribed(price="pri_unknown")
    assert me["plan"]["id"] == "free" and me["subscription"]["status"] == "active"


def test_an_event_without_the_account_keeps_the_known_one(shop):
    shop.subscribed()
    assert shop.subscribed("past_due", user=None, at=START + timedelta(1))["plan"]["id"] == "plus"


def test_customers_on_an_old_price_keep_their_plan(open_site):
    fake = FakePaddle()
    prices = {"plus": ["pri_new", "pri_old"], "pro": "pri_2"}
    site = open_site(paddle=fake.client(), **(BILLING | {"paddle_price_ids": prices}))
    site.signup()
    assert site.app.state.billing.plan_of_price["pri_old"] == "plus"
    site.post("/billing/checkout", {"plan": "plus"})
    assert fake.requests[-1][2]["items"][0]["price_id"] == "pri_new"


def test_upgrading(shop):
    assert shop.post("/billing/upgrade", {"plan": "pro"}).status_code == 409  # nothing to upgrade
    shop.subscribed()
    r = shop.post("/billing/upgrade/preview", {"plan": "pro"})
    assert r.json() == {"amount": "24.50", "currency": "USD"}
    assert shop.post("/billing/upgrade", {"plan": "pro"}).json() == {"status": "upgraded"}
    preview, change = shop.paddle.requests
    assert preview[:2] == ("PATCH", "/subscriptions/sub_1/preview")
    assert change[:2] == ("PATCH", "/subscriptions/sub_1") and change[2] == preview[2]
    assert change[2] == {
        "items": [{"price_id": "pri_2", "quantity": 1}],
        "proration_billing_mode": "prorated_immediately",
        "on_payment_failure": "prevent_change",
    }
    assert shop.me()["plan"]["id"] == "plus"  # until Paddle says so
    assert shop.subscribed(price="pri_2", at=START + timedelta(1))["plan"]["id"] == "pro"
    lower = shop.post("/billing/upgrade", {"plan": "plus"})
    assert lower.status_code == 409 and "lower plan" in lower.json()["detail"]


@pytest.mark.parametrize(
    "status, kw",
    [
        ("past_due", {}),
        (
            "active",
            {"scheduled_change": {"action": "cancel", "effective_at": "2027-01-22T00:00:00Z"}},
        ),
    ],
)
def test_no_upgrade_while_a_payment_is_open_or_it_is_cancelled(shop, status, kw):
    shop.subscribed(status, **kw)
    assert shop.post("/billing/upgrade", {"plan": "pro"}).status_code == 409
    assert shop.paddle.requests == []


def test_a_credit_is_shown_as_nothing_to_pay(shop):
    shop.subscribed()
    shop.paddle.result = {"action": "credit", "amount": "100", "currency_code": "USD"}
    r = shop.post("/billing/upgrade/preview", {"plan": "pro"})
    assert r.json()["amount"] == "0.00"


def test_the_portal(shop):
    assert shop.post("/billing/portal").status_code == 409
    shop.subscribed()
    assert shop.post("/billing/portal").json() == {"url": "https://portal.example/x"}
    method, path, body = shop.paddle.requests[-1]
    assert path == "/customers/ctm_1/portal-sessions" and body == {"subscription_ids": ["sub_1"]}


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectTimeout("x"),
        (403, {"error": {"code": "forbidden", "detail": "key k is wrong"}}),
        (200, {"unexpected": True}),
        (500, []),
    ],
)
def test_when_paddle_fails_the_visitor_gets_a_plain_message(shop, error, caplog):
    shop.subscribed("canceled")
    shop.paddle.error = error
    r = shop.post("/billing/checkout", {"plan": "plus"})
    assert r.status_code == 502 and "payment provider" in r.json()["detail"]
    shop.subscribed(at=START + timedelta(1))
    for path in ("upgrade", "upgrade/preview", "portal"):
        assert shop.post(f"/billing/{path}", {"plan": "pro"}).status_code == 502
    assert "key k" not in caplog.text


def test_an_answer_without_the_expected_field_is_a_failure(shop):
    shop.paddle.error = (200, {"data": {}})
    assert shop.post("/billing/checkout", {"plan": "plus"}).status_code == 502
    shop.subscribed()
    assert shop.post("/billing/upgrade/preview", {"plan": "pro"}).status_code == 502
    assert shop.post("/billing/portal").status_code == 502


def test_an_account_with_a_running_plan_cannot_be_deleted(shop):
    shop.subscribed()
    r = shop.delete("/account", {"password": PASSWORD})
    assert r.status_code == 409 and "Cancel your plan" in r.json()["detail"]
    end = {"action": "cancel", "effective_at": "2027-01-22T00:00:00Z"}
    shop.subscribed(scheduled_change=end, at=START + timedelta(1))  # no further payment is due
    assert shop.delete("/account", {"password": PASSWORD}).status_code == 200


def test_the_webhook_needs_no_session_or_header(shop):
    shop.client.cookies.clear()
    assert shop.deliver(event(user=shop.user_id)).status_code == 200
