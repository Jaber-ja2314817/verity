import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings, startup_problems
from app.schemas import CheckRequest, validate_check_request
from app.trace import Trace, count_search_credits, use_trace


def settings(**kw) -> Settings:
    base = dict(
        nebius_api_key="k", tavily_api_key="t", model_fast="nvidia/fast", model_judge="nvidia/judge"
    )
    return Settings(_env_file=None, **(base | kw))


ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"


@pytest.fixture
def clean_env(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def test_env_example_lists_every_setting_with_its_default(clean_env):
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    names = [x.split("=")[0] for x in lines if x and not x.startswith("#")]
    assert len(names) == len(set(names))
    assert {n.lower() for n in names} == set(Settings.model_fields)

    example, defaults = Settings(_env_file=ENV_EXAMPLE), Settings(_env_file=None)
    differs = {n for n in Settings.model_fields if getattr(example, n) != getattr(defaults, n)}
    assert differs == {"model_fast", "model_judge"}  # model ids come only from the environment


def test_an_empty_value_means_the_default(clean_env, monkeypatch):
    monkeypatch.setenv("PADDLE_PRICE_IDS", "")
    monkeypatch.setenv("ACCOUNTS_ENABLED", "")
    monkeypatch.setenv("MAX_CLAIMS", "")
    s = Settings(_env_file=None)
    assert s.paddle_price_ids == {} and s.accounts_enabled is None and s.max_claims == 3


def test_accounts_are_on_only_where_they_can_be_kept(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    assert settings().accounts_on
    monkeypatch.setenv("VERCEL", "1")  # its disk is lost between requests
    assert not settings().accounts_on
    assert settings(database_url="postgresql://x").accounts_on
    assert settings(accounts_enabled=True).accounts_on
    assert not settings(database_url="postgresql://x", accounts_enabled=False).accounts_on


BILLING = dict(
    paddle_api_key="k", paddle_webhook_secret="w", paddle_client_token="c",
    paddle_price_ids={"plus": "pri_1", "pro": "pri_2", "business": "pri_3"}, accounts_enabled=True,
    public_url="https://verity.example", share_cache_between_customers=False,
)  # fmt: skip


def test_complete_billing_settings_have_no_problems():
    assert startup_problems(settings(**BILLING)) == []


@pytest.mark.parametrize(
    "kw, expected",
    [
        ({"paddle_webhook_secret": ""}, "PADDLE_WEBHOOK_SECRET"),
        ({"paddle_client_token": " "}, "PADDLE_CLIENT_TOKEN"),
        ({"paddle_price_ids": {"plus": "pri_1", "pro": "pri_2"}}, "no price for: business"),
        ({"accounts_enabled": False}, "ACCOUNTS_ENABLED"),
        ({"public_url": ""}, "PUBLIC_URL"),
        ({"paid_daily_check_cap": 399}, "PAID_DAILY_CHECK_CAP"),
        ({"share_cache_between_customers": None}, "SHARE_CACHE_BETWEEN_CUSTOMERS"),
        ({"news_provider": "gnews", "news_api_key": "n"}, "NEWS_COMMERCIAL_LICENSE"),
        ({"news_provider": "newsdata", "news_api_key": "n"}, "NEWS_COMMERCIAL_LICENSE"),
    ],
)
def test_billing_needs_everything_it_depends_on(kw, expected):
    [problem] = startup_problems(settings(**(BILLING | kw)))
    assert expected in problem


def test_billing_accepts_licensed_or_unrestricted_news():
    licensed = {"news_provider": "gnews", "news_api_key": "n", "news_commercial_license": True}
    assert startup_problems(settings(**(BILLING | licensed))) == []
    for provider in ("tavily", "gdelt"):
        assert startup_problems(settings(**(BILLING | {"news_provider": provider}))) == []


def test_news_providers_that_need_a_key_say_so():
    [problem] = startup_problems(settings(news_provider="gnews"))
    assert "NEWS_API_KEY" in problem
    assert startup_problems(settings(news_provider="tavily")) == []


def test_email_needs_a_sender_and_the_public_address():
    problems = startup_problems(settings(smtp_host="mail.example"))
    assert any("EMAIL_FROM" in p for p in problems)
    assert any("PUBLIC_URL" in p for p in problems)


def test_valid_settings_have_no_problems():
    assert startup_problems(settings()) == []


def test_missing_keys_reported():
    problems = startup_problems(settings(nebius_api_key="", tavily_api_key=" "))
    assert "NEBIUS_API_KEY is not set" in problems and "TAVILY_API_KEY is not set" in problems


def test_same_models_rejected():
    assert any("different" in p for p in startup_problems(settings(model_judge="nvidia/fast")))


def test_non_nvidia_model_rejected():
    assert any("NVIDIA" in p for p in startup_problems(settings(model_judge="meta/llama")))


@pytest.mark.parametrize(
    "kw, name",
    [
        ({"max_concurrent_checks": 0}, "MAX_CONCURRENT_CHECKS"),
        ({"check_timeout_seconds": 0}, "CHECK_TIMEOUT_SECONDS"),
        ({"rate_limit_per_ip": 0}, "RATE_LIMIT_PER_IP"),
        ({"rate_limit_window_seconds": -1}, "RATE_LIMIT_WINDOW_SECONDS"),
        ({"trusted_proxy_hops": -1}, "TRUSTED_PROXY_HOPS"),
    ],
)
def test_unusable_limits_rejected(kw, name):
    assert any(p.startswith(name) for p in startup_problems(settings(**kw)))


def test_zero_proxy_hops_and_zero_daily_cap_are_allowed():
    assert startup_problems(settings(trusted_proxy_hops=0, daily_check_cap=0)) == []


def test_trace_totals_and_unknown_price():
    trace = Trace(prices={"nvidia/fast": (0.06, 0.24)})
    usage = SimpleNamespace(prompt_tokens=1_000_000, completion_tokens=1_000_000)
    trace.record(step="a", model="nvidia/fast", usage=usage, latency_s=1.23456)
    trace.record(step="b", model="nvidia/other", usage=usage, latency_s=1.0)
    trace.record(step="c", model="nvidia/fast", usage=None, latency_s=1.0)
    assert trace.entries[0].cost_usd == pytest.approx(0.30)
    assert trace.entries[0].latency_s == 1.235
    assert trace.entries[1].cost_usd is None and trace.entries[2].cost_usd is None
    assert trace.totals() == {
        "model_calls": 3,
        "input_tokens": 2_000_000,
        "output_tokens": 2_000_000,
        "search_credits": 0,
        "model_cost_usd": 0.3,
        "search_cost_usd": 0,
        "cost_usd": 0.3,
    }


async def test_search_credits_count_towards_the_check_that_spent_them():
    a, b = Trace(credit_price=0.008), Trace(credit_price=0.008)

    async def check(trace: Trace, searches: int) -> None:
        use_trace(trace)
        # the check's own tasks inherit its trace
        await asyncio.gather(*(asyncio.to_thread(count_search_credits, 1) for _ in range(searches)))

    await asyncio.gather(check(a, 3), check(b, 1))
    count_search_credits(1)  # outside any check: ignored
    assert (a.search_credits, b.search_credits) == (3, 1)
    assert a.totals()["search_cost_usd"] == a.totals()["cost_usd"] == pytest.approx(0.024)


def test_trace_on_record_callback():
    seen = []
    Trace(on_record=seen.append).record(step="s", model="m", usage=None, latency_s=0)
    assert len(seen) == 1


@pytest.mark.parametrize(
    "req",
    [
        CheckRequest(),
        CheckRequest(text="a" * 30, url="https://x.com"),
        CheckRequest(text="   too short   "),
        CheckRequest(text="a" * 101),
        CheckRequest(url="ftp://x.com/file"),
        CheckRequest(url="https://x.com/" + "a" * 2000),
    ],
)
def test_bad_requests_rejected(req):
    with pytest.raises(ValueError):
        validate_check_request(req, max_input_chars=100)


def test_good_requests_trimmed():
    assert validate_check_request(CheckRequest(text="  " + "a" * 30 + " "), 100).text == "a" * 30
    assert validate_check_request(CheckRequest(url=" https://x.com "), 100).url == "https://x.com"


def test_requests_are_cleaned():
    """Phones start a line with a capital letter, and programs cut emoji in two."""
    url = validate_check_request(CheckRequest(url="Https://X.com/A\ud83d"), 100).url
    assert url == "https://X.com/A"
    text = validate_check_request(CheckRequest(text="\ud83d" + "a" * 30), 100).text
    assert text == "a" * 30
    with pytest.raises(ValueError, match="too short"):
        validate_check_request(CheckRequest(text="short" + "\ud83d" * 30), 100)
    for url in ("example.com/page", "ftp://x.com", "://x"):
        with pytest.raises(ValueError, match="http:// or https://"):
            validate_check_request(CheckRequest(url=url), 100)
