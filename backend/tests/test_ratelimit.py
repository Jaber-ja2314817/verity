from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.events import EventBus
from app.main import create_app
from app.ratelimit import client_ip, rate_limit_ip
from app.store import Store
from app.usage import month_of, seconds_until_next_month, seconds_until_utc_midnight
from tests.test_api import GOOD_TEXT, RecordingRunCheck, make_settings


@pytest.fixture
def make_client(tmp_path, fake_llm, fake_search):
    stores = []

    def make(**settings_kw):
        store = Store(tmp_path)
        stores.append(store)
        app = create_app(
            make_settings(tmp_path, **settings_kw),
            llm=fake_llm,
            search=fake_search,
            store=store,
            events=EventBus(),
            run_check=RecordingRunCheck(),
        )
        return TestClient(app)

    yield make
    for s in stores:
        s.close()


def post(client, ip: str | None = None, forwarded: str | None = None):
    """ip: the address the trusted proxy appended, after a client-supplied (forgeable) entry."""
    if forwarded is None and ip:
        forwarded = f"6.6.6.6, {ip}"
    headers = {"X-Forwarded-For": forwarded} if forwarded else {}
    return client.post("/api/checks", json={"text": GOOD_TEXT}, headers=headers)


def test_sixth_request_in_window_is_429(make_client):
    with make_client(rate_limit_per_ip=5) as client:
        for _ in range(5):
            assert post(client).status_code == 202
        r = post(client)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0
    assert "wait" in r.json()["detail"]


def test_daily_cap_is_429(make_client):
    with make_client(daily_check_cap=2) as client:
        assert post(client, "1.1.1.1").status_code == 202
        assert post(client, "2.2.2.2").status_code == 202
        r = post(client, "3.3.3.3")
    assert r.status_code == 429
    assert "today's free limit" in r.json()["detail"]
    assert int(r.headers["Retry-After"]) > 0


def test_validation_rejected_requests_not_counted(make_client):
    with make_client(rate_limit_per_ip=2, daily_check_cap=2) as client:
        for _ in range(5):
            assert client.post("/api/checks", json={"text": "short"}).status_code == 400
        assert post(client).status_code == 202
        assert post(client).status_code == 202


def test_x_forwarded_for_identifies_client(make_client):
    with make_client(rate_limit_per_ip=1) as client:
        assert post(client, "1.1.1.1").status_code == 202
        assert post(client, "1.1.1.1").status_code == 429
        assert post(client, "2.2.2.2").status_code == 202


def test_forged_leading_x_forwarded_for_entries_do_not_change_the_key(make_client):
    with make_client(rate_limit_per_ip=1) as client:
        assert post(client, forwarded="1.1.1.1").status_code == 202
        assert post(client, forwarded="2.2.2.2, 1.1.1.1").status_code == 429
        assert post(client, forwarded="3.3.3.3, 4.4.4.4, 1.1.1.1").status_code == 429


def test_zero_trusted_hops_ignores_x_forwarded_for(make_client):
    with make_client(rate_limit_per_ip=1, trusted_proxy_hops=0) as client:
        assert post(client, "1.1.1.1").status_code == 202
        assert post(client, "2.2.2.2").status_code == 429  # same peer: the test client


def _request(*forwarded: str, peer: str = "9.9.9.9") -> Request:
    headers = [(b"x-forwarded-for", f.encode()) for f in forwarded]
    return Request({"type": "http", "headers": headers, "client": (peer, 1234)})


@pytest.mark.parametrize(
    "forwarded, hops, expected",
    [
        (["1.1.1.1"], 1, "1.1.1.1"),
        (["6.6.6.6, 1.1.1.1"], 1, "1.1.1.1"),
        (["6.6.6.6, 1.1.1.1, 10.0.0.2"], 2, "1.1.1.1"),
        (["1.1.1.1"], 3, "1.1.1.1"),  # fewer entries than hops: the leftmost
        (["6.6.6.6", "1.1.1.1"], 1, "1.1.1.1"),  # several headers are one list
        (["6.6.6.6, 1.1.1.1:51234"], 1, "1.1.1.1"),
        (["[2001:db8::1]:443"], 1, "2001:db8::1"),
        (["2001:db8::1"], 1, "2001:db8::1"),
        (["1.1.1.1"], 0, "9.9.9.9"),
        ([" , "], 1, "9.9.9.9"),
        ([], 1, "9.9.9.9"),
    ],
)
def test_client_ip_counts_trusted_hops_from_the_right(forwarded, hops, expected):
    assert client_ip(_request(*forwarded), hops) == expected


@pytest.mark.parametrize(
    "ip, key",
    [
        ("1.2.3.4", "1.2.3.4"),
        ("::ffff:1.2.3.4", "1.2.3.4"),  # the same visitor through an IPv6 socket
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:bbbb::2", "2001:db8:1:2::/64"),  # same network, same key
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        ("testclient", "testclient"),
        ("x" * 500, "x" * 64),
    ],
)
def test_rate_limit_ip_groups_ipv6_by_network(ip, key):
    assert rate_limit_ip(_request(ip)) == key


def test_new_ipv6_addresses_do_not_escape_the_limit(make_client):
    with make_client(rate_limit_per_ip=1) as client:
        assert post(client, "2001:db8:1:2::1").status_code == 202
        assert post(client, "2001:db8:1:2::2").status_code == 429
        assert post(client, "2001:db8:1:9::1").status_code == 202


def test_the_limit_holds_across_server_instances(make_client):
    with make_client(rate_limit_per_ip=2) as one, make_client(rate_limit_per_ip=2) as two:
        assert [post(c, "1.1.1.1").status_code for c in (one, two, one, two)] == [
            202, 202, 429, 429,
        ]  # fmt: skip


def test_refused_requests_do_not_use_the_ip_window(make_client):
    with make_client(rate_limit_per_ip=1, daily_check_cap=0) as client:
        for _ in range(3):
            assert "today's free limit" in post(client).json()["detail"]


def test_periods():
    late = datetime(2026, 12, 31, 23, 59, 0, tzinfo=UTC)
    assert seconds_until_utc_midnight(late) == seconds_until_next_month(late) == 60
    assert month_of(late) == "2026-12"
    assert seconds_until_next_month(datetime(2027, 2, 1, tzinfo=UTC)) == 28 * 86400
