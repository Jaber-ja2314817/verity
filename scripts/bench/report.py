"""From results to the published summary: build it, decide what may be published, print it."""

import json
from pathlib import Path
from typing import Any

from . import ROOT
from .claims import SETS, Claim, label_checks
from .runner import MODES
from .scoring import RULE, Record, mode_metrics, paired, score, wilson

VERSION = 2
MAX_ERROR_SHARE = 0.05  # of the claims of a set: more than this and it is not published
LEGACY_KEYS = ("single", "jury", "n", "claims_total", "date", "models")


# ---------------------------------------------------------------- summary


def set_summary(records: list[Record], claims: list[Claim], header: dict[str, Any]) -> dict:
    """One set: `records` are its scored results, `claims` all of its claims."""
    modes = {m: mode_metrics(records, m) for m in MODES if any(r["mode"] == m for r in records)}
    pairs = {
        "exact": paired(records, "exact"),
        "lenient": paired(records, "correct"),
    }
    return {
        "date": header["date"],
        "models": header["models"],
        "n": max((m["n"] for m in modes.values()), default=0),
        "claims_total": len(claims),
        "labels": label_checks(claims),
        **modes,
        **({"paired": pairs} if pairs["exact"] else {}),
    }


def build_summary(records: list[Record], claims: list[Claim], header: dict[str, Any]) -> dict:
    """The summary of a run. `records` are raw results; the labels of `claims` are applied."""
    by_id = {c["id"]: c for c in claims}
    scored = [score(r, by_id[r["id"]]) for r in records if r["id"] in by_id]
    sets = {}
    for name in dict.fromkeys(c["set"] for c in claims):
        mine = [r for r in scored if r["set"] == name]
        sets[name] = set_summary(mine, [c for c in claims if c["set"] == name], header)
    return {"version": VERSION, "rule": RULE, "sets": sets}


# ---------------------------------------------------------------- publishing


def skip_reason(name: str, summary: dict[str, Any], header: dict[str, Any]) -> str | None:
    """Why this set of this run must not be published, or None. Only a complete run of one of
    our own sets counts, in both modes, on fresh web searches, with next to no errors."""
    if name not in SETS:
        return "not one of the benchmark's own sets"
    if header["search"] != "web":
        return f"it used --search {header['search']}"
    if not header["fresh"]:
        return "it reused cached searches, so cost and time look lower than they are"
    if set(header["modes"]) != set(MODES):
        return "it ran only one mode"
    stats = [summary.get(m, {"n": 0, "errors": 0}) for m in MODES]
    total = summary["claims_total"]
    if any(m["n"] + m["errors"] < total for m in stats):
        return f"not finished: {min(m['n'] for m in stats)} of {total} claims have a result"
    errors = max(m["errors"] for m in stats)
    if errors > total * MAX_ERROR_SHARE:
        return f"{errors} of {total} claims failed with an error"
    return None


def upgrade(old: dict[str, Any]) -> dict[str, Any]:
    """The published file with a "sets" map. The first published result has only the core set
    and none of the newer fields; it is kept as it was."""
    if old.get("sets"):
        return old
    if not (old.get("single") or old.get("jury")):
        return {"sets": {}}
    return {"sets": {"core": {k: old[k] for k in LEGACY_KEYS if k in old}}}


def merge(old: dict[str, Any], run: dict[str, Any], names: list[str]) -> dict[str, Any]:
    """The published file with the named sets of this run put in. Other sets keep their last
    result, each with its own date and models."""
    sets = upgrade(old)["sets"] | {n: run["sets"][n] for n in names}
    ordered = {n: sets[n] for n in SETS if n in sets}
    return {
        "version": VERSION,
        "rule": RULE,
        "headline": list(ordered)[-1],  # the hardest set with a result
        "sets": ordered,
    }


def publish(run: dict[str, Any], names: list[str], results_dir: Path) -> None:
    path = results_dir / "latest.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    merged = merge(old, run, names)
    path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    (results_dir / "latest.md").write_text(render_markdown(merged), encoding="utf-8")


# ---------------------------------------------------------------- text


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{v * 100:.1f}%"


def _with_ci(m: dict[str, Any], accuracy: str, correct: str) -> str:
    """The interval is worked out here, so that the first published result has one too."""
    ci = wilson(m[correct], m["n"]) if accuracy in m else None
    return f"{_pct(m[accuracy])} ({_pct(ci[0])} to {_pct(ci[1])})" if ci else "-"


def _cost(m: dict[str, Any]) -> str:
    """The first published result did not count search."""
    only_models = "avg_cost_usd" in m and "avg_search_cost_usd" not in m
    return _usd(m.get("avg_cost_usd")) + (" (models only)" if only_models else "")


def _usd(v: float | None) -> str:
    return "-" if v is None else f"${v:.4f}"


def _p(p: float) -> str:
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def _table(head: list[str], rows: list[list[Any]]) -> list[str]:
    def line(cells: list[Any]) -> str:
        return "| " + " | ".join(str(c) for c in cells) + " |"

    return [line(head), "|" + "---|" * len(head), *(line(r) for r in rows), ""]


MODE_TITLES = {"single": "Single model", "jury": "Two-model jury"}


def _metric_rows(modes: list[dict[str, Any]]) -> list[list[str]]:
    def row(title: str, cell: Any) -> list[str]:
        return [title, *(cell(m) for m in modes)]

    rows = [
        row("Claims scored", lambda m: str(m["n"])),
        row("Exact accuracy (95% interval)", lambda m: _with_ci(m, "exact_accuracy", "exact")),
        row("Lenient accuracy (95% interval)", lambda m: _with_ci(m, "accuracy", "correct")),
        row("Average of the labels, exact", lambda m: _pct(m.get("macro_accuracy"))),
        row("Left Unverified by mistake", lambda m: _pct(m.get("abstain_rate"))),
        row("Lenient accuracy when answered", lambda m: _pct(m.get("accuracy_when_answered"))),
        row("Cost per claim", _cost),
        row("of which models", lambda m: _usd(m.get("avg_model_cost_usd"))),
        row("of which search", lambda m: _usd(m.get("avg_search_cost_usd"))),
        row("Time per claim", lambda m: f"{m['avg_time_s']:.1f} s" if "avg_time_s" in m else "-"),
        row("Models agreed", lambda m: _pct(m.get("agreement_rate"))),
        row("Extra search round", lambda m: _pct(m.get("debate_rate"))),
        row("Errors (left out)", lambda m: str(m.get("errors", 0))),
    ]  # fmt: skip
    return [r for r in rows if any(cell != "-" for cell in r[1:])]


def _stage_lines(modes: dict[str, dict[str, Any]]) -> list[str]:
    rows = []
    for name, m in modes.items():
        if not (s := m.get("stages")):
            continue
        search, reading, judging, misses = s["search"], s["reading"], s["judging"], s["misses"]
        rows.append([
            MODE_TITLES[name],
            f"{search['page']} page, {search['site']} site only, of {search['n']}",
            f"{reading['right_quote']} of {reading['n']}",
            f"{reading['dropped_quotes']} of {reading['quotes'] + reading['dropped_quotes']}",
            f"{judging['exact']} of {judging['n']}",
            f"{misses['search']} / {misses['reading']} / {misses['judging']}",
        ])  # fmt: skip
    if not rows:
        return []
    head = ["Mode", "Search found the evidence", "Reading found a right quote", "Quotes dropped",
            "Judging right given evidence", "Misses: search / reading / judging"]  # fmt: skip
    lines = _table(head, rows)
    for name, m in modes.items():
        if (g := m.get("gold")) and g["n"]:
            lines.append(
                f"- {MODE_TITLES[name]}, given the evidence page: {g['exact']} of {g['n']} right "
                f"({g['with_search']} with its own search). Misses: {g['misses']['reading']} "
                f"reading, {g['misses']['judging']} judging. "
                f"Pages not loaded: {g['page_not_loaded']}."
            )
    return [*lines, ""]


def _set_lines(name: str, s: dict[str, Any]) -> list[str]:
    modes = {m: s[m] for m in MODES if m in s}
    labels, models = s.get("labels"), s.get("models") or {}
    checked = f"{labels['checked_by_two']} of {labels['total']}" if labels else "none"
    if not labels or labels["checked_by_two"] < labels["total"]:
        checked += " (the others: written by one person with AI help)"
    lines = [
        f"## {name}",
        "",
        f"- Date: {s.get('date', 'unknown')}",
        f"- Claims: {s.get('n', 0)} of {s.get('claims_total', 0)}",
        f"- Labels checked by two people: {checked}",
        f"- Models: fast `{models.get('fast')}`, judge `{models.get('judge')}`",
        "",
    ]
    if not modes:
        return [*lines, "No results.", ""]
    lines += _table(["", *(MODE_TITLES[m] for m in modes)], _metric_rows(list(modes.values())))
    if pairs := s.get("paired"):
        p = pairs["exact"]
        lines += [
            f"On the same {p['n']} claims (exact): only the jury was right on {p['jury_only']}, "
            f"only the single model on {p['single_only']} ({_p(p['p_value'])}, exact McNemar "
            "test).",
            "",
        ]
    lines += _stage_lines(modes)
    if kinds := next((m["by_kind"] for m in modes.values() if "by_kind" in m), None):
        rows = [
            [kind, *(f"{r['exact']} of {r['n']}" if (r := m.get("by_kind", {}).get(kind)) else "-"
                     for m in modes.values())]
            for kind in kinds
        ]  # fmt: skip
        lines += _table(["Kind (exact)", *(MODE_TITLES[m] for m in modes)], rows)
    for mode, m in modes.items():
        if confusion := m.get("confusion"):
            verdicts = list(next(iter(confusion.values())))
            rows = [[label, *(row[v] for v in verdicts)] for label, row in confusion.items()]
            lines += _table([f"{MODE_TITLES[mode]}: label, then verdicts", *verdicts], rows)
    return lines


def render_markdown(summary: dict[str, Any]) -> str:
    lines = ["# Verity benchmark", "", f"Scoring: {summary['rule']}", ""]
    for name, s in summary["sets"].items():
        lines += _set_lines(name, s)
    lines += ["Generated by `scripts/run_eval.py`. Do not edit by hand.", ""]
    return "\n".join(lines)


def shown(path: Path) -> str:
    """A path relative to the repo when it is inside it."""
    path = path.resolve()
    return str(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path)
