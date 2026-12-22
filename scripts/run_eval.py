"""Benchmark: single model against the two-model jury on the labeled claims in eval/.

Usage (from the repo root), with NEBIUS_API_KEY and TAVILY_API_KEY in .env:
  .venv/bin/python scripts/run_eval.py --set tough
  .venv/bin/python scripts/run_eval.py --set all --dry-run    # only show what it would use

What is measured and how it is scored: docs/BENCHMARK.md. In short, each claim is searched and
read once, then judged by the fast model alone and by the jury. With --stages (the default) each
claim is also judged from the page known to settle it, without search.

Results go to eval/results/run_<time>_<sets>.jsonl as they come in, and to a .json file with the
summary at the end. A set is published (eval/results/latest.json, shown by the app, and
latest.md) only when a run finished all of its claims in both modes, on fresh web searches, with
at most 5% errors. The other published sets stay as they are.

Never edit results by hand. Report whatever the numbers are.
"""

import argparse
import asyncio
import json
import shlex
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bench import EVAL_DIR, ROOT, runfile
from bench.claims import SETS, Claim, label_checks, load_sets
from bench.report import build_summary, publish, render_markdown, shown, skip_reason
from bench.runner import MODES, Unit, estimate_credits, make_deps, pending_units, run_all
from bench.scoring import score
from dotenv import load_dotenv

from app.config import Settings, startup_problems

RESULTS_DIR = EVAL_DIR / "results"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument(
        "--set",
        action="append",
        choices=[*SETS, "all"],
        dest="sets",
        help="claim set to run; may be given several times (default: core)",
    )
    p.add_argument(
        "--claims",
        action="append",
        type=Path,
        default=[],
        help="another claims file; may be given several times; never published",
    )
    p.add_argument("--limit", type=int, help="only the first N claims of each set")
    p.add_argument("--modes", default=",".join(MODES))
    p.add_argument(
        "--stages",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="also judge each claim from its evidence page, without search",
    )
    p.add_argument("--search", choices=("web", "auto", "news"), default="web")
    p.add_argument(
        "--reuse-searches",
        action="store_true",
        help="use searches of the last hours again to save credits; never published",
    )
    p.add_argument("--concurrency", type=int, default=2)
    p.add_argument("--resume", type=Path, help="run_*.jsonl file to continue")
    p.add_argument("--dry-run", action="store_true", help="show the plan and stop")
    args = p.parse_args(argv)
    args.modes = list(dict.fromkeys(m.strip() for m in args.modes.split(",") if m.strip()))
    return args


def arg_problems(args: argparse.Namespace) -> list[str]:
    problems = []
    if args.limit is not None and args.limit < 1:
        problems.append("--limit must be at least 1")
    if args.concurrency < 1:
        problems.append("--concurrency must be at least 1")
    if not args.modes or any(m not in MODES for m in args.modes):
        problems.append(f"--modes must be a comma list of: {', '.join(MODES)}")
    if args.resume is not None and not args.resume.exists():
        problems.append(f"--resume file not found: {args.resume}")
    problems += [f"Claims file not found: {p}" for p in args.claims if not p.exists()]
    return problems


def chosen_sets(args: argparse.Namespace) -> dict[str, Path]:
    """Name -> file. A --claims file that is one of our sets is that set."""
    names = args.sets or ([] if args.claims else ["core"])
    chosen = {n: path for n, path in SETS.items() if n in names or "all" in names}
    known = {path.resolve(): n for n, path in SETS.items()}
    return chosen | {known.get(p.resolve(), shown(p)): p for p in args.claims}


def first_of_each(claims: list[Claim], limit: int | None) -> list[Claim]:
    if limit is None:
        return claims
    seen: dict[str, int] = {}
    kept = []
    for c in claims:
        seen[c["set"]] = seen.get(c["set"], 0) + 1
        if seen[c["set"]] <= limit:
            kept.append(c)
    return kept


def describe_plan(
    units: list[Unit], claims: list[Claim], modes: list[str], settings: Settings, search: str
) -> str:
    """What is about to run and what it can cost in search credits."""
    low, high = estimate_credits(units, modes, settings)
    price = settings.price_tavily_credit
    n = {run: sum(1 for _, r in units if r == run) for run in ("search", "gold")}
    labels = label_checks(claims)
    lines = [
        f"{n['search']} claims to check with search, {n['gold']} from their evidence page, "
        f"modes: {', '.join(modes)}.",
        f"Tavily: about {low:g} to {high:g} credits (${low * price:.2f} to ${high * price:.2f} "
        f"at ${price:g} per credit). Model calls are paid on top.",
        f"Labels checked by two people: {labels['checked_by_two']} of {labels['total']}.",
    ]
    if search != "web":
        lines.append("News searches can add to this.")
    return "\n".join(lines)


def spent(records: list[dict[str, Any]], price_credit: float) -> str:
    """The whole bill of a run file, failed attempts included."""
    credits = sum(r.get("billed_credits", 0) for r in records)
    models = sum(r.get("billed_model_usd", 0) for r in records)
    return (
        f"Spent in this run file: {credits:g} Tavily credits (${credits * price_credit:.2f}) and "
        f"${models:.4f} of model calls."
    )


def print_result(record: dict[str, Any], claim: Claim) -> None:
    r = score(record, claim)
    if r.get("error"):
        mark = f"ERROR {r['error'][:100]}"
    elif r.get("skipped"):
        mark = f"left out: {r['skipped']}"
    else:
        mark = "ok" if r["exact"] else f"MISS ({r['failed_stage']})"
    got = r["predicted"] or "-"
    print(f"  {r['id']} {r['run']:6} {r['mode']:6} {r['expected']:10} got {got:10} {mark}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if problems := arg_problems(args):
        print("\n".join(problems))
        return 1
    try:
        claims = load_sets(chosen_sets(args))
    except (OSError, ValueError) as e:
        print(f"Cannot read the claims: {e}")
        return 1

    load_dotenv(ROOT / ".env")
    settings = Settings()
    header = runfile.make_header(
        settings, claims, modes=args.modes, stages=args.stages, search=args.search,
        fresh=not args.reuse_searches, date=datetime.now(UTC).date().isoformat(),
    )  # fmt: skip
    records: list[dict[str, Any]] = []
    differs: list[str] = []
    if args.resume:
        try:
            old, records = runfile.load(args.resume)
        except ValueError as e:
            print(f"Cannot continue this run: {e}")
            return 1
        differs = runfile.differences(old, header)
        header = old
    units = pending_units(
        first_of_each(claims, args.limit), args.modes, args.stages, runfile.latest_results(records)
    )
    # A finished run may be scored again later (labels can change), whatever .env says by then.
    if runfile.WHAT["claims"] in differs or (units and differs):
        print(f"Cannot continue this run. Changed since it started: {', '.join(differs)}.\n"
              "Mixed results would mean nothing. Start a new run.")  # fmt: skip
        return 1

    print(describe_plan(units, claims, args.modes, settings, args.search))
    if args.dry_run:
        return 0
    if units:
        problems = startup_problems(settings)
        if args.search != "web" and not settings.news_provider:
            problems.append(f"--search {args.search} needs NEWS_PROVIDER in .env")
        if problems:
            print("Cannot run the benchmark:\n  " + "\n  ".join(problems))
            return 1

    command = list(sys.argv[1:] if argv is None else argv)
    run_file = args.resume
    if run_file is None:
        names = "-".join(Path(s).stem for s in dict.fromkeys(c["set"] for c in claims))
        run_file = RESULTS_DIR / f"run_{datetime.now(UTC):%Y%m%d-%H%M%S}_{names}.jsonl"
        runfile.start(run_file, header)
        command += ["--resume", shown(run_file)]
    again = f"To continue: .venv/bin/python scripts/run_eval.py {shlex.join(command)}"
    by_id = {c["id"]: c for c in claims}

    def save(r: dict[str, Any]) -> None:
        runfile.append(run_file, r)
        records.append(r)
        print_result(r, by_id[r["id"]])

    if units:
        print(f"Writing to {shown(run_file)}")
        try:
            asyncio.run(
                run_all(units, args.modes, make_deps(settings), concurrency=args.concurrency,
                        on_record=save, search=args.search, fresh=not args.reuse_searches)
            )  # fmt: skip
        except KeyboardInterrupt:
            print(f"\nStopped.\n{again}")
            return 130

    results = runfile.latest_results(records)
    summary = build_summary(results, claims, header)
    full = {**summary, "header": header, "records": results}
    out_file = run_file.with_suffix(".json")
    out_file.write_text(json.dumps(full, indent=2) + "\n", encoding="utf-8")
    print("\n" + render_markdown(summary))
    finish(summary, header, records, settings.price_tavily_credit)
    print(f"Results: {shown(out_file)}")
    left = pending_units(first_of_each(claims, args.limit), args.modes, args.stages, results)
    if left:
        print(f"{len(left)} parts of the run failed or did not start.\n{again}")
    return 0


def finish(
    summary: dict[str, Any], header: dict[str, Any], records: list[dict], price: float
) -> None:
    """Publish the sets that may be published and say what happened to each."""
    print(spent(records, price))
    # An evidence page run cannot search: what it asked for cost no credit and was not cached.
    searched = [r for r in records if r["run"] == "search"]
    searches = sum(r.get("searches", 0) for r in searched)
    if cached := sum(r.get("searches_cached", 0) for r in searched):
        print(f"{cached} of {searches} searches came from the cache: cost and time look too low.")
    ready = []
    for name, s in summary["sets"].items():
        if reason := skip_reason(name, s, header):
            print(f"Not published: {name} ({reason}).")
        else:
            ready.append(name)
    if ready:
        publish(summary, ready, RESULTS_DIR)
        print(f"Published {', '.join(ready)} in eval/results/latest.json and latest.md. Commit "
              "both files to show them on the site.")  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
