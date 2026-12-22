from typing import Literal

from pydantic import BaseModel, Field

from .jsonutil import whole_text

Label = Literal["TRUE", "FALSE", "MISLEADING", "UNVERIFIED"]
Stance = Literal["supports", "refutes", "mixed", "irrelevant"]
Intent = Literal["neutral", "support", "refute", "context"]
Reliability = Literal["high", "medium", "low", "unknown"]
SearchMode = Literal["auto", "news", "web"]
SearchRoute = Literal["web", "news", "mixed"]


# ---- LLM outputs ----
class ExtractedClaim(BaseModel):
    id: int
    text: str = Field(description="One self-contained, checkable factual claim, max 30 words")
    checkworthy: bool
    reason: str = Field(description="Why it is or isn't checkable, max 15 words")


class ClaimExtraction(BaseModel):
    language: str = Field(description="ISO 639-1 code of the input text, e.g. 'en'")
    claims: list[ExtractedClaim]


class PlannedQuery(BaseModel):
    query: str = Field(description="Web search query, max 12 words")
    intent: Intent


class QueryPlan(BaseModel):
    expert_would_add: str = Field(
        default="",
        description="What an expert on the subject would add to the claim at once, max 15 words",
    )
    queries: list[PlannedQuery]
    time_sensitive: bool = Field(
        default=False,
        description="True if the claim is about a recent or ongoing event (news), false if it "
        "is a settled fact",
    )
    relative_date: bool = Field(
        default=False,
        description="True if the claim has words whose meaning depends on today's date, such as "
        "'today', 'yesterday', 'this year', 'last month', 'currently', in any language",
    )


class SourceAssessment(BaseModel):
    # Quote, then note, then stance: the stance follows from the source's own conclusion.
    source_id: int
    quote: str = Field(
        description="One sentence copied word for word from the source that states its own "
        "position on the claim, or empty if irrelevant"
    )
    context: str = Field(
        default="",
        description="A second sentence copied word for word from the source: what the claim "
        "leaves out and what would change a reader's conclusion. Empty if there is none",
    )
    note: str = Field(description="Max 20 words: what the source itself concludes on the claim")
    stance: Stance = Field(description="What the source itself asserts about the claim as worded")


class EvidenceAssessment(BaseModel):
    items: list[SourceAssessment] = Field(description="Exactly one item for every source id")


class Verdict(BaseModel):
    label: Label
    confidence: int = Field(ge=0, le=100)
    explanation: str = Field(description="Plain language, max 90 words")
    cited_source_ids: list[int]
    missing_evidence_queries: list[str] = Field(
        default_factory=list,
        description="Up to 2 search queries that would settle the claim, if evidence is weak",
    )


class ClaimReading(BaseModel):
    """What a model writes down before it chooses a label, so that the label follows from it."""

    words: Literal["supported", "partly_supported", "contradicted", "not_settled"] = Field(
        description="Whether reliable sources support what the claim says, word for word"
    )
    reader_concludes: str = Field(
        description="What an ordinary reader takes away from the claim, max 20 words"
    )
    left_out: str = Field(
        description="The fact in the evidence that would surprise someone who knows only the "
        "claim and would change that conclusion, max 30 words. Empty if there is none"
    )


class VerdictAnswer(Verdict, ClaimReading):
    """What the model fills in. Pydantic puts the fields of ClaimReading first."""

    def verdict(self) -> Verdict:
        return Verdict(**self.model_dump(include=set(Verdict.model_fields)))


# ---- Internal / API ----
class Source(BaseModel):
    id: int
    url: str
    title: str
    domain: str
    content: str  # text given to the model (trimmed to SOURCE_CHARS)
    favicon: str | None = None
    published_date: str | None = None  # ISO date (YYYY-MM-DD) when the search result has one
    reliability: Reliability = "unknown"  # domain tier from app/reliability.py


class Evidence(BaseModel):
    source: Source
    stance: Stance
    quote: str
    quote_verified: bool
    note: str
    context: str = ""  # a second verified quote: what the claim leaves out


class JuryResult(BaseModel):
    draft: Verdict  # from MODEL_FAST
    jury: Verdict  # from MODEL_JUDGE (independent)
    agreed: bool
    debated: bool  # extra search round happened
    final: Verdict
    # both reviewers said UNVERIFIED, so an extra search ran; final may come from a JUDGE ruling
    rechecked: bool = False


class ClaimResult(BaseModel):
    id: int
    text: str
    queries: list[PlannedQuery]
    evidence: list[Evidence]
    result: JuryResult
    search: SearchRoute = "web"  # where the sources came from (missing on older checks)
    failed: bool = False  # checking this claim failed; it uses no allowance
    cached_at: str | None = None  # set when an earlier result was reused: when it was checked


class TraceEntry(BaseModel):
    step: str  # e.g. "extract_claims", "verdict_draft[claim 2]"
    model: str
    input_tokens: int | None
    output_tokens: int | None
    latency_s: float
    cost_usd: float | None


class CheckRecord(BaseModel):
    id: str
    created_at: str  # ISO 8601 UTC
    status: Literal["queued", "running", "done", "error"]
    input_type: Literal["text", "url"]
    input_preview: str  # first 300 chars
    input: str = ""  # full trimmed text or URL as submitted ("" in records stored before this)
    language: str | None = None
    claims: list[ClaimResult] = []
    skipped_claims: list[ExtractedClaim] = []
    trace: list[TraceEntry] = []
    totals: dict = {}  # Trace.totals() plus duration_s
    error: str | None = None
    api_key_id: str | None = None  # set for checks made through the API: they stay private
    claim_limit: int | None = None  # claims this check may use (its reserved allowance)
    claims_counted: int | None = None  # claims it used once finished (0 for a failed check)


class CheckRequest(BaseModel):
    text: str | None = None
    url: str | None = None  # exactly one of text/url must be set
    mode: SearchMode = "auto"  # auto: news for recent events; news: always; web: never
    fresh: bool = False  # true: check again even if the same claim was checked recently


MIN_TEXT_CHARS = 20
MAX_URL_CHARS = 2000


def validate_check_request(req: CheckRequest, max_input_chars: int) -> CheckRequest:
    """Check a request and return a trimmed copy. Raises ValueError with a user-facing message."""
    text = whole_text(req.text or "").strip()
    url = whole_text(req.url or "").strip()
    if bool(text) == bool(url):
        raise ValueError("Send either text or a URL, not both and not neither.")
    if text:
        if len(text) < MIN_TEXT_CHARS:
            raise ValueError(f"Text is too short (minimum {MIN_TEXT_CHARS} characters).")
        if len(text) > max_input_chars:
            raise ValueError(f"Text is too long (maximum {max_input_chars} characters).")
        return CheckRequest(text=text, mode=req.mode, fresh=req.fresh)
    scheme, _, rest = url.partition("://")
    url = f"{scheme.lower()}://{rest}"  # phones like to write "Https://"
    if not url.startswith(("http://", "https://")):
        raise ValueError("URL must start with http:// or https://.")
    if len(url) > MAX_URL_CHARS:
        raise ValueError(f"URL is too long (maximum {MAX_URL_CHARS} characters).")
    return CheckRequest(url=url, mode=req.mode, fresh=req.fresh)
