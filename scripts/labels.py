"""Two people label the benchmark claims, each on their own. This makes their page, compares
their answers and writes the final labels.

Usage (from the repo root; needs only Python 3.12, no keys):
  python scripts/labels.py make                       # writes eval/labeling/label.html
  python scripts/labels.py compare A.json B.json      # agreement.md and disputes.json
  python scripts/labels.py apply A.json B.json [--decisions eval/labeling/disputes.json]

Steps for the people: eval/labeling/README.md. The page holds only the text of the claims, in an
order that says nothing: no labels, ids, set names, kinds, links or notes of ours.

When both people give the same label, that is the label. When they differ, or one is not sure,
a third person writes a "decision" in disputes.json. `apply` refuses while one is missing.
"""

import argparse
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bench import EVAL_DIR
from bench.claims import (
    AFTER_DISPUTE,
    LABELS,
    SETS,
    TWO_AGREE,
    Claim,
    fingerprint,
    load_sets,
    read_jsonl,
    write_jsonl,
)

TEMPLATE = Path(__file__).with_name("label_page.html")
OUT_DIR = EVAL_DIR / "labeling"
UNSURE = "UNSURE"
Answers = dict[str, dict[str, str]]  # claim key -> {"label", "link", "note", "at"}


class LabelError(Exception):
    """A problem the person at the keyboard can fix; the message says how."""


# ---------------------------------------------------------------- make


def claim_key(claim: Claim) -> str:
    """Names a claim in the page. Our ids would not do: c01 to c20 are TRUE, c21 to c40 FALSE."""
    return hashlib.sha256(claim["claim"].encode()).hexdigest()[:12]


def claims_version(claims: list[Claim]) -> str:
    return fingerprint(claims, "claim")


def make_page(claims: list[Claim]) -> str:
    texts = {claim_key(c): c["claim"] for c in claims}
    if len(texts) != len(claims):
        raise LabelError("Two claims have the same text. Remove one of them first.")
    data = {
        "version": claims_version(claims),
        # Sorted by hash, which mixes the sets and labels; the page then shuffles per person.
        "claims": [{"key": k, "text": texts[k]} for k in sorted(texts)],
    }
    # "<" escaped, so no claim text can end the script element it is stored in.
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", blob)


# ---------------------------------------------------------------- reading the two files


def load_answers(path: Path, claims: list[Claim]) -> tuple[str, Answers]:
    """Name and answers of one person. Refuses files that are not complete."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise LabelError(f"Cannot read {path.name}: {e}") from e
    name = data.get("name") if isinstance(data, dict) else None
    answers = data.get("answers") if isinstance(data, dict) else None
    if not isinstance(name, str) or not name.strip() or not isinstance(answers, dict):
        raise LabelError(f"{path.name} is not a file exported from the labeling page.")
    if data.get("version") != claims_version(claims):
        raise LabelError(
            f"{path.name} was made for other claims than those in eval/ now. The claims must "
            "not change while people label. Go back to those claims or label again."
        )
    for key, a in answers.items():
        if not isinstance(a, dict) or a.get("label") not in (*LABELS, UNSURE):
            raise LabelError(f"{path.name} has an answer that is not a label: {key}")
    missing = {claim_key(c) for c in claims} - answers.keys()
    if missing:
        raise LabelError(f"{path.name} is not complete: {len(missing)} claims have no answer.")
    return " ".join(name.split()).casefold(), answers


def load_pair(a: Path, b: Path, claims: list[Claim]) -> tuple[Answers, Answers]:
    (name_a, answers_a), (name_b, answers_b) = load_answers(a, claims), load_answers(b, claims)
    if name_a == name_b:
        raise LabelError("Both files have the same name. Two different people must label.")
    if answers_a == answers_b:
        raise LabelError("Both files hold the very same answers. Two different people must label.")
    return answers_a, answers_b


# ---------------------------------------------------------------- compare


def cohens_kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Agreement beyond chance: 1 is perfect, 0 is what chance alone gives. None when it is not
    defined: no pairs, or both people used one and the same label for everything."""
    n = len(pairs)
    if n == 0:
        return None
    observed = sum(a == b for a, b in pairs) / n
    count_a, count_b = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    # In whole numbers, so that "always the same label" is recognised exactly.
    chance = sum(count_a[label] * count_b[label] for label in count_a)
    if chance == n * n:
        return None
    expected = chance / (n * n)
    return round((observed - expected) / (1 - expected), 3)


Row = dict[str, Any]  # one claim: id, set, kind, claim, current label, "a", "b" (answers)


def make_rows(claims: list[Claim], a: Answers, b: Answers) -> list[Row]:
    keep = ("id", "set", "kind", "claim", "evidence_url", "evidence_note")
    return [
        {k: c.get(k, "") for k in keep}
        | {"current": c["label"], "a": a[claim_key(c)], "b": b[claim_key(c)]}
        for c in claims
    ]


def agreed_label(row: Row) -> str | None:
    """The label both people gave, or None when they differ or were not sure."""
    label = row["a"]["label"]
    return label if label == row["b"]["label"] and label != UNSURE else None


def _agreement(title: str, rows: list[Row]) -> str:
    same = sum(agreed_label(r) is not None for r in rows)
    sure = [(r["a"]["label"], r["b"]["label"]) for r in rows]
    kappa = cohens_kappa([p for p in sure if UNSURE not in p])
    shown = "not defined" if kappa is None else f"{kappa:.2f}"
    return f"| {title} | {len(rows)} | {same} | {same / len(rows):.0%} | {shown} |"


def _groups(rows: list[Row], key: Callable[[Row], str]) -> list[tuple[str, list[Row]]]:
    names = dict.fromkeys(key(r) for r in rows)
    return [(n, [r for r in rows if key(r) == n]) for n in names]


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def agreement_report(rows: list[Row]) -> str:
    """Markdown. The people are A and B: their names stay out of the repo."""
    head = ["| | Claims | Same label | Share | Cohen's kappa |", "|---|---|---|---|---|"]
    unsure = {p: sum(r[p]["label"] == UNSURE for r in rows) for p in ("a", "b")}
    differ = [r for r in rows if agreed_label(r) is None]
    outvoted = [r for r in rows if (label := agreed_label(r)) and label != r["current"]]
    lines = [
        "# Agreement between the two people",
        "",
        *head,
        _agreement("All", rows),
        *(_agreement(name, group) for name, group in _groups(rows, lambda r: r["set"])),
        "",
        *head,
        *(_agreement(name, group) for name, group in _groups(rows, lambda r: r["kind"])),
        "",
        "Kappa is agreement beyond chance: 1 is perfect, 0 is chance. It leaves out claims where "
        f"a person was not sure (A: {unsure['a']}, B: {unsure['b']}); these count as not the "
        "same label.",
        "",
        f"## The two people differ: {len(differ)}",
        "",
        "A third person decides these in disputes.json.",
        "",
        "| Claim | Text | A | B | Label now |",
        "|---|---|---|---|---|",
        *(f"| {r['id']} | {_cell(r['claim'])} | {r['a']['label']} | {r['b']['label']} "
          f"| {r['current']} |" for r in differ),
        "",
        f"## Both give another label than the one we have: {len(outvoted)}",
        "",
        "Their label replaces ours, unless a third person decides otherwise in disputes.json.",
        "",
        "| Claim | Text | A and B | Label now |",
        "|---|---|---|---|",
        *(f"| {r['id']} | {_cell(r['claim'])} | {agreed_label(r)} | {r['current']} |"
          for r in outvoted),
        "",
    ]  # fmt: skip
    return "\n".join(lines)


def make_disputes(rows: list[Row], old: dict[str, Any] | None = None) -> list[Row]:
    """The claims a third person must decide ("decision" is null), and those where both people
    outvote our label (their label is filled in). Decisions already made on the same two answers
    are kept."""

    def labels(r: Row) -> tuple[str, str, str]:
        return r["id"], r["a"]["label"], r["b"]["label"]

    made = {labels(r): r.get("decision") for r in (old or {}).get("claims", [])}
    disputes = []
    for r in rows:
        both = agreed_label(r)
        if both == r["current"]:
            continue
        why = "both people differ from our label" if both else "the two people differ"
        disputes.append({**r, "why": why, "decision": made.get(labels(r)) or both})
    return disputes


# ---------------------------------------------------------------- apply


def load_decisions(path: Path | None, version: str) -> dict[str, dict[str, Any]]:
    """Claim id -> entry of the disputes file."""
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        entries = {
            r["id"]: {"answers": (r["a"]["label"], r["b"]["label"]), "decision": r["decision"]}
            for r in data["claims"]
        }
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise LabelError(f"Cannot read the decisions in {path.name}: {e}") from e
    if data.get("version") != version:
        raise LabelError(f"{path.name} is about other claims. Run compare again.")
    return entries


def final_labels(rows: list[Row], decisions: dict[str, dict]) -> dict[str, tuple[str, str]]:
    """Claim id -> (label, label_status). Refuses while a dispute has no valid decision."""
    final, open_ids = {}, []
    for r in rows:
        both, entry = agreed_label(r), decisions.get(r["id"], {})
        decision = entry.get("decision")
        if entry and entry["answers"] != (r["a"]["label"], r["b"]["label"]):
            raise LabelError("The disputes file is about other answers. Run compare again.")
        if decision is not None and decision not in LABELS:
            raise LabelError(f'{r["id"]}: "decision" must be one of {", ".join(LABELS)}')
        if both and decision in (None, both):
            final[r["id"]] = (both, TWO_AGREE)
        elif decision:
            final[r["id"]] = (decision, AFTER_DISPUTE)
        else:
            open_ids.append(r["id"])
    if open_ids:
        raise LabelError(
            f"{len(open_ids)} claims still need a third person: {', '.join(open_ids)}.\n"
            'Fill in "decision" for each in disputes.json and pass it with --decisions.'
        )
    return final


def relabel(item: dict, label: str, status: str) -> dict:
    """A line of a claim file with its final label. If the label changes, the first one stays
    on record."""
    changed = {} if item["label"] == label else {"previous_label": item["label"]}
    return changed | item | {"label": label, "label_status": status}


# ---------------------------------------------------------------- command


def cmd_make(args: argparse.Namespace, claims: list[Claim]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / "label.html"
    path.write_text(make_page(claims), encoding="utf-8")
    print(f"Wrote {path} with {len(claims)} claims.\nSend this one file to both people. Do not "
          "change the claims until both are done.")  # fmt: skip


def cmd_compare(args: argparse.Namespace, claims: list[Claim]) -> None:
    rows = make_rows(claims, *load_pair(args.a, args.b, claims))
    report = agreement_report(rows)
    path = OUT_DIR / "disputes.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    disputes = make_disputes(rows, old)
    data = {"version": claims_version(claims), "claims": disputes}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "agreement.md").write_text(report, encoding="utf-8")
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    todo = sum(d["decision"] is None for d in disputes)
    print(f"{report}\nWrote agreement.md and disputes.json in {OUT_DIR}.")
    print(f"{todo} claims need a decision by a third person in disputes.json.")


def cmd_apply(args: argparse.Namespace, claims: list[Claim]) -> None:
    rows = make_rows(claims, *load_pair(args.a, args.b, claims))
    final = final_labels(rows, load_decisions(args.decisions, claims_version(claims)))
    for path in SETS.values():
        items = read_jsonl(path)
        write_jsonl(path, [relabel(item, *final[item["id"]]) for item in items])
    statuses = Counter(status for _, status in final.values())
    print(f"{len(final)} claims: " + ", ".join(f"{n} {s}" for s, n in statuses.items()))
    changed = [r for r in rows if final[r["id"]][0] != r["current"]]
    print(f"{len(changed)} labels changed.")
    for r in changed:
        print(f"  {r['id']} {r['current']} -> {final[r['id']][0]}  {r['claim']}")
    if changed:
        print("Check the evidence link and note of these claims: they were chosen for the old "
              "label.")  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = p.add_subparsers(required=True)
    commands.add_parser("make", help="write the labeling page").set_defaults(run=cmd_make)
    for name, run in (("compare", cmd_compare), ("apply", cmd_apply)):
        c = commands.add_parser(name)
        c.add_argument("a", type=Path, help="labels file of the first person")
        c.add_argument("b", type=Path, help="labels file of the second person")
        c.set_defaults(run=run)
        if name == "apply":
            c.add_argument("--decisions", type=Path, help="disputes.json with the decisions")
    args = p.parse_args(argv)
    try:
        args.run(args, load_sets(SETS))
    except (LabelError, ValueError) as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
