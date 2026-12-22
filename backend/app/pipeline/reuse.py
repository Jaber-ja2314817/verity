"""Reuse of finished work, so a repeated claim costs no new search and almost no model time.

Two things are kept, both in the store's result cache:
- the claims found in a text, for the rest of the day (relative dates depend on the day);
- the full result of a claim (verdict, evidence, sources): a week for settled facts, a few hours
  for recent events and for UNVERIFIED, where new evidence may appear.

A key holds everything that could change the answer: the words of the claim, the language, the
search mode, the models, the pipeline settings and the text of every prompt. Changing any of
them starts a fresh cache. Reused results carry the date they were checked (`cached_at`).
"""

import hashlib
import json
import logging
import unicodedata
from contextlib import suppress
from functools import lru_cache
from typing import TYPE_CHECKING

from pydantic import ValidationError

from ..schemas import ClaimExtraction, ClaimResult, ExtractedClaim, SearchMode
from ..trace import cache_scope
from .evidence import usable
from .ingest import PROMPTS_DIR

if TYPE_CHECKING:
    from .orchestrator import Deps

log = logging.getLogger(__name__)

VERSION = 1  # raise it when a code change (not a prompt or a setting) changes results
EXTRACTION_HOURS = 24
QUOTE_MARKS = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'"})


@lru_cache
def _prompts_fingerprint() -> str:
    digest = hashlib.sha256()
    for path in sorted(PROMPTS_DIR.glob("*.md")):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def normalize_claim(text: str) -> str:
    """The same key for a claim typed with other capitals, spacing, quote marks or a missing full
    stop. Everything else counts: ".5%" is not "5%", and "5!" is not "5"."""
    text = unicodedata.normalize("NFC", text).translate(QUOTE_MARKS).casefold()
    return " ".join(text.split()).strip("\"' ").rstrip(".…\"' ")


def _key(kind: str, deps: "Deps", **parts: object) -> str:
    s = deps.settings
    blob = {
        "kind": kind,
        "version": VERSION,
        "prompts": _prompts_fingerprint(),
        "models": [s.model_fast, s.model_judge],
        "thinking": [s.thinking_fast, s.thinking_judge],
        "search": [s.tavily_search_depth, s.tavily_max_results, s.tavily_raw_content,
                   s.tavily_chunks_per_source],
        "news": [s.news_provider, s.news_lookback_days, s.news_max_results,
                 s.news_queries_per_claim, s.news_min_sources, s.news_fetch_pages],
        "limits": [s.max_claims, s.queries_per_claim, s.max_sources_per_claim,
                   s.max_sources_per_domain, s.source_chars, s.max_extra_queries],
        "scope": cache_scope(),
        **parts,
    }  # fmt: skip
    return hashlib.sha256(json.dumps(blob, sort_keys=True).encode()).hexdigest()


# ---- the claims found in a text ----
def extraction_key(text: str, deps: "Deps") -> str:
    return _key("extraction", deps, text=" ".join(text.split()), day=deps.today())


async def get_extraction(key: str, deps: "Deps") -> ClaimExtraction | None:
    raw = await deps.store.result_get(key)
    if raw:
        with suppress(ValidationError):  # stored by a version with another shape
            return ClaimExtraction.model_validate_json(raw)
    return None


async def put_extraction(key: str, extraction: ClaimExtraction, deps: "Deps") -> None:
    if any(c.checkworthy for c in extraction.claims):  # "no claims found" may be a model slip
        await _put(key, extraction.model_dump_json(), EXTRACTION_HOURS, deps)


# ---- a claim's result ----
def claim_key(claim: ExtractedClaim, language: str, mode: SearchMode, deps: "Deps") -> str:
    return _key(
        "claim", deps,
        claim=normalize_claim(claim.text),
        language=language.lower(),
        mode=mode if deps.news is not None else "web",  # without news search all modes are web
    )  # fmt: skip


async def get_claim(key: str, claim: ExtractedClaim, deps: "Deps") -> ClaimResult | None:
    raw = await deps.store.result_get(key)
    if raw:
        with suppress(ValidationError):
            result = ClaimResult.model_validate_json(raw)
            return result.model_copy(update={"id": claim.id, "text": claim.text})
    return None


async def put_claim(key: str, result: ClaimResult, *, recent: bool, deps: "Deps") -> None:
    """`recent`: the claim is about a recent event. Results without usable evidence are not kept:
    the next check may find some."""
    if result.failed or not usable(result.evidence):
        return
    s = deps.settings
    short = recent or result.result.final.label == "UNVERIFIED"
    hours = s.claim_cache_hours_recent if short else s.claim_cache_hours
    stored = result.model_copy(update={"cached_at": deps.store.now().isoformat()})
    await _put(key, stored.model_dump_json(), hours, deps)


async def _put(key: str, value_json: str, hours: float, deps: "Deps") -> None:
    if hours <= 0:
        return
    try:
        await deps.store.result_put(key, value_json, hours)
    except Exception:  # noqa: BLE001 - the check itself succeeded; it is just not reusable
        log.warning("could not cache a result", exc_info=True)
