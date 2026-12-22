"""The run file: eval/results/run_<time>.jsonl. Its first line says what the run is (models,
settings, claims, code); each next line is one result. A stopped run continues from it, but only
with the same models, settings, code and claims."""

import hashlib
import json
from pathlib import Path
from typing import Any

from app.config import Settings

from . import ROOT
from .claims import Claim, fingerprint, read_jsonl

VERSION = 2
# Everything in .env that can change a verdict, its cost or its time.
SETTING_KEYS = (
    "nebius_base_url", "structured_mode_fast", "structured_mode_judge", "thinking_fast",
    "thinking_judge", "tavily_search_depth", "tavily_max_results", "tavily_raw_content",
    "tavily_chunks_per_source", "queries_per_claim", "max_sources_per_claim",
    "max_sources_per_domain", "source_chars", "max_extra_queries", "price_fast_in",
    "price_fast_out", "price_judge_in", "price_judge_out", "price_tavily_credit",
)  # fmt: skip
NEWS_SETTING_KEYS = (
    "news_provider", "news_max_results", "news_lookback_days", "news_queries_per_claim",
    "news_min_sources", "news_fetch_pages",
)  # fmt: skip
PIPELINE_FILES = (
    "app/pipeline/*.py", "app/prompts/*.md", "app/gdelt.py", "app/jsonutil.py", "app/llm.py",
    "app/news.py", "app/quotes.py", "app/reliability.py", "app/schemas.py", "app/search.py",
    "app/webpage.py",
)  # fmt: skip
WHAT = {
    "version": "the run file format",
    "models": "the models",
    "settings": "the settings in .env",
    "search": "--search",
    "fresh": "--reuse-searches",
    "modes": "--modes",
    "stages": "--stages",
    "claims": "the claims",
    "code": "the pipeline code or prompts",
}


def code_hash() -> str:
    digest = hashlib.sha256()
    for pattern in PIPELINE_FILES:
        for path in sorted((ROOT / "backend").glob(pattern)):
            digest.update(path.name.encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()[:16]


def claims_hash(claims: list[Claim]) -> dict[str, str]:
    """Per set. Labels are not part of it: they are applied when a run is scored."""
    sets = dict.fromkeys(c["set"] for c in claims)
    return {
        name: fingerprint([c for c in claims if c["set"] == name], "id", "claim", "evidence_url")
        for name in sets
    }


def make_header(
    settings: Settings,
    claims: list[Claim],
    *,
    modes: list[str],
    stages: bool,
    search: str,
    fresh: bool,
    date: str,
) -> dict[str, Any]:
    keys = SETTING_KEYS + (NEWS_SETTING_KEYS if search != "web" else ())
    return {
        "version": VERSION,
        "date": date,
        "models": {"fast": settings.model_fast, "judge": settings.model_judge},
        "settings": {k: getattr(settings, k) for k in keys},
        "search": search,
        "fresh": fresh,
        "modes": sorted(modes),
        "stages": stages,
        "claims": claims_hash(claims),
        "code": code_hash(),
    }


def differences(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """What is not the same in two headers, in words. The date may differ."""
    return [words for key, words in WHAT.items() if old.get(key) != new.get(key)]


def start(path: Path, header: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"header": header}) + "\n", encoding="utf-8")


def append(path: Path, record: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def _drop_half_line(path: Path) -> None:
    """A run that was killed while it wrote a result leaves half a line. That part runs again."""
    text = path.read_text(encoding="utf-8")
    if text.endswith("\n"):
        return
    whole, _, last = text.rpartition("\n")
    try:
        json.loads(last)
    except ValueError:
        path.write_text(whole + "\n" if whole else "", encoding="utf-8")
    else:
        path.write_text(text + "\n", encoding="utf-8")


def load(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The header and every result line, failed and repeated ones included."""
    _drop_half_line(path)
    lines = read_jsonl(path)
    if not lines or "header" not in lines[0]:
        raise ValueError(f"{path.name} has no header line: an older version made it")
    return lines[0]["header"], lines[1:]


def latest_results(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One result per claim, run and mode: the last one, so a retry replaces a failure."""
    return list({(r["id"], r["run"], r["mode"]): r for r in records}.values())
