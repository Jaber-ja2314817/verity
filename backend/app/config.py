import os
from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .plans import load_plans

StructuredMode = Literal["tool_forced", "tool_auto", "text_json"]
NEWS_KEY_PROVIDERS = ("gnews", "newsdata")  # need NEWS_API_KEY, and a paid plan to sell with


class Settings(BaseSettings):
    """All runtime settings. Defaults match .env.example for every non-secret value."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    # Nebius Token Factory
    nebius_api_key: str = ""
    nebius_base_url: str = "https://api.tokenfactory.nebius.com/v1/"
    model_fast: str = ""
    model_judge: str = ""
    structured_mode_fast: StructuredMode = "tool_forced"
    structured_mode_judge: StructuredMode = "tool_forced"
    # Nemotron reasoning on/off per model. Off for FAST: its reasoning can use the whole token
    # budget before it calls the submit tool (see docs/FEEDBACK.md).
    thinking_fast: bool = False
    thinking_judge: bool = True

    # Tavily
    tavily_api_key: str = ""
    tavily_search_depth: Literal["basic", "advanced"] = "basic"
    tavily_max_results: int = 5
    # Full page text (markdown) with each result, so sources get claim-relevant passages instead
    # of only Tavily's short snippet. Costs no extra credits.
    tavily_raw_content: bool = True
    tavily_chunks_per_source: int = 3  # only sent with advanced depth (1-3)

    # News search (optional; leave NEWS_PROVIDER empty to disable the Auto/News modes).
    # "tavily" uses TAVILY_API_KEY and "gdelt" needs no key; both allow commercial use.
    news_provider: Literal["", "tavily", "gdelt", "gnews", "newsdata"] = ""
    news_api_key: str = ""  # gnews and newsdata only
    # GNews and NewsData.io need a paid plan for commercial use. Set to true once you have one;
    # with billing on, the app does not start on those providers without it.
    news_commercial_license: bool = False
    news_max_results: int = 8
    news_lookback_days: int = 30
    news_queries_per_claim: int = 2  # news API calls per claim (free plans are small)
    news_min_sources: int = 3  # fewer than this and one Tavily web query tops them up
    news_fetch_pages: bool = True  # free plans return snippets only; read the article pages

    # Pipeline limits
    max_input_chars: int = 5000
    max_claims: int = 3
    queries_per_claim: int = 3
    max_sources_per_claim: int = 8
    max_sources_per_domain: int = 2
    source_chars: int = 2500
    max_extra_queries: int = 2
    check_timeout_seconds: int = 240
    search_cache_hours: float = 24  # used for less when claim_cache_hours_recent is shorter
    # Reuse a finished claim instead of searching again. 0 turns a cache off.
    claim_cache_hours: float = 168  # settled facts
    claim_cache_hours_recent: float = 6  # recent events and UNVERIFIED results
    # Whether one customer may get a result cached for another. Tavily asks you to confirm this
    # use with them first, so with billing on it must be set to true or false.
    share_cache_between_customers: bool | None = None

    # Public API (/v1)
    # Postgres (e.g. Neon) connection string. Empty: use the local SQLite file in DATA_DIR.
    database_url: str = ""
    # Secret for the key-management endpoints under /api/admin. Empty: those endpoints are off.
    admin_secret: str = ""
    api_default_rate_per_minute: int = 10
    api_default_daily_quota: int = 100
    api_default_monthly_claims: int = 1000
    api_wait_seconds: int = 120  # how long POST /v1/checks?wait=true holds the connection

    # Protection
    rate_limit_per_ip: int = 5
    rate_limit_window_seconds: int = 600
    # Checks per UTC day, a ceiling on spending: website visitors, free accounts, paid accounts,
    # and API keys without an account. An account's own keys count with the account.
    daily_check_cap: int = 150
    member_daily_check_cap: int = 150
    paid_daily_check_cap: int = 500
    api_daily_check_cap: int = 150
    max_concurrent_checks: int = 3
    # Proxies in front of the app that append to X-Forwarded-For; the client IP for the per-IP
    # limit is the entry the outermost of them added. 0: ignore the header (no proxy).
    trusted_proxy_hops: int = 1

    # Cost display (USD per 1M tokens)
    price_fast_in: float = 0.06
    price_fast_out: float = 0.24
    price_judge_in: float = 0.30
    price_judge_out: float = 0.90
    # USD per Tavily credit (pay as you go). A basic search is 1 credit, an advanced one 2.
    price_tavily_credit: float = 0.008

    # Accounts. Empty: on when accounts can be kept (Postgres, or a disk that is not Vercel's).
    accounts_enabled: bool | None = None
    # The site's public address, e.g. https://verity.example. Used for links in emails and for
    # the checkout page, so both email and billing need it.
    public_url: str = ""
    session_days: int = 30
    signups_per_ip_per_day: int = 5
    # Email (optional): sends address confirmations and password resets. Empty host: no email.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    email_from: str = ""

    # Paid plans through Paddle (optional). Setting PADDLE_API_KEY turns billing on; the app then
    # refuses to start until the other values below are set too.
    paddle_environment: Literal["sandbox", "production"] = "sandbox"
    paddle_api_key: str = ""
    paddle_webhook_secret: str = ""
    paddle_client_token: str = ""  # public: the checkout page uses it
    # Plan id -> Paddle price id, as JSON. After a price change give a list, the new one first:
    # customers who pay an old price keep their plan.
    paddle_price_ids: dict[str, list[str]] = {}

    # App (on Vercel only /tmp is writable, and it does not outlive the instance)
    data_dir: str = "/tmp/verity" if os.environ.get("VERCEL") else "./data"
    log_level: str = "INFO"

    @field_validator("public_url")
    @classmethod
    def _no_trailing_slash(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @field_validator("paddle_price_ids", mode="before")
    @classmethod
    def _one_price_or_several(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        lists = {k: v if isinstance(v, list) else [v] for k, v in value.items()}
        return {k: [p for p in v if p] for k, v in lists.items()}

    @property
    def accounts_on(self) -> bool:
        if self.accounts_enabled is not None:
            return self.accounts_enabled
        return bool(self.database_url) or not os.environ.get("VERCEL")

    @property
    def email_on(self) -> bool:
        return bool(self.smtp_host)

    @property
    def billing_on(self) -> bool:
        return bool(self.paddle_api_key)

    @property
    def share_cache(self) -> bool:
        return self.share_cache_between_customers is not False

    @property
    def evidence_cache_hours(self) -> float:
        """How long a search response is reused. Never longer than a recent claim's result, or
        checking that claim again would only find the old evidence."""
        recent = self.claim_cache_hours_recent
        return min(self.search_cache_hours, recent) if recent > 0 else self.search_cache_hours

    @property
    def structured_modes(self) -> dict[str, StructuredMode]:
        return {
            self.model_fast: self.structured_mode_fast,
            self.model_judge: self.structured_mode_judge,
        }

    @property
    def thinking(self) -> dict[str, bool]:
        return {self.model_fast: self.thinking_fast, self.model_judge: self.thinking_judge}

    @property
    def prices(self) -> dict[str, tuple[float, float]]:
        return {
            self.model_fast: (self.price_fast_in, self.price_fast_out),
            self.model_judge: (self.price_judge_in, self.price_judge_out),
        }


def startup_problems(s: Settings) -> list[str]:
    """Return every reason the app must refuse to start. Empty list means OK."""
    problems = [
        f"{name} is not set"
        for name, value in [
            ("NEBIUS_API_KEY", s.nebius_api_key),
            ("TAVILY_API_KEY", s.tavily_api_key),
            ("MODEL_FAST", s.model_fast),
            ("MODEL_JUDGE", s.model_judge),
        ]
        if not value.strip()
    ]
    if s.model_fast and s.model_fast == s.model_judge:
        problems.append("MODEL_FAST and MODEL_JUDGE must be different models (independent jury)")
    for name, value in [("MODEL_FAST", s.model_fast), ("MODEL_JUDGE", s.model_judge)]:
        if value and "nvidia" not in value.lower():
            problems.append(f"{name} must be an NVIDIA model (got {value!r})")
    # Zero here would hang every check (no semaphore slot), fail it at once, or crash the limiter.
    for name, value in [
        ("MAX_CONCURRENT_CHECKS", s.max_concurrent_checks),
        ("CHECK_TIMEOUT_SECONDS", s.check_timeout_seconds),
        ("RATE_LIMIT_PER_IP", s.rate_limit_per_ip),
        ("RATE_LIMIT_WINDOW_SECONDS", s.rate_limit_window_seconds),
    ]:
        if value < 1:
            problems.append(f"{name} must be at least 1 (got {value})")
    if s.news_provider in NEWS_KEY_PROVIDERS and not s.news_api_key.strip():
        problems.append(f"NEWS_API_KEY is not set (NEWS_PROVIDER is {s.news_provider})")
    if s.admin_secret and len(s.admin_secret) < 24:
        problems.append("ADMIN_SECRET must be at least 24 characters (or empty to turn it off)")
    if s.trusted_proxy_hops < 0:
        problems.append(f"TRUSTED_PROXY_HOPS must be 0 or more (got {s.trusted_proxy_hops})")
    if s.email_on and not s.email_from.strip():
        problems.append("EMAIL_FROM is not set (SMTP_HOST is set)")
    if (s.email_on or s.billing_on) and not s.public_url.startswith(("http://", "https://")):
        problems.append("PUBLIC_URL must be the site's address (email or billing is on)")
    try:
        load_plans()
    except ValueError as e:
        return [*problems, str(e)]  # what is wrong with billing depends on the plans
    if s.billing_on:
        problems += billing_problems(s)
    return problems


def billing_problems(s: Settings) -> list[str]:
    """Taking money raises the bar: everything it depends on must be there and licensed."""
    problems = [
        f"{name} is not set (PADDLE_API_KEY is set)"
        for name, value in [
            ("PADDLE_WEBHOOK_SECRET", s.paddle_webhook_secret),
            ("PADDLE_CLIENT_TOKEN", s.paddle_client_token),
        ]
        if not value.strip()
    ]
    if not s.accounts_on:
        problems.append("ACCOUNTS_ENABLED must be on to sell plans")
    sold = [p for p in load_plans().values() if p.price_usd > 0]
    paid = [p.id for p in sold]
    if (most := max((p.daily_checks for p in sold), default=0)) > s.paid_daily_check_cap:
        problems.append(
            f"PAID_DAILY_CHECK_CAP is {s.paid_daily_check_cap}, less than the {most} checks a day "
            "that one plan includes"
        )
    missing = [p for p in paid if not s.paddle_price_ids.get(p)]
    if missing:
        problems.append(f"PADDLE_PRICE_IDS has no price for: {', '.join(missing)}")
    if unknown := sorted(set(s.paddle_price_ids) - set(paid)):
        problems.append(f"PADDLE_PRICE_IDS names unknown plans: {', '.join(unknown)}")
    prices = [p for ids in s.paddle_price_ids.values() for p in ids]
    if len(set(prices)) != len(prices):
        problems.append("PADDLE_PRICE_IDS uses the same price for two plans")
    if s.news_provider in NEWS_KEY_PROVIDERS and not s.news_commercial_license:
        problems.append(
            f"{s.news_provider} needs a paid plan for commercial use: set "
            "NEWS_COMMERCIAL_LICENSE=true once you have one, or use NEWS_PROVIDER=tavily"
        )
    if s.share_cache_between_customers is None:
        problems.append(
            "SHARE_CACHE_BETWEEN_CUSTOMERS must be true (after Tavily confirms it for your "
            "plan) or false"
        )
    return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()
