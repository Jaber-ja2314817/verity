"""Helpers for tests that use the website's HTTP API with accounts."""

import asyncio
import re
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from test_api import GOOD_TEXT
from test_v1_api import ADMIN, Recorder

from app.mailer import MailError
from app.main import create_app

OURS = {"X-Requested-With": "verity"}
PASSWORD = "correct horse battery"
EMAIL = "ana@example.com"


class Mailbox:
    """Stands in for the mail server."""

    def __init__(self):
        self.sent: list[tuple[str, str, str]] = []
        self.broken = False

    async def send(self, to: str, subject: str, text: str) -> None:
        if self.broken:
            raise MailError("SMTPServerDisconnected")
        self.sent.append((to, subject, text))

    def tokens(self) -> list[str]:
        """The tokens of all links that let someone choose a password, oldest first."""
        link = re.compile(r"https://verity\.example/reset-password#token=(\S+)")
        return [m[1] for _, _, text in self.sent if (m := link.search(text))]


class Site:
    """One running app and a browser (cookies are kept between calls)."""

    def __init__(self, settings, fake_llm, fake_search, mailbox=None, paddle=None):
        self.mail = mailbox
        self.runs = Recorder()
        self.app = create_app(
            settings, llm=fake_llm, search=fake_search, run_check=self.runs,
            mailer=mailbox, paddle=paddle,
        )  # fmt: skip
        self.client = TestClient(self.app)

    @property
    def store(self):
        return self.app.state.store

    def db(self, fn, *args):
        """Run a store coroutine on the app's event loop."""
        return self.client.portal.call(fn, *args)

    def set_time(self, now: datetime) -> None:
        self.store.now = lambda: now.astimezone(UTC)

    def browser(self) -> TestClient:
        """Another device: the same app, no cookies."""
        other = TestClient(self.app)
        other.portal = self.client.portal
        return other

    def post(self, path: str, body: dict | None = None, *, client=None, ip="1.1.1.1", **headers):
        return (client or self.client).post(
            f"/api{path}", json=body or {}, headers={**OURS, "X-Forwarded-For": ip, **headers}
        )

    def delete(self, path: str, body: dict | None = None):
        return self.client.request("DELETE", f"/api{path}", json=body, headers=OURS)

    def get(self, path: str, client=None):
        return (client or self.client).get(f"/api{path}")

    def signup(self, email: str = EMAIL, password: str = PASSWORD, **kw):
        return self.post("/auth/signup", {"email": email, "password": password}, **kw)

    def login(self, email: str = EMAIL, password: str = PASSWORD, **kw):
        return self.post("/auth/login", {"email": email, "password": password}, **kw)

    def forgot(self, email: str = EMAIL, **kw):
        r = self.post("/auth/forgot", {"email": email}, **kw)

        async def all_sent():
            await asyncio.gather(*self.app.state.accounts.sending)

        self.db(all_sent)  # the mail is sent after the answer
        return r

    def choose_password(self, password: str = PASSWORD, token: str | None = None, **kw):
        """Follow a link from an email, by default the newest one."""
        body = {"token": token or self.mail.tokens()[-1], "password": password}
        return self.post("/auth/reset", body, **kw)

    def me(self, client=None) -> dict:
        r = self.get("/me", client)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        return r.json()

    def check(self, client=None, **headers):
        """Start a check and wait until it has ended."""
        r = self.post("/checks", {"text": GOOD_TEXT}, client=client, **headers)

        async def all_ended():
            await asyncio.gather(*self.app.state.tasks)

        self.db(all_ended)
        return r


ADMIN_HEADERS = {"Authorization": f"Bearer {ADMIN}"}
