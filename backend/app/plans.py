"""Subscription plans, read from backend/seed/plans.json so limits and prices can change without
touching code. The price here is only what the site shows: the payment provider charges the
price behind the plan's id in PADDLE_PRICE_IDS, so the two must match."""

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

PLANS_PATH = Path(__file__).resolve().parents[1] / "seed" / "plans.json"
FREE_PLAN = "free"


class Plan(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,30}$")
    name: str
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
        if any(p.price_usd <= 0 for p in self.plans[1:]):
            raise ValueError("only the free plan may have price 0")
        return self


@lru_cache
def load_plans(path: Path = PLANS_PATH) -> dict[str, Plan]:
    """Plans by id, in display order, the free plan first."""
    data = Plans.model_validate(json.loads(path.read_text(encoding="utf-8")))
    return {p.id: p for p in data.plans}


def plan_or_free(plan_id: str | None) -> Plan:
    plans = load_plans()
    return plans.get(plan_id or FREE_PLAN) or plans[FREE_PLAN]
