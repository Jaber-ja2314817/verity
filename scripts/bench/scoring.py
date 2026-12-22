"""How the benchmark scores a verdict. Pure functions, no model calls.

A run stores only what happened (the verdict, the sources, the quotes, the cost). Labels are
applied here, afterwards, so a corrected label changes the score without a new run.

Two scores:
- exact: the verdict must be the label.
- lenient: as exact, but MISLEADING also counts for a claim labelled FALSE. This is the rule of
  the first published result, kept so that old and new numbers can be compared.

The other direction does not count in either score. FALSE for a MISLEADING claim denies the part
that is true, and the verdict prompt keeps FALSE for claims the evidence contradicts.

UNVERIFIED is the right answer for a claim labelled UNVERIFIED. It is an abstention only when
the claim has another label.
"""

import math
from collections import Counter
from collections.abc import Iterable
from typing import Any
from urllib.parse import unquote

from app.search import _host, _site, normalize_url

from .claims import LABELS, Claim

Record = dict[str, Any]

RULE = (
    "Exact: the verdict must be the label. Lenient: MISLEADING also counts as correct for a "
    "claim labeled FALSE (the rule of the first published result). FALSE for a MISLEADING claim "
    "is wrong in both. UNVERIFIED is correct for a claim labeled UNVERIFIED and an abstention, "
    "counted as wrong, for any other claim."
)
STAGES = ("search", "reading", "judging")
# Stances of a verified quote that can lead to each label.
POINTS_TO = {
    "TRUE": frozenset({"supports"}),
    "FALSE": frozenset({"refutes", "mixed"}),
    "MISLEADING": frozenset({"refutes", "mixed"}),
}
Z95 = 1.959964


# ---------------------------------------------------------------- one verdict


def is_exact(expected: str, predicted: str | None) -> bool:
    return predicted == expected


def is_correct(expected: str, predicted: str | None) -> bool:
    """The lenient score."""
    return predicted == expected or (expected == "FALSE" and predicted == "MISLEADING")


def _page(url: str) -> str:
    """Same page, same text: ignores %-encoding and Wikipedia's mobile host."""
    return unquote(normalize_url(url)).replace(".m.wikipedia.org/", ".wikipedia.org/")


def gold_match(urls: Iterable[str], gold_url: str) -> str:
    """Whether the sources include the evidence "page", only another page of its "site", or
    "none" of these."""
    urls = list(urls)
    if _page(gold_url) in {_page(u) for u in urls}:
        return "page"
    return "site" if _site(_host(gold_url)) in {_site(_host(u)) for u in urls} else "none"


def _points_right(evidence: list[dict], expected: str, *, verified: bool) -> bool:
    return any(e["stance"] in POINTS_TO[expected] and e["verified"] == verified for e in evidence)


def failed_stage(record: Record, expected: str, gold: str) -> str | None:
    """The one stage a wrong verdict (exact score) is put down to, or None if it was right.

    1. UNVERIFIED claims have no page to find, so any other verdict is a judging mistake: it
       said more than the evidence can.
    2. A verified quote pointed to the label, but the verdict was different: judging.
    3. No such quote, but the evidence page was among the sources, or a quote that pointed to
       the label was dropped because it is not on its page: reading.
    4. Otherwise: search. No source gave the reading step something to work with, as far as
       the benchmark can tell.
    """
    if is_exact(expected, record["predicted"]):
        return None
    if expected == "UNVERIFIED":
        return "judging"
    if _points_right(record["evidence"], expected, verified=True):
        return "judging"
    if gold == "page" or _points_right(record["evidence"], expected, verified=False):
        return "reading"
    return "search"


def score(record: Record, claim: Claim) -> Record:
    """The record with its claim's label applied."""
    base = record | {
        "set": claim["set"],
        "kind": claim["kind"],
        "claim": claim["claim"],
        "expected": claim["label"],
    }
    if record.get("error") or record.get("skipped"):
        return base
    expected, evidence = claim["label"], record["evidence"]
    gold = "page" if record["run"] == "gold" else "none"
    if record["run"] == "search" and claim.get("evidence_url"):
        gold = gold_match([e["url"] for e in evidence], claim["evidence_url"])
    return base | {
        "exact": is_exact(expected, record["predicted"]),
        "correct": is_correct(expected, record["predicted"]),
        "gold_source": gold,
        "right_quote": expected in POINTS_TO and _points_right(evidence, expected, verified=True),
        "failed_stage": failed_stage(record, expected, gold),
    }


# ---------------------------------------------------------------- statistics


def ratio(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


def wilson(k: int, n: int) -> list[float] | None:
    """95% confidence interval (Wilson score) for k correct out of n."""
    if n == 0:
        return None
    p, z2 = k / n, Z95**2
    centre = p + z2 / (2 * n)
    margin = Z95 * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    low, high = ((centre - margin) / (1 + z2 / n), (centre + margin) / (1 + z2 / n))
    return [round(max(0.0, low), 4), round(min(1.0, high), 4)]


def mcnemar(a_only: int, b_only: int) -> float:
    """Exact two-sided McNemar test: how likely a split at least this uneven is if both are
    equally good, given the claims that only one of them got right."""
    n = a_only + b_only
    tail = sum(math.comb(n, i) for i in range(min(a_only, b_only) + 1)) / 2**n
    return round(min(1.0, 2 * tail), 4)


def _avg(records: list[Record], key: str) -> float | None:
    """None when no record knows the value: never invent a number."""
    values = [r[key] for r in records if r.get(key) is not None]
    return round(sum(values) / len(values), 6) if values else None


# ---------------------------------------------------------------- one mode


def _by_label(records: list[Record]) -> dict[str, dict]:
    return {
        label: {"n": len(mine), "exact": sum(r["exact"] for r in mine)}
        for label in LABELS
        if (mine := [r for r in records if r["expected"] == label])
    }


def _by_kind(records: list[Record]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in records:
        row = out.setdefault(r["kind"], {"n": 0, "exact": 0, "correct": 0})
        row["n"] += 1
        row["exact"] += r["exact"]
        row["correct"] += r["correct"]
    return dict(sorted(out.items()))


def _confusion(records: list[Record]) -> dict[str, dict[str, int]]:
    """label -> verdict -> count, for the labels that occur."""
    counts = Counter((r["expected"], r["predicted"]) for r in records)
    present = [label for label in LABELS if any(r["expected"] == label for r in records)]
    return {e: {p: counts[e, p] for p in LABELS} for e in present}


def _scores(ok: list[Record]) -> dict[str, Any]:
    n, exact = len(ok), sum(r["exact"] for r in ok)
    return {
        "n": n,
        "exact": exact,
        "exact_accuracy": ratio(exact, n),
        "exact_ci95": wilson(exact, n),
    }


def _misses(ok: list[Record], stages: Iterable[str]) -> dict[str, int]:
    counts = Counter(r["failed_stage"] for r in ok)
    return {stage: counts[stage] for stage in stages}


def stage_metrics(ok: list[Record]) -> dict[str, Any]:
    """What each stage did on its own, and the stage every miss is put down to."""
    findable = [r for r in ok if r["expected"] != "UNVERIFIED"]
    had_evidence = [r for r in ok if r["expected"] == "UNVERIFIED" or r["right_quote"]]
    found = Counter(r["gold_source"] for r in findable)
    quotes = [e for r in ok for e in r["evidence"] if e["stance"] != "irrelevant"]
    return {
        "search": {
            "n": len(findable),
            "page": found["page"],
            "site": found["site"],
            "none": found["none"],
            "no_sources": sum(1 for r in ok if not r["evidence"]),
        },
        "reading": {
            "n": sum(1 for r in findable if r["evidence"]),
            "right_quote": sum(r["right_quote"] for r in findable),
            "quotes": sum(e["verified"] for e in quotes),
            "dropped_quotes": sum(not e["verified"] for e in quotes),
        },
        "judging": {"n": len(had_evidence), "exact": sum(r["exact"] for r in had_evidence)},
        "misses": _misses(ok, STAGES),
    }


def gold_metrics(gold: list[Record], search: list[Record]) -> dict[str, Any] | None:
    """The run that is handed the evidence page instead of search results, next to the normal
    run on the same claims."""
    ok = [r for r in gold if not r.get("error") and not r.get("skipped")]
    if not gold:
        return None
    ids = {r["id"] for r in ok}
    same = [r for r in search if r["id"] in ids]
    both = {r["id"] for r in same}
    ok = [r for r in ok if r["id"] in both]
    return {
        **_scores(ok),
        "with_search": sum(r["exact"] for r in same),
        "page_not_loaded": sum(1 for r in gold if r.get("skipped")),
        "errors": sum(1 for r in gold if r.get("error")),
        "misses": _misses(ok, ("reading", "judging")),
    }


def mode_metrics(records: list[Record], mode: str) -> dict[str, Any]:
    """Metrics of one mode on one set. Records with an error are left out and counted."""
    mine = [r for r in records if r["mode"] == mode and r["run"] == "search"]
    ok = [r for r in mine if not r.get("error")]
    n = len(ok)
    correct = sum(r["correct"] for r in ok)
    decided = [r for r in ok if r["predicted"] != "UNVERIFIED"]
    decidable = [r for r in ok if r["expected"] != "UNVERIFIED"]
    abstained = sum(1 for r in decidable if r["predicted"] == "UNVERIFIED")
    by_label = _by_label(ok)
    recalls = [row["exact"] / row["n"] for row in by_label.values()]
    m: dict[str, Any] = {
        **_scores(ok),
        "errors": len(mine) - n,
        "correct": correct,
        "accuracy": ratio(correct, n),
        "ci95": wilson(correct, n),
        "macro_accuracy": ratio(sum(recalls), len(recalls)),
        "abstained": abstained,
        "abstain_rate": ratio(abstained, len(decidable)),
        "accuracy_when_answered": ratio(sum(r["correct"] for r in decided), len(decided)),
        "avg_model_cost_usd": _avg(ok, "model_cost_usd"),
        "avg_search_cost_usd": _avg(ok, "search_cost_usd"),
        "avg_cost_usd": _avg(ok, "cost_usd"),
        "avg_search_credits": _avg(ok, "search_credits"),
        "avg_time_s": _avg(ok, "duration_s"),
    }
    if mode == "jury":
        m["agreement_rate"] = ratio(sum(1 for r in ok if r.get("agreed")), n)
        m["debate_rate"] = ratio(sum(1 for r in ok if r.get("debated")), n)
    if ok:
        m |= {
            "by_label": by_label,
            "by_kind": _by_kind(ok),
            "confusion": _confusion(ok),
            "stages": stage_metrics(ok),
        }
    gold = [r for r in records if r["mode"] == mode and r["run"] == "gold"]
    m["gold"] = gold_metrics(gold, ok)
    return {k: v for k, v in m.items() if v is not None}


# ---------------------------------------------------------------- single model against jury


def paired(records: list[Record], key: str = "exact") -> dict[str, Any] | None:
    """Both modes on the claims both finished: which claims only one of them got right."""
    right: dict[str, dict[str, bool]] = {"single": {}, "jury": {}}
    for r in records:
        if r["run"] == "search" and not r.get("error") and r["mode"] in right:
            right[r["mode"]][r["id"]] = r[key]
    ids = right["single"].keys() & right["jury"].keys()
    if not ids:
        return None
    pairs = Counter((right["single"][i], right["jury"][i]) for i in ids)
    single_only, jury_only = pairs[True, False], pairs[False, True]
    return {
        "n": len(ids),
        "both": pairs[True, True],
        "neither": pairs[False, False],
        "single_only": single_only,
        "jury_only": jury_only,
        "p_value": mcnemar(single_only, jury_only),
    }
