"""Helpers for tests that use the website's HTTP API with accounts."""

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

    def token(self, page: str) -> str:
        """The token in the newest email that links to this page."""
        for _, _, text in reversed(self.sent):
            if m := re.search(rf"https://verity\.example/{page}#token=(\S+)", text):
                return m[1]
        raise AssertionError(f"no {page} link was sent")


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

    def me(self, client=None) -> dict:
        r = self.get("/me", client)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        return r.json()

    def check(self, client=None, **headers):
        return self.post("/checks", {"text": GOOD_TEXT}, client=client, **headers)


ADMIN_HEADERS = {"Authorization": f"Bearer {ADMIN}"}
