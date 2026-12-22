"""Accounts: sign-up, sign-in, sessions, email links and the account's own API keys.

With email on, an account gets its password from a link sent to its address, when it is new and
when the password is forgotten: only the owner of the mailbox can set one.

Sessions are random tokens in an httpOnly cookie; the database keeps only their hashes, like the
API keys. Whether an email address has an account is never revealed while email is switched on.
"""

import asyncio
import hashlib
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta

from .apikeys import LISTED_PREFIX_CHARS, ApiKey, new_key
from .config import Settings
from .db import Tx
from .mailer import Mailer, MailError
from .passwords import hash_password, password_matches, password_problem
from .plans import Plan
from .store import STALE_AFTER_S, Store, new_id
from .usage import NO_ACCOUNT_MESSAGE, user_owner

log = logging.getLogger("verity")

# One plain address: no spaces, commas or brackets that could smuggle in a second recipient.
EMAIL = re.compile(
    r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]([a-z0-9-]{0,61}[a-z0-9])"
)
EMAIL_MAX_CHARS = 254

WELCOME_HOURS, RESET_HOURS = 24, 1
MINUTES_15, HOUR, DAY = 900, 3600, 86400
LOGINS_PER_ADDRESS, LOGINS_PER_IP = 10, 40  # in 15 minutes
MAILS_PER_ADDRESS, MAILS_PER_IP = 3, 10  # per hour
FORGOT_SECONDS = 3.0  # the answer takes this long, whether or not there is a mail to send

NO_PASSWORD = ""  # stored until the owner of the mailbox has chosen one; it matches nothing

WRONG_LOGIN = "Wrong email or password."
WRONG_LOGIN_EMAIL = (
    "Wrong email or password. If you haven't chosen a password yet, open the link in our email. "
    '"Forgot password" sends a new one.'
)
BAD_LINK = "This link is invalid or has expired. Please request a new one."
TOO_MANY = "Too many attempts. Please wait and try again."
SIGNED_OUT = "You are no longer signed in. Sign in again to continue."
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
    session: str  # the hash of the session they are signed in with


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _mail_bucket(email: str) -> str:
    return f"mail:{_hash(email)[:32]}"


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
        self.sending: set[asyncio.Task] = set()  # password links on their way

    # ---- sign-up and sign-in ----
    async def signup(self, raw_email: str, password: str | None, ip: str) -> str | None:
        """Without email: create the account and return a session token. With email: send a link
        to choose the password, and return None. The password is not taken here then, or someone
        could register another person's address and wait for that person to confirm it."""
        email = normalize_email(raw_email)
        if self.mailer is None:
            return await self._signup_with_password(email, password or "", ip)
        await self._limit(f"signup:{ip}", self.settings.signups_per_ip_per_day, DAY)
        await self._add_user(email, NO_PASSWORD)
        row = await self.store.db.one(
            "SELECT id, email_verified_at FROM users WHERE email = ?", (email,)
        )
        if row is None:  # deleted at this very moment
            raise AccountError(502, MAIL_FAILED)
        if await self._may_mail(email):
            try:
                await (self._send_exists if row[1] else self._send_welcome)(row[0], email)
            except AccountError:  # nothing arrived, so it does not count
                await self.store.take_back_hit(_mail_bucket(email))
                raise
        return None

    async def _signup_with_password(self, email: str, password: str, ip: str) -> str:
        if problem := password_problem(password, email):
            raise AccountError(400, problem)
        await self._limit(f"signup:{ip}", self.settings.signups_per_ip_per_day, DAY)
        password_hash = await hash_password(password)
        user_id = await self._add_user(email, password_hash)
        token = user_id and await self._start_session(user_id, password_hash)
        if not token:
            raise AccountError(409, "This address already has an account. Please sign in.")
        return token

    async def _add_user(self, email: str, password_hash: str) -> str | None:
        """The new account's id, or None if the address already has one."""
        user_id = new_id()
        created = await self.store.db.run(
            "INSERT INTO users (id, email, password_hash, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (email) DO NOTHING",
            (user_id, email, password_hash, self.store.now().isoformat()),
        )
        return user_id if created else None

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
        ok = await password_matches(password[:1000], row[1] if row else None)
        # An address registered while email was off is confirmed through "Forgot password". The
        # answer is the same as for a wrong password, or it would tell who has an account.
        confirmed = self.mailer is None or bool(row and row[2])
        token = await self._start_session(row[0], row[1]) if row and ok and confirmed else None
        if token is None:
            raise AccountError(401, WRONG_LOGIN if self.mailer is None else WRONG_LOGIN_EMAIL)
        await self.store.clear_hits(address)
        return token

    async def logout(self, token: str | None) -> None:
        if token:
            await self.store.db.run("DELETE FROM sessions WHERE token_hash = ?", (_hash(token),))

    async def user_for(self, token: str | None) -> User | None:
        """The signed-in user, or None for a missing, unknown or expired session."""
        if not token:
            return None
        row = await self.store.db.one(
            "SELECT u.id, u.email, u.created_at, u.email_verified_at, s.token_hash FROM sessions s "
            "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
            (_hash(token), self.store.now().isoformat()),
        )
        return User(*row) if row else None

    async def _start_session(self, user_id: str, password_hash: str) -> str | None:
        """A new session, or None if the password is no longer the one that was checked: a reset
        signs out every device, including one that was just signing in."""
        token = secrets.token_urlsafe(32)
        now = self.store.now()
        expires = now + timedelta(days=self.settings.session_days)
        async with self.store.db.tx() as tx:
            if not await self._lock(tx, user_id, password_hash):
                return None
            await tx.run(
                "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) "
                "VALUES (?, ?, ?, ?)",
                (_hash(token), user_id, now.isoformat(), expires.isoformat()),
            )
        return token

    async def _lock(self, tx: Tx, user_id: str, password_hash: str) -> bool:
        """Lock the account until the transaction ends, if it still has this password."""
        sql = "UPDATE users SET id = id WHERE id = ? AND password_hash = ?"
        return await tx.run(sql, (user_id, password_hash)) == 1

    # ---- email links ----
    async def forgot(self, raw_email: str, ip: str) -> None:
        """Send a link to choose a new password if the address has an account. The caller learns
        nothing, neither from the answer nor from how long it takes."""
        if self.mailer is None:
            raise AccountError(404, "Not found.")
        email = normalize_email(raw_email)
        await self._limit(f"mail-ip:{ip}", MAILS_PER_IP, HOUR)
        task = asyncio.create_task(self._send_reset(email))
        self.sending.add(task)  # a reference, so that a slow one is not dropped half way
        task.add_done_callback(self.sending.discard)
        await asyncio.sleep(FORGOT_SECONDS)

    async def reset(self, token: str, password: str) -> int:
        """Set the password from an emailed link, for a new account or a forgotten password, and
        sign out every device. Returns the number of API keys that still work."""
        link = await self.store.db.one(
            "SELECT u.id, u.email FROM email_tokens t JOIN users u ON u.id = t.user_id "
            "WHERE t.token_hash = ? AND t.expires_at > ?",
            (_hash(token), self.store.now().isoformat()),
        )
        if link is None:
            raise AccountError(400, BAD_LINK)
        # Before the link is used up, so a rejected password can be corrected.
        if problem := password_problem(password, link[1]):
            raise AccountError(400, problem)
        password_hash = await hash_password(password)
        now = self.store.now().isoformat()
        async with self.store.db.tx() as tx:
            await self.store.lock_account(tx, link[0])
            user_id = await self._use_link(tx, token)
            first = await tx.run(
                "UPDATE users SET email_verified_at = ? WHERE id = ? AND email_verified_at IS NULL",
                (now, user_id),
            )
            if first:  # until now anyone could have registered this address, and made keys
                await tx.run(
                    "UPDATE api_keys SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                    (now, user_id),
                )
            await tx.run(
                "UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id)
            )
            await tx.run("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            await tx.run("DELETE FROM email_tokens WHERE user_id = ?", (user_id,))
            keys = await self._active_keys(tx, user_id)
        await self.store.clear_hits(f"login:{_hash(link[1])[:32]}")
        return keys

    async def _use_link(self, tx: Tx, token: str) -> str:
        """The account a link is for. Each link works once."""
        row = await tx.one(
            "DELETE FROM email_tokens WHERE token_hash = ? AND expires_at > ? RETURNING user_id",
            (_hash(token), self.store.now().isoformat()),
        )
        if row is None:
            raise AccountError(400, BAD_LINK)
        return row[0]

    async def _link(self, user_id: str, kind: str, hours: int) -> str:
        """The address of the page where the person chooses a password."""
        token = secrets.token_urlsafe(32)
        expires = self.store.now() + timedelta(hours=hours)
        await self.store.db.run(
            "INSERT INTO email_tokens (token_hash, user_id, kind, expires_at) VALUES (?, ?, ?, ?)",
            (_hash(token), user_id, kind, expires.isoformat()),
        )
        # After '#', so the token is never sent to a server or written to its logs.
        return f"{self.settings.public_url}/reset-password#token={token}"

    async def _send_welcome(self, user_id: str, email: str) -> None:
        link = await self._link(user_id, "welcome", WELCOME_HOURS)
        await self._send(
            email,
            "Finish creating your Verity account",
            f"Open this link to choose your password:\n\n{link}\n\nIt works for "
            f"{WELCOME_HOURS} hours. If you did not sign up for Verity, ignore this email.\n",
        )

    async def _send_reset(self, email: str) -> None:
        """Never raises: the visitor must not notice whether there was something to send."""
        try:
            row = await self.store.db.one("SELECT id FROM users WHERE email = ?", (email,))
            # Counted without an account too. Signing up counts here as well, and would otherwise
            # take longer for an address without an account once this limit is used up.
            if not await self._may_mail(email) or row is None:
                return
            link = await self._link(row[0], "reset", RESET_HOURS)
            await self._send(
                email,
                "Choose a new Verity password",
                f"Open this link to choose a new password:\n\n{link}\n\nIt works for "
                f"{RESET_HOURS} hour. If you did not ask for it, ignore this email: your password "
                "stays as it is.\n",
            )
        except AccountError:
            pass  # logged by _send
        except Exception:
            log.exception("could not send a password link")

    async def _send_exists(self, user_id: str, email: str) -> None:
        link = await self._link(user_id, "reset", RESET_HOURS)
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
        return await self.store.hit(_mail_bucket(email), MAILS_PER_ADDRESS, HOUR) is None

    async def _send(self, to: str, subject: str, text: str) -> None:
        assert self.mailer is not None
        try:
            await self.mailer.send(to, subject, text)
        except MailError as e:
            log.error("could not send an email: %s", e)
            raise AccountError(502, MAIL_FAILED) from None

    # ---- a signed-in account ----
    async def change_password(self, user: User, current: str, new: str, keep: str) -> int:
        """Set the password and sign out every device except the one holding `keep`. Returns the
        number of API keys that still work. Emailed links stay valid: they prove who owns the
        mailbox, so someone who knows the password cannot lock the owner out."""
        checked = await self.confirm_password(user, current)
        if problem := password_problem(new, user.email):
            raise AccountError(400, problem)
        password_hash = await hash_password(new)
        async with self.store.db.tx() as tx:
            if not await self._lock(tx, user.id, checked):
                raise AccountError(401, "Your password was changed meanwhile. Sign in again.")
            await tx.run(
                "UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user.id)
            )
            await tx.run(
                "DELETE FROM sessions WHERE user_id = ? AND token_hash <> ?",
                (user.id, _hash(keep)),
            )
            return await self._active_keys(tx, user.id)

    async def confirm_password(self, user: User, password: str) -> str:
        """Returns the stored hash the password matched."""
        bucket = f"confirm:{user.id}"
        await self._limit(bucket, LOGINS_PER_ADDRESS, MINUTES_15)
        row = await self.store.db.one("SELECT password_hash FROM users WHERE id = ?", (user.id,))
        if not await password_matches(password[:1000], row[0] if row else None):
            raise AccountError(401, "Wrong password.")
        assert row is not None  # password_matches is False without an account
        await self.store.clear_hits(bucket)
        return row[0]

    async def _active_keys(self, tx: Tx, user_id: str) -> int:
        row = await tx.one(
            "SELECT COUNT(*) FROM api_keys WHERE user_id = ? AND revoked_at IS NULL", (user_id,)
        )
        return row[0] if row else 0

    async def delete(self, user: User) -> None:
        """Delete the account with its checks, keys and sessions. The caller has confirmed the
        password and that no subscription is running."""
        owner = user_owner(user.id)
        await self.store.fail_unfinished(STALE_AFTER_S)  # a check that died blocks nothing
        async with self.store.db.tx() as tx:
            # First, so that a check or key being made right now is either seen below or refused.
            await self.store.lock_account(tx, user.id)
            running = await tx.one(
                "SELECT id FROM checks WHERE owner = ? AND status IN ('queued', 'running')",
                (owner,),
            )
            if running:  # it would be saved again when it ends
                raise AccountError(409, "A check is still running. Try again when it has ended.")
            await tx.run("DELETE FROM checks WHERE owner = ?", (owner,))
            for table in ("api_keys", "sessions", "email_tokens", "checkouts"):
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
            # The lock also keeps two requests from both creating the last allowed key.
            if not await self.store.lock_account(tx, user.id):
                raise AccountError(401, NO_ACCOUNT_MESSAGE)
            # Looked up again under the lock: whoever was signed out by a password reset that
            # has just happened must not leave a key behind.
            if not await tx.one("SELECT 1 FROM sessions WHERE token_hash = ?", (user.session,)):
                raise AccountError(401, SIGNED_OUT)
            if await self._active_keys(tx, user.id) >= plan.api_keys:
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
