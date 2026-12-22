"""The claim sets in eval/: where they are, how they are read, and who checked their labels.
Standard library only, so the labelling tool runs with any Python 3.12."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from . import EVAL_DIR

# From easy to hard: the last set with a result is the headline on the Benchmark page.
SETS: dict[str, Path] = {
    "core": EVAL_DIR / "claims.jsonl",
    "hard": EVAL_DIR / "claims_hard.jsonl",
    "tough": EVAL_DIR / "claims_tough.jsonl",
}
LABELS = ("TRUE", "FALSE", "MISLEADING", "UNVERIFIED")
DEFAULT_KIND = "simple"  # the first 40 core claims have no "kind"

# label_status of a claim. A claim without one was labelled by one person with AI help and
# checked by nobody else.
ONE_PERSON = "one_person"
TWO_AGREE = "two_people_agree"
AFTER_DISPUTE = "decided_after_dispute"
LABEL_STATUSES = (ONE_PERSON, TWO_AGREE, AFTER_DISPUTE)

Claim = dict[str, Any]


def read_jsonl(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def write_jsonl(path: Path, items: Iterable[dict]) -> None:
    lines = [json.dumps(item, ensure_ascii=False) + "\n" for item in items]
    path.write_text("".join(lines), encoding="utf-8")


def _problem(item: Any) -> str | None:
    if not isinstance(item, dict):
        return "is not a JSON object"
    for key in ("id", "claim"):
        if not isinstance(item.get(key), str) or not item[key].strip():
            return f'needs "{key}"'
    if item.get("label") not in LABELS:
        return f'needs "label": {" | ".join(LABELS)}'
    if item.get("label_status", ONE_PERSON) not in LABEL_STATUSES:
        return f'has an unknown "label_status": {item["label_status"]!r}'
    return None


def load_set(name: str, path: Path) -> list[Claim]:
    """The claims of one file, each with "set", "kind" and "label_status" filled in."""
    claims = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError as e:
            raise ValueError(f"{path.name} line {n} is not valid JSON: {e}") from e
        if problem := _problem(item):
            raise ValueError(f"{path.name} line {n} {problem}")
        kind = item.get("kind") or DEFAULT_KIND
        status = item.get("label_status") or ONE_PERSON
        claims.append(item | {"set": name, "kind": kind, "label_status": status})
    if not claims:
        raise ValueError(f"{path.name} has no claims")
    return claims


def load_sets(paths: dict[str, Path]) -> list[Claim]:
    claims = [c for name, path in paths.items() for c in load_set(name, path)]
    twice = [id_ for id_, n in Counter(c["id"] for c in claims).items() if n > 1]
    if twice:
        raise ValueError(f"these claim ids are used twice: {', '.join(sorted(twice))}")
    return claims


def fingerprint(claims: Iterable[Claim], *keys: str) -> str:
    """Short hash of the given fields of the claims. The order of the claims does not matter."""
    rows = sorted([c.get(k) for k in keys] for c in claims)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


def label_checks(claims: list[Claim]) -> dict[str, int]:
    """How many labels two people have checked, for the results and the Benchmark page."""
    counts = Counter(c["label_status"] for c in claims)
    return {
        "total": len(claims),
        "checked_by_two": counts[TWO_AGREE] + counts[AFTER_DISPUTE],
        **{status: counts[status] for status in LABEL_STATUSES},
    }
