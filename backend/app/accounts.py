"""Accounts: sign-up, sign-in, sessions, email links and the account's own API keys.

Sessions are random tokens in an httpOnly cookie; the database keeps only their hashes, like the
API keys. Whether an email address has an account is never revealed while email is switched on.
"""

import asyncio
import hashlib
import logging
import re
import secrets
import time
from dataclasses import dataclass
from datetime import timedelta

from .apikeys import LISTED_PREFIX_CHARS, ApiKey, new_key
from .config import Settings
from .mailer import Mailer, MailError
from .passwords import hash_password, password_matches, password_problem
from .plans import Plan
from .store import Store, new_id
from .usage import user_owner

log = logging.getLogger("verity")

# One plain address: no spaces, commas or brackets that could smuggle in a second recipient.
EMAIL = re.compile(
    r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]([a-z0-9-]{0,61}[a-z0-9])"
)
EMAIL_MAX_CHARS = 254

VERIFY_HOURS, RESET_HOURS = 24, 1
MINUTES_15, HOUR, DAY = 900, 3600, 86400
LOGINS_PER_ADDRESS, LOGINS_PER_IP = 10, 40  # in 15 minutes
MAILS_PER_ADDRESS, MAILS_PER_IP = 3, 10  # per hour
FORGOT_SECONDS = 3.0  # the answer takes this long whether or not a mail had to be sent

WRONG_LOGIN = "Wrong email or password."
UNCONFIRMED = "Confirm your email address first. We have sent you a new link."
BAD_LINK = "This link is invalid or has expired. Please request a new one."
TOO_MANY = "Too many attempts. Please wait and try again."
MAIL_FAILED = "We couldn't send the email. Please try again in a few minutes."


class AccountError(Exception):
    """A request about an account was refused. `message` is safe to show."""

    def __init__(self, status: int, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.retry_after = retry_after


@dataclass(frozen=True)
class User:
    id: str
    email: str
    created_at: str
    email_verified_at: str | None


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def normalize_email(raw: str) -> str:
    email = raw.strip().lower()
    if len(email) > EMAIL_MAX_CHARS or not EMAIL.fullmatch(email):
        raise AccountError(400, "Please enter a valid email address.")
    return email


class Accounts:
    def __init__(self, store: Store, settings: Settings, mailer: Mailer | None = None):
        self.store = store
        self.settings = settings
        self.mailer = mailer  # None: email is off

    # ---- sign-up and sign-in ----
    async def signup(self, raw_email: str, password: str, ip: str) -> str | None:
        """Create an account. Returns a session token, or None when an email was sent instead."""
        email = normalize_email(raw_email)
        if problem := password_problem(password, email):
            raise AccountError(400, problem)
        await self._limit(f"signup:{ip}", self.settings.signups_per_ip_per_day, DAY)
        password_hash = await hash_password(password)
        now = self.store.now().isoformat()
        user_id = new_id()
        created = await self.store.db.run(
            "INSERT INTO users (id, email, password_hash, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (email) DO NOTHING",
            (user_id, email, password_hash, now),
        )
        if created and self.mailer is None:
            return await self._start_session(user_id)
        if not created and self.mailer is None:
            raise AccountError(409, "This address already has an account. Please sign in.")
        if created:
            await self._send_verify(user_id, email)
        else:
            # The password typed now is ignored: only the owner of the mailbox may set one.
            await self._send_exists(email)
        return None

    async def login(self, raw_email: str, password: str, ip: str) -> str:
        """Returns a session token."""
        email = raw_email.strip().lower()
        address = f"login:{_hash(email)[:32]}"
        # Counted before the password is checked, so parallel guesses cannot slip past.
        await self._limit(f"login-ip:{ip}", LOGINS_PER_IP, MINUTES_15)
        await self._limit(address, LOGINS_PER_ADDRESS, MINUTES_15)
        row = await self.store.db.one(
            "SELECT id, password_hash, email_verified_at FROM users WHERE email = ?", (email,)
        )
        if not await password_matches(password[:1000], row[1] if row else None):
            raise AccountError(401, WRONG_LOGIN)
        assert row is not None  # password_matches is False without an account
        await self.store.clear_hits(address)
        if self.mailer is not None and row[2] is None:
            try:
                await self._send_verify(row[0], email)
            except AccountError:  # the page offers to try again
                pass
            raise AccountError(403, UNCONFIRMED)
        return await self._start_session(row[0])

    async def logout(self, token: str | None) -> None:
        if token:
            await self.store.db.run("DELETE FROM sessions WHERE token_hash = ?", (_hash(token),))

    async def user_for(self, token: str | None) -> User | None:
        """The signed-in user, or None for a missing, unknown or expired session."""
        if not token:
            return None
        row = await self.store.db.one(
            "SELECT u.id, u.email, u.created_at, u.email_verified_at FROM sessions s "
            "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
            (_hash(token), self.store.now().isoformat()),
        )
        return User(*row) if row else None

    async def _start_session(self, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        now = self.store.now()
        expires = now + timedelta(days=self.settings.session_days)
        await self.store.db.run(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) "
            "VALUES (?, ?, ?, ?)",
            (_hash(token), user_id, now.isoformat(), expires.isoformat()),
        )
        return token

    # ---- email links ----
    async def verify(self, token: str) -> None:
        async with self.store.db.tx() as tx:
            user_id = await self._use_link(tx, token, "verify")
            await self._mark_verified(tx, user_id)

    async def forgot(self, raw_email: str, ip: str) -> None:
        """Send a reset link if the address has an account. The caller learns nothing."""
        if self.mailer is None:
            raise AccountError(404, "Not found.")
        email = normalize_email(raw_email)
        await self._limit(f"mail-ip:{ip}", MAILS_PER_IP, HOUR)
        started = time.monotonic()
        row = await self.store.db.one("SELECT id FROM users WHERE email = ?", (email,))
        if row:
            try:
                await self._send_reset(row[0], email)
            except AccountError:
                pass  # logged; telling the caller would reveal that the account exists
        await asyncio.sleep(max(0.0, FORGOT_SECONDS - (time.monotonic() - started)))

    async def reset(self, token: str, password: str) -> None:
        """Set a new password from an emailed link and sign out every device."""
        link = await self.store.db.one(
            "SELECT u.email FROM email_tokens t JOIN users u ON u.id = t.user_id "
            "WHERE t.token_hash = ? AND t.kind = 'reset' AND t.expires_at > ?",
            (_hash(token), self.store.now().isoformat()),
        )
        if link is None:
            raise AccountError(400, BAD_LINK)
        # Before the link is used up, so a rejected password can be corrected.
        if problem := password_problem(password, link[0]):
            raise AccountError(400, problem)
        password_hash = await hash_password(password)
        async with self.store.db.tx() as tx:
            user_id = await self._use_link(tx, token, "reset")
            await self._mark_verified(tx, user_id)  # the link proved they own the mailbox
            await tx.run(
                "UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id)
            )
            await tx.run("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            await tx.run("DELETE FROM email_tokens WHERE user_id = ?", (user_id,))
        await self.store.clear_hits(f"login:{_hash(link[0])[:32]}")

    async def _use_link(self, tx, token: str, kind: str) -> str:
        """Each link works once."""
        row = await tx.one(
            "DELETE FROM email_tokens WHERE token_hash = ? AND kind = ? AND expires_at > ? "
            "RETURNING user_id",
            (_hash(token), kind, self.store.now().isoformat()),
        )
        if row is None:
            raise AccountError(400, BAD_LINK)
        return row[0]

    async def _mark_verified(self, tx, user_id: str) -> None:
        await tx.run(
            "UPDATE users SET email_verified_at = COALESCE(email_verified_at, ?) WHERE id = ?",
            (self.store.now().isoformat(), user_id),
        )

    async def _link(self, user_id: str, kind: str, page: str, hours: int) -> str:
        token = secrets.token_urlsafe(32)
        expires = self.store.now() + timedelta(hours=hours)
        await self.store.db.run(
            "INSERT INTO email_tokens (token_hash, user_id, kind, expires_at) VALUES (?, ?, ?, ?)",
            (_hash(token), user_id, kind, expires.isoformat()),
        )
        # After '#', so the token is never sent to a server or written to its logs.
        return f"{self.settings.public_url}/{page}#token={token}"

    async def _send_verify(self, user_id: str, email: str) -> None:
        if not await self._may_mail(email):
            return
        link = await self._link(user_id, "verify", "verify-email", VERIFY_HOURS)
        await self._send(
            email,
            "Confirm your email address for Verity",
            f"Open this link to confirm your address:\n\n{link}\n\nIt works for "
            f"{VERIFY_HOURS} hours. If you did not sign up for Verity, ignore this email.\n",
        )

    async def _send_reset(self, user_id: str, email: str) -> None:
        if not await self._may_mail(email):
            return
        link = await self._link(user_id, "reset", "reset-password", RESET_HOURS)
        await self._send(
            email,
            "Reset your Verity password",
            f"Open this link to choose a new password:\n\n{link}\n\nIt works for "
            f"{RESET_HOURS} hour. If you did not ask for it, ignore this email: your password "
            "stays as it is.\n",
        )

    async def _send_exists(self, email: str) -> None:
        row = await self.store.db.one("SELECT id FROM users WHERE email = ?", (email,))
        if row is None or not await self._may_mail(email):
            return
        link = await self._link(row[0], "reset", "reset-password", RESET_HOURS)
        await self._send(
            email,
            "You already have a Verity account",
            "Someone, probably you, tried to sign up with this address. It already has an "
            f"account, so nothing was changed.\n\nSign in: {self.settings.public_url}/login\n\n"
            f"To choose a new password, open this link within {RESET_HOURS} hour:\n\n{link}\n\n"
            "If this was not you, ignore this email.\n",
        )

    async def _may_mail(self, email: str) -> bool:
        """Nobody can use Verity to flood a mailbox. The answer to the caller stays the same."""
        bucket = f"mail:{_hash(email)[:32]}"
        return await self.store.hit(bucket, MAILS_PER_ADDRESS, HOUR) is None

    async def _send(self, to: str, subject: str, text: str) -> None:
        assert self.mailer is not None
        try:
            await self.mailer.send(to, subject, text)
        except MailError as e:
            log.error("could not send an email: %s", e)
            raise AccountError(502, MAIL_FAILED) from None

    # ---- a signed-in account ----
    async def change_password(self, user: User, current: str, new: str, keep: str) -> None:
        """Sets the password and signs out every device except the one holding `keep`."""
        await self.confirm_password(user, current)
        if problem := password_problem(new, user.email):
            raise AccountError(400, problem)
        password_hash = await hash_password(new)
        async with self.store.db.tx() as tx:
            await tx.run(
                "UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user.id)
            )
            await tx.run(
                "DELETE FROM sessions WHERE user_id = ? AND token_hash <> ?",
                (user.id, _hash(keep)),
            )
            await tx.run("DELETE FROM email_tokens WHERE user_id = ?", (user.id,))

    async def confirm_password(self, user: User, password: str) -> None:
        bucket = f"confirm:{user.id}"
        await self._limit(bucket, LOGINS_PER_ADDRESS, MINUTES_15)
        row = await self.store.db.one("SELECT password_hash FROM users WHERE id = ?", (user.id,))
        if not await password_matches(password[:1000], row[0] if row else None):
            raise AccountError(401, "Wrong password.")
        await self.store.clear_hits(bucket)

    async def delete(self, user: User) -> None:
        """Delete the account with its checks, keys and sessions. The caller has confirmed the
        password and that no subscription is running."""
        owner = user_owner(user.id)
        async with self.store.db.tx() as tx:
            running = await tx.one(
                "SELECT id FROM checks WHERE owner = ? AND status IN ('queued', 'running')",
                (owner,),
            )
            if running:  # it would be saved again when it ends
                raise AccountError(409, "A check is still running. Try again when it has ended.")
            await tx.run("DELETE FROM checks WHERE owner = ?", (owner,))
            for table in ("api_keys", "sessions", "email_tokens"):
                await tx.run(f"DELETE FROM {table} WHERE user_id = ?", (user.id,))
            await tx.run("DELETE FROM users WHERE id = ?", (user.id,))

    async def create_key(self, user: User, name: str, plan: Plan) -> tuple[ApiKey, str]:
        """Returns the key and its plaintext, which is shown once."""
        plaintext, key_hash = new_key()
        key = ApiKey(
            id=new_id(), name=name, prefix=plaintext[:LISTED_PREFIX_CHARS],
            created_at=self.store.now().isoformat(), rate_per_minute=plan.rate_per_minute,
            daily_quota=plan.daily_checks, monthly_claims=plan.monthly_claims, user_id=user.id,
        )  # fmt: skip
        async with self.store.db.tx() as tx:
            # Locks the account's row, so two requests cannot both create the last allowed key.
            await tx.run("UPDATE users SET id = id WHERE id = ?", (user.id,))
            row = await tx.one(
                "SELECT COUNT(*) FROM api_keys WHERE user_id = ? AND revoked_at IS NULL",
                (user.id,),
            )
            if row and row[0] >= plan.api_keys:
                keys = "key" if plan.api_keys == 1 else "keys"
                raise AccountError(
                    409,
                    f"Your plan includes {plan.api_keys} API {keys}. Revoke one to create another.",
                )
            await self.store.create_api_key(key, key_hash, tx)
        return key, plaintext

    async def _limit(self, bucket: str, limit: int, window_s: float) -> None:
        wait = await self.store.hit(bucket, limit, window_s)
        if wait is not None:
            raise AccountError(429, TOO_MANY, retry_after=wait)
