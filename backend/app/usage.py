"""Who may run a check, how often, and how many claims it may use.

A check is admitted in one database transaction (Store.admit): the rate limits, the daily caps,
the monthly claims and the new record are all counted together, or not at all. The counts live
in the database, so they are exact however many server instances are running.

Claims are the unit of pricing. Admission reserves as many as the check could need (at most
MAX_CLAIMS); when the check ends, Store.save_check gives back what it did not use. A failed
check, and a claim whose checking failed, cost nothing.
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .apikeys import ApiKey
from .config import Settings
from .plans import Plan

SITE_OWNER = "site"  # everyone who uses the website without signing in

PER_IP_MESSAGE = "You're checking a lot quickly. Please wait {seconds} seconds and try again."
DAILY_CAP_MESSAGE = (
    "Verity has reached today's free limit. Try again tomorrow, or browse the examples."
)
MEMBER_CAP_MESSAGE = "Verity has reached today's limit. It resets at 00:00 UTC."
PLAN_DAILY_MESSAGE = "You've used today's checks for your plan. They reset at 00:00 UTC."
PLAN_CLAIMS_MESSAGE = (
    "You've used all {cap} claims in your plan this month. They reset on the 1st (UTC)."
)
KEY_RATE_MESSAGE = "Rate limit: {limit} checks per minute for this key."
KEY_DAILY_MESSAGE = "This API key has used its daily quota. It resets at 00:00 UTC."
KEY_CLAIMS_MESSAGE = (
    "This API key has used its {cap} claims for this month. They reset on the 1st (UTC)."
)
API_CAP_MESSAGE = "The Verity API has reached its daily capacity. It resets at 00:00 UTC."
CLAIMS_HELD_MESSAGE = (
    "Checks that are still running hold your last claims of this month. Try again when they "
    "have ended."
)
CLAIMS_HELD_RETRY_S = 30
NO_ACCOUNT_MESSAGE = "This account no longer exists."


class Refused(Exception):
    """A limit was reached; nothing was counted. `message` is safe to show."""

    def __init__(self, message: str, retry_after: int, status: int = 429):
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after  # seconds; 0: waiting does not help
        self.status = status

    @property
    def headers(self) -> dict[str, str]:
        return {"Retry-After": str(self.retry_after)} if self.retry_after else {}


class ClaimsHeld(Refused):
    """The month's last claims are reserved by checks that are still running."""


@dataclass(frozen=True)
class RateRule:
    """At most `limit` checks in any `window_s` seconds."""

    bucket: str
    limit: int
    window_s: float
    message: str  # may contain {seconds} and {limit}


@dataclass(frozen=True)
class DailyCap:
    """At most `cap` checks per UTC day."""

    scope: str
    cap: int
    message: str
    status: int = 429


@dataclass(frozen=True)
class Quota:
    """Every limit that applies to one check."""

    owner: str  # whose monthly claims this check uses
    rates: tuple[RateRule, ...]
    caps: tuple[DailyCap, ...]
    monthly_claims: int | None = None  # None: counted, not limited
    claims_message: str = PLAN_CLAIMS_MESSAGE  # may contain {cap}


# ---- periods and scopes ----
def day_of(now: datetime) -> str:
    return now.astimezone(UTC).date().isoformat()


def month_of(now: datetime) -> str:
    return day_of(now)[:7]


def seconds_until_utc_midnight(now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return math.ceil((midnight - now).total_seconds())


def next_month(now: datetime) -> datetime:
    """Midnight UTC on the 1st of the month after `now`."""
    first = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return (first + timedelta(days=32)).replace(day=1)


def seconds_until_next_month(now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    return math.ceil((next_month(now) - now).total_seconds())


USER_PREFIX = "user:"


def user_owner(user_id: str) -> str:
    return f"{USER_PREFIX}{user_id}"


def account_of(owner: str) -> str | None:
    """The account behind an owner, or None for the website and for keys without an account."""
    return owner.removeprefix(USER_PREFIX) if owner.startswith(USER_PREFIX) else None


def key_owner(key: ApiKey) -> str:
    """An account's keys share the account's monthly claims; other keys have their own."""
    return user_owner(key.user_id) if key.user_id else f"key:{key.id}"


def checks_scope(owner: str) -> str:
    return f"checks:{owner}"


def claims_scope(owner: str) -> str:
    return f"claims:{owner}"


def cached_scope(owner: str) -> str:
    """Claims answered from the claim cache, which cost no search."""
    return f"cached:{owner}"


def cost_scope(owner: str) -> str:
    """What the checks cost us, in millionths of a US dollar."""
    return f"cost:{owner}"


# ---- the limits of each kind of caller ----
def site_quota(s: Settings, ip: str) -> Quota:
    return Quota(
        owner=SITE_OWNER,
        rates=(
            RateRule(f"ip:{ip}", s.rate_limit_per_ip, s.rate_limit_window_seconds, PER_IP_MESSAGE),
        ),
        caps=(DailyCap("site", s.daily_check_cap, DAILY_CAP_MESSAGE),),
    )


def account_cap(s: Settings, plan: Plan) -> DailyCap:
    """The ceiling on spending an account counts against, on the website and through its keys.
    Paid plans have their own, so free accounts, which anyone can open, cannot use it up."""
    if plan.price_usd > 0:
        return DailyCap("paid", s.paid_daily_check_cap, MEMBER_CAP_MESSAGE, status=503)
    return DailyCap("members", s.member_daily_check_cap, MEMBER_CAP_MESSAGE, status=503)


def member_quota(s: Settings, user_id: str, plan: Plan) -> Quota:
    owner = user_owner(user_id)
    return Quota(
        owner=owner,
        rates=(RateRule(owner, plan.rate_per_minute, 60, PER_IP_MESSAGE),),
        caps=(
            DailyCap(checks_scope(owner), plan.daily_checks, PLAN_DAILY_MESSAGE),
            account_cap(s, plan),
        ),
        monthly_claims=plan.monthly_claims,
    )


def key_quota(s: Settings, key: ApiKey, plan: Plan | None) -> Quota:
    """`plan` is the account's plan for a key that belongs to an account, else None."""
    owner = key_owner(key)
    if plan is None:
        rate, daily, claims = key.rate_per_minute, key.daily_quota, key.monthly_claims
        messages = KEY_DAILY_MESSAGE, KEY_CLAIMS_MESSAGE
        ceiling = DailyCap("api", s.api_daily_check_cap, API_CAP_MESSAGE, status=503)
    else:
        rate, daily, claims = plan.rate_per_minute, plan.daily_checks, plan.monthly_claims
        messages = PLAN_DAILY_MESSAGE, PLAN_CLAIMS_MESSAGE
        ceiling = account_cap(s, plan)
    return Quota(
        owner=owner,
        rates=(RateRule(owner, rate, 60, KEY_RATE_MESSAGE),),
        caps=(DailyCap(checks_scope(owner), daily, messages[0]), ceiling),
        monthly_claims=claims,
        claims_message=messages[1],
    )
