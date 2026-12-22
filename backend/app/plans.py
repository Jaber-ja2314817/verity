"""Subscription plans, read from backend/seed/plans.json so limits and prices can change without
touching code. The price here is only what the site shows: the payment provider charges the
price behind the plan's id in PADDLE_PRICE_IDS, so the two must match."""

from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError, model_validator

PLANS_PATH = Path(__file__).resolve().parents[1] / "seed" / "plans.json"
FREE_PLAN = "free"
LIMITS = ("monthly_claims", "daily_checks", "rate_per_minute", "api_keys")


class Plan(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,30}$")
    name: str = Field(min_length=1)
    summary: str = Field(min_length=1, description="Who it is for, in one short sentence")
    price_usd: float = Field(ge=0, description="Per month, before tax")
    monthly_claims: int = Field(ge=1)
    daily_checks: int = Field(ge=1)
    rate_per_minute: int = Field(ge=1)
    api_keys: int = Field(ge=0, description="Active API keys the account may have")


class Plans(BaseModel):
    plans: list[Plan]

    @model_validator(mode="after")
    def check(self) -> "Plans":
        ids = [p.id for p in self.plans]
        if len(set(ids)) != len(ids):
            raise ValueError("plan ids must be unique")
        if not ids or ids[0] != FREE_PLAN or self.plans[0].price_usd != 0:
            raise ValueError(f"the first plan must be '{FREE_PLAN}' with price 0")
        for cheaper, dearer in pairwise(self.plans):
            check_step(cheaper, dearer)
        return self


def check_step(cheaper: Plan, dearer: Plan) -> None:
    """A plan must be worth its price next to the one listed before it."""
    if dearer.price_usd <= cheaper.price_usd:
        raise ValueError(
            f"'{dearer.id}' must cost more than '{cheaper.id}', the plan before it: "
            f"${dearer.price_usd:g} is not more than ${cheaper.price_usd:g}"
        )
    for limit in LIMITS:
        less, more = getattr(dearer, limit), getattr(cheaper, limit)
        if less < more:
            raise ValueError(
                f"'{dearer.id}' costs more than '{cheaper.id}' but its {limit} is lower: "
                f"{less} instead of at least {more}"
            )
    # In whole cents and without dividing, so that two equal prices per claim compare as equal.
    old, new = round(cheaper.price_usd * 100), round(dearer.price_usd * 100)
    if old and new * cheaper.monthly_claims > old * dearer.monthly_claims:
        enough = -(-new * cheaper.monthly_claims // old)  # rounded up
        raise ValueError(
            f"a claim costs more with '{dearer.id}' than with '{cheaper.id}': "
            f"at ${dearer.price_usd:g}, '{dearer.id}' needs at least {enough} monthly_claims "
            f"instead of {dearer.monthly_claims}"
        )


def _reason(error: Any) -> str:
    where = ".".join(map(str, error["loc"]))  # for example plans.2.price_usd; empty for a rule
    text = error["msg"].removeprefix("Value error, ")
    return f"{where}: {text}" if where else text


@lru_cache
def load_plans(path: Path = PLANS_PATH) -> dict[str, Plan]:
    """Plans by id, from the free plan to the dearest. Raises ValueError, with the reason in plain
    words, when the file breaks a rule."""
    try:
        data = Plans.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as e:
        raise ValueError(f"{path.name}: {'; '.join(map(_reason, e.errors()))}") from None
    return {p.id: p for p in data.plans}


def plan_or_free(plan_id: str | None) -> Plan:
    plans = load_plans()
    return plans.get(plan_id or FREE_PLAN) or plans[FREE_PLAN]
