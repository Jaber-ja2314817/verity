import asyncio
import smtplib
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace

import pytest
from site_helpers import ADMIN_HEADERS, EMAIL, OURS, PASSWORD, Mailbox
from test_api import GOOD_TEXT
from test_config_trace_schemas import settings as make_plain_settings

from app import accounts as accounts_module
from app import mailer as mailer_module
from app.accounts import AccountError, Accounts, normalize_email
from app.mailer import MailError, SmtpMailer
from app.passwords import hash_now, matches_now, password_problem
from app.plans import load_plans
from app.schemas import CheckRecord
from app.usage import Refused, member_quota

NEW_PASSWORD = "another good one"


@pytest.fixture(autouse=True)
def fast_forgot(monkeypatch):
    monkeypatch.setattr(accounts_module, "FORGOT_SECONDS", 0.0)


# ---- passwords
def test_passwords_are_salted_and_checked():
    a, b = hash_now(PASSWORD), hash_now(PASSWORD)
    assert a != b and PASSWORD not in a
    assert matches_now(PASSWORD, a) and matches_now(PASSWORD, b)
    assert not matches_now(PASSWORD + " ", a) and not matches_now("", a)


def test_the_same_password_typed_on_another_keyboard_matches():
    assert matches_now("cafe\u0301 au lait", hash_now("caf\u00e9 au lait"))


@pytest.mark.parametrize("stored", ["", "x", "scrypt$1$2$3", "md5$14$8$5$AAAA$AAAA"])
def test_a_damaged_hash_never_matches(stored):
    assert not matches_now(PASSWORD, stored)


@pytest.mark.parametrize(
    "password, ok",
    [("a" * 9, False), ("aaaaaaaaaaaa", False), (EMAIL.upper(), False), ("x1" * 101, False),
     ("a normal one", True), ("пароль-пароль", True)],
)  # fmt: skip
def test_password_rules(password, ok):
    assert (password_problem(password, EMAIL) is None) is ok


# ---- email addresses
def test_addresses_are_normalised():
    assert normalize_email("  Ana.B+x@Example.CO.uk ") == "ana.b+x@example.co.uk"


@pytest.mark.parametrize(
    "bad",
    ["ana", "ana@", "@x.com", "ana@x", "a b@x.com", "ana@x.com,eve@y.com", "ana@x.com\nBcc: e@y.z",
     "Ana <ana@x.com>", "ana@@x.com", "ana@-x.com", "ana@x..com", ".a@x.com", "a" * 250 + "@x.com"],
)  # fmt: skip
def test_anything_but_one_plain_address_is_refused(bad):
    with pytest.raises(AccountError):
        normalize_email(bad)


# ---- without email
def test_sign_up_sign_out_sign_in(open_site):
    site = open_site()
    assert site.me() == {"user": None}
    r = site.signup("Ana@Example.com")
    assert r.json() == {"status": "signed_in"}
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    me = site.me()
    assert me["user"]["email"] == EMAIL and "id" not in me["user"]
    assert me["plan"]["id"] == "free" and me["subscription"] is None
    assert me["largest_plan"] is False
    assert me["usage"]["claims_used"] == 0 and me["usage"]["claims_remaining"] == 30
    assert me["usage"]["claims_held"] == 0

    assert site.post("/auth/logout").json() == {"status": "signed_out"}
    assert site.me() == {"user": None}
    assert site.login(EMAIL.upper()).json() == {"status": "signed_in"}
    assert site.me()["user"]["email"] == EMAIL


def test_the_cookie_is_secure_behind_an_https_proxy(open_site):
    r = open_site().signup(**{"X-Forwarded-Proto": "https"})
    assert "; secure" in r.headers["set-cookie"].lower()


def test_sessions_and_passwords_are_stored_hashed(open_site):
    site = open_site()
    site.signup()
    token = site.client.cookies["verity_session"]
    [(stored,)] = site.db(site.store.db.all, "SELECT token_hash FROM sessions")
    [(password_hash,)] = site.db(site.store.db.all, "SELECT password_hash FROM users")
    assert token not in stored and PASSWORD not in password_hash


def test_an_address_can_have_one_account(open_site):
    site = open_site()
    site.signup()
    r = site.signup(password=NEW_PASSWORD, client=site.browser())
    assert r.status_code == 409
    assert site.login(password=NEW_PASSWORD).status_code == 401  # nothing was changed


@pytest.mark.parametrize("email, password", [("nope", PASSWORD), (EMAIL, "short")])
def test_bad_sign_ups_explain_why_and_do_not_use_up_attempts(open_site, email, password):
    site = open_site(signups_per_ip_per_day=1)
    for _ in range(3):
        r = site.signup(email, password)
        assert r.status_code == 400 and len(r.json()["detail"]) > 20
    assert site.signup().status_code == 200


def test_sign_ups_per_address_are_limited(open_site):
    site = open_site(signups_per_ip_per_day=2)
    codes = [site.signup(f"u{i}@x.com", client=site.browser()).status_code for i in range(3)]
    assert codes == [200, 200, 429]
    assert site.signup("u9@x.com", ip="2.2.2.2").status_code == 200


def test_wrong_password_and_unknown_address_look_the_same(open_site):
    site = open_site()
    site.signup()
    other = site.browser()
    wrong = site.login(password="wrong password", client=other)
    unknown = site.login("nobody@example.com", client=other)
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json())
    assert wrong.status_code == 401


def test_password_guessing_is_stopped_for_the_address_only(open_site):
    site = open_site()
    site.signup()
    site.signup("bob@example.com", client=site.browser())
    guesser = site.browser()
    codes = [site.login(password=f"guess {i}", client=guesser, ip=f"9.9.9.{i}").status_code
             for i in range(12)]  # fmt: skip
    assert codes == [401] * 10 + [429] * 2
    blocked = site.login(client=guesser, ip="8.8.8.8")  # even the right password must wait
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0
    assert site.login("bob@example.com", client=site.browser()).status_code == 200
    assert site.me()["user"]  # the owner's open session keeps working


def test_sign_ins_per_ip_are_limited(open_site):
    site = open_site()
    codes = [site.login(f"u{i}@x.com").status_code for i in range(41)]
    assert codes == [401] * 40 + [429]


def test_sessions_expire(open_site):
    site = open_site(session_days=30)
    site.signup()
    now = site.store.now()
    site.set_time(now + timedelta(days=29))
    assert site.me()["user"]
    site.set_time(now + timedelta(days=31))
    assert site.me() == {"user": None}
    site.db(site.store.sweep)
    assert site.db(site.store.db.all, "SELECT * FROM sessions") == []


def test_every_change_needs_the_header(open_site):
    site = open_site()
    site.signup()
    for method, path, body in [
        ("POST", "/auth/logout", {}),
        ("POST", "/auth/login", {"email": EMAIL, "password": PASSWORD}),
        ("POST", "/account/password", {"current_password": PASSWORD, "new_password": "x" * 12}),
        ("POST", "/account/keys", {"name": "x"}),
        ("DELETE", "/account/keys/x", None),
        ("DELETE", "/account", {"password": PASSWORD}),
    ]:
        r = site.client.request(method, f"/api{path}", json=body)
        assert r.status_code == 403, path
    assert site.me()["user"]


@pytest.mark.parametrize("path", ["/account/checks", "/account/keys"])
def test_the_account_needs_a_session(open_site, path):
    site = open_site()
    assert site.get(path).status_code == 401
    site.client.cookies.set("verity_session", "made-up")
    assert site.get(path).status_code == 401


def test_accounts_can_be_switched_off(open_site):
    site = open_site(accounts_enabled=False)
    assert site.get("/health").json()["accounts"] is False
    assert site.me() == {"user": None}
    assert site.signup().status_code == 404 and site.get("/account/keys").status_code == 404
    assert site.check().status_code == 202


@pytest.mark.parametrize("body", [{}, {"email": EMAIL}, {"email": 1, "password": []}])
def test_bad_bodies_are_refused(open_site, body):
    assert open_site().post("/auth/login", body).status_code == 400


def test_text_that_is_not_valid_unicode_is_refused(open_site):
    site = open_site()
    raw = b'{"email": "ana@example.com", "password": "\\ud800 broken text"}'
    for path in ("signup", "login"):
        r = site.client.post(f"/api/auth/{path}", content=raw,
                             headers={**OURS, "Content-Type": "application/json"})  # fmt: skip
        assert r.status_code == 400


# ---- checks of a member
def test_member_checks_count_for_the_member_and_show_in_the_history(open_site):
    site = open_site(daily_check_cap=1)
    site.signup()
    ids = [site.check().json()["id"] for _ in range(2)]  # the visitors' cap does not apply
    usage = site.me()["usage"]
    assert (usage["claims_used"], usage["checks_today"]) == (2, 2)
    history = site.get("/account/checks").json()
    assert {c["id"] for c in history} == set(ids) and history[0]["labels"] == ["FALSE"]
    assert site.browser().get(f"/api/checks/{ids[0]}").status_code == 200  # can be shared
    assert "user" not in site.get(f"/checks/{ids[0]}").json()

    stranger = site.browser()
    assert site.check(client=stranger).status_code == 202
    assert site.check(client=stranger).status_code == 429
    assert len(site.get("/account/checks").json()) == 2


def test_a_check_without_the_header_is_a_visitors(open_site):
    site = open_site()
    site.signup()
    assert site.client.post("/api/checks", json={"text": GOOD_TEXT}).status_code == 202
    assert site.me()["usage"]["claims_used"] == 0


def test_a_member_stops_at_the_plans_claims(open_site):
    site = open_site(rate_limit_per_ip=1)
    site.signup()
    [(user_id,)] = site.db(site.store.db.all, "SELECT id FROM users")
    site.db(
        site.store.db.run,
        "INSERT INTO usage_counters (scope, period, amount) VALUES (?, ?, 29)",
        (f"claims:user:{user_id}", site.me()["usage"]["month"]),
    )
    assert site.check().status_code == 202
    r = site.check()
    assert r.status_code == 429 and "30 claims" in r.json()["detail"]
    assert site.me()["usage"]["claims_remaining"] == 0


# ---- API keys of an account
def test_api_keys_share_the_accounts_plan(open_site):
    site = open_site()
    site.signup()
    r = site.post("/account/keys", {"name": "  My   app "})
    assert r.status_code == 201 and r.json()["name"] == "My app"
    key = r.json()["key"]
    [listed] = site.get("/account/keys").json()
    assert set(listed) == {"id", "name", "prefix", "created_at"} and key.startswith(
        listed["prefix"]
    )
    again = site.post("/account/keys", {"name": "second"})
    assert again.status_code == 409 and "1 API key." in again.json()["detail"]

    bearer = {"Authorization": f"Bearer {key}"}
    r = site.client.post("/v1/checks?wait=true", json={"text": GOOD_TEXT}, headers=bearer)
    assert r.status_code == 200, r.text
    check_id = r.json()["id"]
    usage = site.client.get("/v1/usage", headers=bearer).json()
    assert (usage["monthly_claims"], usage["claims_used"]) == (30, 1)
    assert site.me()["usage"]["claims_used"] == 1
    # the owner can open it from the history; nobody else can
    assert site.get("/account/checks").json()[0]["id"] == check_id
    assert site.get(f"/checks/{check_id}").status_code == 200
    assert site.browser().get(f"/api/checks/{check_id}").status_code == 404
    assert site.browser().get(f"/api/checks/{check_id}/events").status_code == 404

    assert site.delete(f"/account/keys/{listed['id']}").json() == {"status": "revoked"}
    assert site.delete(f"/account/keys/{listed['id']}").status_code == 404
    assert site.client.get("/v1/usage", headers=bearer).status_code == 401
    assert site.post("/account/keys", {"name": "second"}).status_code == 201


def test_keys_of_others_cannot_be_revoked_or_seen(open_site):
    site = open_site()
    site.client.post("/api/admin/keys", json={"name": "Partner"}, headers=ADMIN_HEADERS)
    [partner] = site.client.get("/api/admin/keys", headers=ADMIN_HEADERS).json()
    site.signup()
    assert site.get("/account/keys").json() == []
    assert site.delete(f"/account/keys/{partner['id']}").status_code == 404


async def test_two_requests_cannot_both_create_the_last_key(any_store):
    import asyncio

    from app.accounts import Accounts, User
    from app.plans import plan_or_free

    acc = Accounts(any_store, make_plain_settings())
    await any_store.db.run(
        "INSERT INTO users (id, email, password_hash, created_at) VALUES ('u', 'e', 'p', 'c')"
    )
    await any_store.db.run(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        ("s", "u", "c", "9999"),
    )
    user = User("u", "e", "c", None, session="s")
    results = await asyncio.gather(
        *(acc.create_key(user, f"k{i}", plan_or_free(None)) for i in range(6)),
        return_exceptions=True,
    )
    assert sum(isinstance(r, tuple) for r in results) == 1
    assert len(await any_store.list_api_keys("u")) == 1


# ---- changing and deleting the account
def test_changing_the_password_signs_out_other_devices(open_site):
    site = open_site()
    site.signup()
    phone = site.browser()
    site.login(client=phone)
    body = {"current_password": "not this one", "new_password": NEW_PASSWORD}
    assert site.post("/account/password", body).status_code == 401
    weak = {"current_password": PASSWORD, "new_password": "short"}
    assert site.post("/account/password", weak).status_code == 400
    assert site.me(phone)["user"]
    body["current_password"] = PASSWORD
    site.post("/account/keys", {"name": "app"})
    changed = site.post("/account/password", body).json()
    assert changed == {"status": "changed", "active_keys": 1}  # the page mentions the key
    assert site.me()["user"] and site.me(phone) == {"user": None}
    assert site.login(client=phone).status_code == 401
    assert site.login(password=NEW_PASSWORD, client=phone).status_code == 200


def test_deleting_the_account_removes_what_it_stored(open_site):
    site = open_site()
    site.signup()
    check_id = site.check().json()["id"]
    key = site.post("/account/keys", {"name": "app"}).json()["key"]
    assert site.delete("/account", {"password": "not this one"}).status_code == 401
    assert site.delete("/account", {"password": PASSWORD}).json() == {"status": "deleted"}
    assert site.me() == {"user": None}
    assert site.get(f"/checks/{check_id}").status_code == 404
    bearer = {"Authorization": f"Bearer {key}"}
    assert site.client.get("/v1/usage", headers=bearer).status_code == 401
    for table in ("users", "sessions", "api_keys", "email_tokens"):
        assert site.db(site.store.db.all, f"SELECT * FROM {table}") == [], table
    assert site.login().status_code == 401
    assert site.signup().status_code == 200


# ---- with email
def test_a_new_account_gets_its_password_from_the_emailed_link(open_site):
    site = open_site(mailbox=Mailbox())
    r = site.post("/auth/signup", {"email": EMAIL})
    assert r.json() == {"status": "check_email"} and "set-cookie" not in r.headers
    [(to, subject, text)] = site.mail.sent
    assert to == EMAIL and "Finish" in subject and "24 hours" in text
    assert site.login(password="").status_code == 400  # there is no password yet
    assert site.login().status_code == 401
    r = site.choose_password()
    assert r.json() == {"status": "reset", "active_keys": 0} and site.me() == {"user": None}
    assert site.choose_password().status_code == 400  # a link works once
    assert site.login().status_code == 200


def test_signing_up_twice_reveals_nothing_and_changes_nothing(open_site):
    site = open_site(mailbox=Mailbox())
    first = site.signup()
    site.choose_password()
    again = site.signup(password=NEW_PASSWORD)  # someone else, who knows only the address
    assert (first.status_code, first.json()) == (again.status_code, again.json())
    assert "already" in site.mail.sent[-1][1]
    assert site.login(password=NEW_PASSWORD).status_code == 401
    assert site.login().status_code == 200


def test_only_the_owner_of_the_mailbox_can_set_a_password(open_site):
    """Whoever signs up first with someone else's address gains nothing, whichever of the
    emails the owner opens."""
    site = open_site(mailbox=Mailbox())
    for _ in range(4):  # also uses up the mails for this address
        site.signup(password="the squatters password")
        assert site.login(password="the squatters password").status_code == 401
    assert site.signup().json() == {"status": "check_email"}
    first, *_ = site.mail.tokens()
    assert site.choose_password(token=first).status_code == 200
    assert site.login(password="the squatters password").status_code == 401
    assert site.login().status_code == 200


def test_a_refused_sign_in_says_nothing_about_the_address(open_site):
    site = open_site(mailbox=Mailbox())
    site.signup("new@example.com")
    site.signup()
    site.choose_password()
    answers = {
        (r.status_code, r.json()["detail"])
        for r in (
            site.login("nobody@example.com", client=site.browser()),
            site.login("new@example.com", client=site.browser()),  # signed up, no password yet
            site.login(password="a wrong password", client=site.browser()),
        )
    }
    assert len(answers) == 1 and answers.pop()[0] == 401


def test_an_address_from_before_email_was_on_is_confirmed_by_a_link(open_site):
    """Until then anyone could have registered it, so its password, sessions and keys end."""
    site = open_site(mailbox=Mailbox())
    accounts = site.app.state.accounts
    accounts.mailer = None
    site.signup(password="the squatters password")
    key = site.post("/account/keys", {"name": "app"}).json()["key"]
    accounts.mailer = site.mail
    wrong = site.login(client=site.browser())
    unconfirmed = site.login(password="the squatters password", client=site.browser())
    assert (wrong.status_code, wrong.json()) == (unconfirmed.status_code, unconfirmed.json())
    site.forgot()
    assert site.choose_password().json() == {"status": "reset", "active_keys": 0}
    assert site.me() == {"user": None}
    bearer = {"Authorization": f"Bearer {key}"}
    assert site.client.get("/v1/usage", headers=bearer).status_code == 401
    assert site.login().status_code == 200


def test_password_reset(open_site):
    site = open_site(mailbox=Mailbox())
    site.signup()
    site.choose_password()
    site.login()
    site.post("/account/keys", {"name": "app"})
    other = site.browser()
    known = site.forgot(client=other)
    unknown = site.forgot("nobody@example.com", client=other)
    assert known.json() == unknown.json() == {"status": "check_email"}
    assert [to for to, *_ in site.mail.sent] == [EMAIL, EMAIL]
    weak = site.choose_password("short", client=other)
    assert weak.status_code == 400 and "characters" in weak.json()["detail"]
    # The page then says that one API key still works.
    good = site.choose_password(NEW_PASSWORD, client=other)
    assert good.json() == {"status": "reset", "active_keys": 1}
    assert site.me() == {"user": None}  # signed out everywhere
    assert site.choose_password(NEW_PASSWORD, client=other).status_code == 400
    assert site.login(password=NEW_PASSWORD).status_code == 200


def test_links_expire(open_site):
    site = open_site(mailbox=Mailbox())
    site.signup()
    now = site.store.now()
    site.set_time(now + timedelta(hours=24, minutes=1))
    assert site.choose_password().status_code == 400
    site.forgot()
    site.set_time(now + timedelta(hours=25, minutes=2))
    assert site.choose_password().status_code == 400


def test_a_thief_with_the_password_cannot_stop_the_owners_reset(open_site):
    site = open_site(mailbox=Mailbox())
    site.signup()
    site.choose_password()
    thief = site.browser()
    site.login(client=thief)
    site.forgot()
    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    assert site.post("/account/password", body, client=thief).status_code == 200
    assert site.choose_password("the owners password").status_code == 200  # the link still works
    assert site.me(thief) == {"user": None}


def test_a_reset_beats_what_is_already_under_way(open_site, monkeypatch):
    """The old password was right when it was checked, but not any more when it is acted on."""
    site = open_site(mailbox=Mailbox())
    site.signup()
    site.choose_password()
    site.login()
    accounts, real = site.app.state.accounts, accounts_module.password_matches

    def reset_after_the_check(new_password):
        async def matches(*args):
            ok = await real(*args)
            monkeypatch.setattr(accounts_module, "password_matches", real)
            await accounts.reset(site.mail.tokens()[-1], new_password)
            return ok

        monkeypatch.setattr(accounts_module, "password_matches", matches)

    site.forgot()
    reset_after_the_check("the owners password")
    r = site.login(client=site.browser())
    assert r.status_code == 401 and "set-cookie" not in r.headers

    site.login(password="the owners password")
    site.forgot()
    reset_after_the_check("the owners next one")
    body = {"current_password": "the owners password", "new_password": NEW_PASSWORD}
    assert site.post("/account/password", body).status_code == 401
    assert site.login(password=NEW_PASSWORD).status_code == 401
    assert site.login(password="the owners next one").status_code == 200


def test_nobody_can_flood_a_mailbox(open_site):
    site = open_site(mailbox=Mailbox())
    site.signup()
    for i in range(6):
        assert site.forgot(ip=f"3.3.3.{i}").status_code == 200
    assert len(site.mail.sent) == 3
    codes = [site.forgot(f"u{i}@x.com").status_code for i in range(11)]
    assert codes == [200] * 10 + [429]


def test_asking_for_links_counts_the_same_for_an_unknown_address(open_site):
    """Or signing up would send no mail for a known address and one for an unknown one, and the
    time that takes would tell which it is."""
    site = open_site(mailbox=Mailbox())
    for i in range(3):
        site.forgot("nobody@example.com", ip=f"3.3.3.{i}")
    site.signup("nobody@example.com")
    assert site.mail.sent == []


def test_a_broken_mail_server(open_site):
    site = open_site(mailbox=Mailbox())
    site.mail.broken = True
    r = site.signup()
    assert r.status_code == 502 and "email" in r.json()["detail"]
    # must look the same as for an address without an account
    assert site.forgot().status_code == 200
    site.mail.broken = False
    site.signup()  # trying again sends a link that lets them in
    assert site.choose_password().status_code == 200
    assert site.login().status_code == 200


def test_without_email_there_is_no_reset(open_site):
    site = open_site()
    assert site.get("/health").json()["email"] is False
    assert site.post("/auth/forgot", {"email": EMAIL}).status_code == 404


# ---- the mail client
def test_mails_that_were_not_sent_do_not_count(open_site):
    site = open_site(mailbox=Mailbox())
    site.mail.broken = True
    assert [site.signup().status_code for _ in range(4)] == [502] * 4
    site.mail.broken = False
    assert site.signup().json()["status"] == "check_email"
    assert len(site.mail.sent) == 1


class FakeSmtp:
    def __init__(self, log, fail=None):
        self.log, self.fail = log, fail

    def __call__(self, host, port, **kw):
        self.log.append(("connect", host, port))
        if self.fail:
            raise self.fail
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.log.append(("quit",))

    def starttls(self, context):
        self.log.append(("starttls", context.check_hostname))

    def login(self, user, password):
        self.log.append(("login", user, password))

    def send_message(self, message):
        self.log.append(("send", message))


def mail_settings(**kw):
    base = dict(smtp_host="mail.example", smtp_user="u", smtp_password="p",
                email_from="Verity <no-reply@verity.example>")  # fmt: skip
    return make_plain_settings(**(base | kw))


async def test_mail_is_sent_over_an_encrypted_connection(monkeypatch):
    log = []
    monkeypatch.setattr(mailer_module.smtplib, "SMTP", FakeSmtp(log))
    await SmtpMailer(mail_settings()).send(EMAIL, "Hello", "Text\n")
    assert [x[0] for x in log] == ["connect", "starttls", "login", "send", "quit"]
    assert log[1] == ("starttls", True)  # the certificate is checked
    message = log[3][1]
    assert message["To"] == EMAIL and message["From"] == "Verity <no-reply@verity.example>"
    assert message["Message-ID"].endswith("@verity.example>")
    assert message.get_content() == "Text\n"


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError(),
        ConnectionRefusedError(),
        smtplib.SMTPRecipientsRefused({EMAIL: (550, b"no")}),
    ],
)
async def test_mail_errors_do_not_name_the_recipient(monkeypatch, error):
    monkeypatch.setattr(mailer_module.smtplib, "SMTP_SSL", FakeSmtp([], fail=error))
    with pytest.raises(MailError) as e:
        await SmtpMailer(mail_settings(smtp_security="tls")).send(EMAIL, "Hello", "Text")
    assert EMAIL not in str(e.value)


async def test_a_mail_server_that_hangs_does_not_hold_up_the_site(monkeypatch):
    """SQLite queries run on asyncio's own threads. There are few, so mail must not use them."""
    release = threading.Event()

    class Hanging(FakeSmtp):
        def send_message(self, message):
            release.wait(5)

    monkeypatch.setattr(mailer_module.smtplib, "SMTP", Hanging([]))
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(1))
    mailer = SmtpMailer(mail_settings())
    sending = [asyncio.create_task(mailer.send(EMAIL, "Hello", "Text")) for _ in range(20)]
    await asyncio.sleep(0.05)
    assert await asyncio.wait_for(asyncio.to_thread(lambda: "free"), 1) == "free"
    assert not any(t.done() for t in sending)
    release.set()
    await asyncio.gather(*sending)


def test_https_is_read_from_the_first_proxy():
    from app.account_api import is_https

    def request(scheme, header=None):
        headers = {"x-forwarded-proto": header} if header else {}
        return SimpleNamespace(headers=headers, url=SimpleNamespace(scheme=scheme))

    assert is_https(request("https")) and is_https(request("http", "https, http"))
    assert not is_https(request("http")) and not is_https(request("https", "http"))


# ---- while an account is being deleted
def account_id(site) -> str:
    [(user_id,)] = site.db(site.store.db.all, "SELECT id FROM users")
    return user_id


async def test_nothing_is_left_behind_by_a_request_that_was_under_way(any_store, monkeypatch):
    monkeypatch.setattr("app.passwords.LOG_N", 4)
    accounts = Accounts(any_store, make_plain_settings())
    for i in range(12):
        token = await accounts.signup(f"u{i}@example.com", PASSWORD, f"1.1.1.{i}")
        user = await accounts.user_for(token)
        record = CheckRecord(id=f"c{i}", created_at="2026-12-22", status="queued",
                             input_type="text", input_preview="private")  # fmt: skip
        quota = member_quota(accounts.settings, user.id, load_plans()["free"])
        jobs = [
            any_store.admit(record, quota, 3),
            accounts.create_key(user, "app", load_plans()["free"]),
            accounts.delete(user),
        ]
        await asyncio.gather(*jobs[i % 3 :], *jobs[: i % 3], return_exceptions=True)
        left = await any_store.db.one("SELECT COUNT(*) FROM users WHERE id = ?", (user.id,))
        checks = await any_store.db.one("SELECT COUNT(*) FROM checks")
        keys = await any_store.db.one("SELECT COUNT(*) FROM api_keys")
        if left[0]:  # the check came first, so the account could not be deleted yet
            assert checks[0] == 1
            await any_store.fail_unfinished()
            await accounts.delete(user)
        else:
            assert (checks[0], keys[0]) == (0, 0)


async def test_a_deleted_account_gets_no_new_check_or_key(any_store, monkeypatch):
    monkeypatch.setattr("app.passwords.LOG_N", 4)
    accounts = Accounts(any_store, make_plain_settings())
    user = await accounts.user_for(await accounts.signup(EMAIL, PASSWORD, "1.1.1.1"))
    await accounts.delete(user)
    record = CheckRecord(id="c", created_at="2026-12-22", status="queued", input_type="text",
                         input_preview="private")  # fmt: skip
    with pytest.raises(Refused) as refused:
        quota = member_quota(accounts.settings, user.id, load_plans()["free"])
        await any_store.admit(record, quota, 3)
    assert refused.value.status == 401 and refused.value.headers == {}
    with pytest.raises(AccountError) as error:
        await accounts.create_key(user, "app", load_plans()["free"])
    assert error.value.status == 401
    assert await any_store.get_check("c") is None and await any_store.list_api_keys() == []


async def test_a_password_reset_leaves_no_key_behind(any_store, monkeypatch):
    """A thief who is signed in could keep one, made while the owner chooses a new password."""
    monkeypatch.setattr("app.passwords.LOG_N", 4)
    accounts = Accounts(any_store, make_plain_settings())
    token = await accounts.signup(EMAIL, PASSWORD, "1.1.1.1")
    thief = await accounts.user_for(token)
    await any_store.db.run("DELETE FROM sessions")  # as a reset does
    with pytest.raises(AccountError) as error:
        await accounts.create_key(thief, "app", load_plans()["free"])
    assert error.value.status == 401 and "no longer signed in" in error.value.message
    assert await any_store.list_api_keys() == []


def test_a_check_that_died_does_not_block_deleting_the_account(open_site):
    site = open_site()
    site.signup()
    record = CheckRecord(id="c", created_at="2026-12-22", status="running", input_type="text",
                         input_preview="x")  # fmt: skip
    quota = member_quota(site.app.state.settings, account_id(site), load_plans()["free"])
    site.db(site.store.admit, record, quota, 3)
    assert site.delete("/account", {"password": PASSWORD}).status_code == 409
    now = site.store.now()
    site.set_time(now + timedelta(seconds=301))
    assert site.delete("/account", {"password": PASSWORD}).status_code == 200
