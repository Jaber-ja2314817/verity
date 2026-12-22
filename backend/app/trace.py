from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

from .schemas import TraceEntry


class Trace:
    """Records what one check used: every model call (tokens, latency, cost) and the search
    credits it spent."""

    def __init__(
        self,
        prices: dict[str, tuple[float, float]] | None = None,
        on_record: Callable[[TraceEntry], None] | None = None,
        *,
        credit_price: float = 0.0,
    ):
        self.prices = prices or {}  # model -> (USD per 1M input tokens, USD per 1M output tokens)
        self.on_record = on_record
        self.credit_price = credit_price  # USD per Tavily credit
        self.entries: list[TraceEntry] = []
        self.search_credits = 0.0
        # "" = this check may reuse any cached result; else only those of this customer.
        self.cache_scope = ""
        self.fresh = False  # True: search again instead of using cached results
        self.degraded = False  # True: a call failed and the check went on with less evidence

    def cost(self, model: str, input_tokens: int | None, output_tokens: int | None) -> float | None:
        if model not in self.prices or input_tokens is None or output_tokens is None:
            return None
        price_in, price_out = self.prices[model]
        return (input_tokens * price_in + output_tokens * price_out) / 1_000_000

    def record(self, *, step: str, model: str, usage: Any, latency_s: float) -> TraceEntry:
        input_tokens = getattr(usage, "prompt_tokens", None)
        output_tokens = getattr(usage, "completion_tokens", None)
        entry = TraceEntry(
            step=step,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_s=round(latency_s, 3),
            cost_usd=self.cost(model, input_tokens, output_tokens),
        )
        self.entries.append(entry)
        if self.on_record:
            self.on_record(entry)
        return entry

    def totals(self) -> dict:
        """`cost_usd` is the full cost: models plus search. Checks stored before search was
        counted have no `search_cost_usd`; their `cost_usd` is the models only."""
        models = sum(e.cost_usd or 0.0 for e in self.entries)
        search = self.search_credits * self.credit_price
        return {
            "model_calls": len(self.entries),
            "input_tokens": sum(e.input_tokens or 0 for e in self.entries),
            "output_tokens": sum(e.output_tokens or 0 for e in self.entries),
            "search_credits": round(self.search_credits, 2),
            "model_cost_usd": round(models, 6),
            "search_cost_usd": round(search, 6),
            "cost_usd": round(models + search, 6),
        }


# The trace of the check being run. Search clients are shared by all checks, so they find the
# right one here; the tasks a check starts inherit it.
_current: ContextVar[Trace | None] = ContextVar("verity_trace", default=None)


def use_trace(trace: Trace) -> None:
    """Make this the current task's trace (and that of every task it starts from now on)."""
    _current.set(trace)


def cache_scope() -> str:
    trace = _current.get()
    return trace.cache_scope if trace else ""


def may_use_cache() -> bool:
    trace = _current.get()
    return trace is None or not trace.fresh


def mark_degraded() -> None:
    """Called where the pipeline goes on after a failed call. The result still counts for this
    check, but is not kept for the next one."""
    if (trace := _current.get()) is not None:
        trace.degraded = True


def is_degraded() -> bool:
    trace = _current.get()
    return trace is not None and trace.degraded


def count_search_credits(credits: float) -> None:
    """Called by a search client after each paid request that succeeded."""
    if (trace := _current.get()) is not None:
        trace.search_credits += credits
