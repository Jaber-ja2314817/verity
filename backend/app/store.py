"""Everything Verity stores: checks, caches, usage counters, rate limits and API keys.

`Store(data_dir)` uses a local SQLite file; `PgStore(database_url)` uses Postgres. Both run the
same queries (see db.py). Accounts and billing have their own queries in accounts.py and
billing.py, on the same `store.db`.
"""

import json
import logging
import math
import secrets
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .apikeys import ApiKey
from .db import Db, PgDb, SqliteDb, Tx
from .schemas import CheckRecord
from .tables import SCHEMA
from .usage import (
    CLAIMS_HELD_MESSAGE,
    CLAIMS_HELD_RETRY_S,
    NO_ACCOUNT_MESSAGE,
    ClaimsHeld,
    Quota,
    Refused,
    account_of,
    cached_scope,
    claims_scope,
    cost_scope,
    day_of,
    month_of,
    seconds_until_next_month,
    seconds_until_utc_midnight,
)

log = logging.getLogger("verity")

FINISHED = ("done", "error")
OPEN = "status IN ('queued', 'running')"
KEY_COLUMNS = (
    "id, name, prefix, created_at, revoked_at, rate_per_minute, daily_quota, "
    "monthly_claims, user_id"
)
SWEEP_EVERY = 200  # admissions between clean-ups of expired rate windows
# The server running a check says so every ALIVE_EVERY_S. After STALE_AFTER_S of silence that
# server is gone, and so is the check.
ALIVE_EVERY_S = 60
STALE_AFTER_S = 300
INTERRUPTED_MESSAGE = "The server restarted before this check finished. Please run it again."


def make_store(data_dir: str | Path, database_url: str = "") -> "Store":
    """Postgres (Neon) when DATABASE_URL is set, else the local SQLite file."""
    return PgStore(database_url) if database_url else Store(data_dir)


def new_id() -> str:
    return secrets.token_urlsafe(8)


def utc_now() -> datetime:
    return datetime.now(UTC)


@contextmanager
def _optional(what: str) -> Iterator[None]:
    """For caches and clean-ups. When the database is away for a moment, the work is done again
    or its result is not kept; a check must not fail for that."""
    try:
        yield
    except Exception:  # noqa: BLE001 - whatever the database driver raises
        log.warning("could not %s", what, exc_info=True)


def key_from_row(row) -> ApiKey:
    return ApiKey(
        id=row[0], name=row[1], prefix=row[2], created_at=row[3], revoked_at=row[4],
        rate_per_minute=row[5], daily_quota=row[6], monthly_claims=row[7], user_id=row[8],
    )  # fmt: skip


def countable_claims(record: CheckRecord) -> int:
    """Claims that use up an allowance: those a finished check actually answered."""
    if record.status != "done":
        return 0
    return sum(1 for c in record.claims if not c.failed)


class Store:
    def __init__(self, data_dir: str | Path | None = None, *, db: Db | None = None):
        if db is None:
            if data_dir is None:
                raise ValueError("Store needs a data directory or a database")
            Path(data_dir).mkdir(parents=True, exist_ok=True)
            db = SqliteDb(Path(data_dir) / "verity.db", SCHEMA)
        self.db: Db = db
        self.now: Callable[[], datetime] = utc_now  # tests replace it to move the clock
        self._admissions = 0

    async def init(self) -> None:
        await self.db.open()

    async def aclose(self) -> None:
        await self.db.aclose()

    def close(self) -> None:
        """For SQLite in synchronous code; a Postgres store needs aclose()."""
        if isinstance(self.db, SqliteDb):
            self.db.close()

    # ---- checks ----
    async def admit(self, record: CheckRecord, quota: Quota, want: int) -> None:
        """Count a new check against every limit in `quota` and save its record, all in one
        transaction. Raises Refused, with nothing counted, when a limit is reached. Reserves up
        to `want` claims, fewer when the month's allowance has fewer left, and notes the number
        on the record as `claim_limit`."""
        try:
            await self._admit(record, quota, want)
        except ClaimsHeld:
            # A check that died with its server holds claims it will never use.
            if not await self.fail_unfinished(STALE_AFTER_S):
                raise
            await self._admit(record, quota, want)
        self._admissions += 1
        if self._admissions % SWEEP_EVERY == 0:
            with _optional("delete expired rows"):  # the check is admitted; try again next time
                await self.sweep()

    async def _admit(self, record: CheckRecord, quota: Quota, want: int) -> None:
        now = self.now()
        async with self.db.tx() as tx:
            account = account_of(quota.owner)
            if account and not await self.lock_account(tx, account):
                raise Refused(NO_ACCOUNT_MESSAGE, 0, status=401)
            for rule in quota.rates:
                wait = await self._hit(tx, rule.bucket, rule.limit, rule.window_s, now)
                if wait is not None:
                    message = rule.message.format(seconds=wait, limit=rule.limit)
                    raise Refused(message, wait)
            for cap in quota.caps:
                if not await self._try_add(tx, cap.scope, day_of(now), 1, cap.cap):
                    raise Refused(cap.message, seconds_until_utc_midnight(now), cap.status)
            month, scope = month_of(now), claims_scope(quota.owner)
            reserved = 0
            for n in range(want, 0, -1):
                if await self._try_add(tx, scope, month, n, quota.monthly_claims):
                    reserved = n
                    break
            if not reserved:
                if await self.claims_held(quota.owner, month, tx):
                    raise ClaimsHeld(CLAIMS_HELD_MESSAGE, CLAIMS_HELD_RETRY_S)
                message = quota.claims_message.format(cap=quota.monthly_claims)
                raise Refused(message, seconds_until_next_month(now))
            record.claim_limit = reserved
            await tx.run(
                "INSERT INTO checks (id, created_at, status, record_json, owner, month, "
                "claims_reserved, claims_counted, alive_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)",
                (record.id, record.created_at, record.status, record.model_dump_json(),
                 quota.owner, month, reserved, now.isoformat()),
            )  # fmt: skip

    async def lock_account(self, tx: Tx, user_id: str) -> bool:
        """Lock an account until the transaction ends, so it cannot be deleted meanwhile. False:
        it does not exist (any more)."""
        return await tx.run("UPDATE users SET id = id WHERE id = ?", (user_id,)) == 1

    async def claims_held(self, owner: str, month: str, tx: Tx | None = None) -> int:
        """The claims that running checks have reserved. They count as used, but what a check does
        not need comes back when it ends."""
        row = await (tx or self.db).one(
            "SELECT COALESCE(SUM(claims_reserved), 0) FROM checks "
            f"WHERE owner = ? AND month = ? AND {OPEN}",
            (owner, month),
        )
        return int(row[0]) if row else 0

    async def save_check(self, record: CheckRecord) -> bool:
        """Save the progress or the result of an admitted check. False means that nothing was
        saved: it had already finished (for example, failed as interrupted), and a finished check
        never changes again, or it was deleted with its account.
        Finishing also settles its claims: what it reserved and did not use is given back."""
        if record.status in FINISHED:
            record.claims_counted = countable_claims(record)
            # Serialised before any await: pipeline tasks may keep changing the record.
            raw = record.model_dump_json()
            async with self.db.tx() as tx:
                return await self._finish(tx, record, raw)
        sql = f"UPDATE checks SET status = ?, record_json = ? WHERE id = ? AND {OPEN}"
        return await self.db.run(sql, (record.status, record.model_dump_json(), record.id)) == 1

    async def _finish(self, tx: Tx, record: CheckRecord, raw: str) -> bool:
        counted = record.claims_counted or 0
        row = await tx.one(
            "UPDATE checks SET status = ?, record_json = ?, claims_counted = ? "
            f"WHERE id = ? AND {OPEN} RETURNING owner, month, claims_reserved",
            (record.status, raw, counted, record.id),
        )
        if row is None:
            return False
        owner, month, reserved = row
        if owner is None:  # from before checks had an owner
            return True
        if reserved > counted:
            await self._subtract(tx, claims_scope(owner), month, reserved - counted)
        cost = record.totals.get("cost_usd")
        if isinstance(cost, int | float) and cost > 0:
            await self._try_add(tx, cost_scope(owner), month, round(cost * 1_000_000), None)
        cached = sum(1 for c in record.claims if c.cached_at) if counted else 0
        if cached:
            await self._try_add(tx, cached_scope(owner), month, cached, None)
        return True

    async def get_check(self, check_id: str) -> CheckRecord | None:
        row = await self.db.one("SELECT record_json FROM checks WHERE id = ?", (check_id,))
        return CheckRecord.model_validate_json(row[0]) if row else None

    async def check_owner(self, check_id: str) -> str | None:
        row = await self.db.one("SELECT owner FROM checks WHERE id = ?", (check_id,))
        return row[0] if row else None

    async def list_checks(self, owner: str, limit: int = 50) -> list[CheckRecord]:
        """The owner's latest checks, newest first."""
        rows = await self.db.all(
            "SELECT record_json FROM checks WHERE owner = ? ORDER BY created_at DESC LIMIT ?",
            (owner, limit),
        )
        return [CheckRecord.model_validate_json(r[0]) for r in rows]

    async def keep_alive(self, ids: Collection[str]) -> None:
        """Say that these checks are still queued or running in this process."""
        now = self.now().isoformat()
        for check_id in sorted(ids):
            await self.db.run(
                f"UPDATE checks SET alive_at = ? WHERE id = ? AND {OPEN}", (now, check_id)
            )

    async def has_unfinished(self) -> bool:
        return await self.db.one(f"SELECT 1 FROM checks WHERE {OPEN} LIMIT 1") is not None

    async def fail_unfinished(
        self, silent_for_s: float = 0, *, running_here: Collection[str] = ()
    ) -> list[str]:
        """Fail every queued or running check whose server has not reported it for that long: it
        died with its server. With 0 that is all of them: only right when no other instance uses
        this database. Those in running_here are left alone. Returns the ids it failed."""
        cutoff = (self.now() - timedelta(seconds=silent_for_s)).isoformat()
        rows = await self.db.all(
            f"SELECT id FROM checks WHERE {OPEN} AND COALESCE(alive_at, created_at) <= ?",
            (cutoff,),
        )
        return await self.fail_checks([r[0] for r in rows if r[0] not in running_here])

    async def fail_checks(
        self, ids: Collection[str], message: str = INTERRUPTED_MESSAGE
    ) -> list[str]:
        """Fail these checks if they are still queued or running. Returns those that were."""
        failed = []
        for check_id in ids:
            record = await self.get_check(check_id)
            if record is None or record.status in FINISHED:
                continue
            record.status = "error"
            record.error = message
            if await self.save_check(record):
                failed.append(check_id)
        return failed

    # ---- search cache ----
    async def cache_get(self, key: str, max_age_hours: float) -> object | None:
        cutoff = (self.now() - timedelta(hours=max_age_hours)).isoformat()
        row = None
        with _optional("read the search cache"):
            row = await self.db.one(
                "SELECT response_json FROM search_cache WHERE key = ? AND created_at >= ?",
                (key, cutoff),
            )
        return json.loads(row[0]) if row else None

    async def cache_put(self, key: str, response: object, prune_hours: float | None = None) -> None:
        """Store a response. With prune_hours, also delete entries older than that, so the
        cache (up to ~250 KB of page text per query) does not grow without bound."""
        now = self.now()
        with _optional("write the search cache"):
            if prune_hours is not None:
                cutoff = (now - timedelta(hours=prune_hours)).isoformat()
                await self.db.run("DELETE FROM search_cache WHERE created_at < ?", (cutoff,))
            await self.db.run(
                "INSERT INTO search_cache (key, created_at, response_json) VALUES (?, ?, ?) "
                "ON CONFLICT (key) DO UPDATE SET created_at = excluded.created_at, "
                "response_json = excluded.response_json",
                (key, now.isoformat(), json.dumps(response)),
            )

    # ---- result cache (finished claims and claim extractions; each entry has its own expiry) ----
    async def result_get(self, key: str) -> str | None:
        row = None
        with _optional("read the result cache"):
            row = await self.db.one(
                "SELECT value_json FROM result_cache WHERE key = ? AND expires_at > ?",
                (key, self.now().isoformat()),
            )
        return row[0] if row else None

    async def result_put(self, key: str, value_json: str, ttl_hours: float) -> None:
        now = self.now()
        expires = now + timedelta(hours=ttl_hours)
        with _optional("write the result cache"):
            await self.db.run("DELETE FROM result_cache WHERE expires_at <= ?", (now.isoformat(),))
            await self.db.run(
                "INSERT INTO result_cache (key, created_at, expires_at, value_json) "
                "VALUES (?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
                "created_at = excluded.created_at, expires_at = excluded.expires_at, "
                "value_json = excluded.value_json",
                (key, now.isoformat(), expires.isoformat(), value_json),
            )

    # ---- usage counters ----
    async def usage(self, scope: str, period: str) -> int:
        row = await self.db.one(
            "SELECT amount FROM usage_counters WHERE scope = ? AND period = ?", (scope, period)
        )
        return row[0] if row else 0

    async def usage_by_scope(self, period: str) -> dict[str, int]:
        """Every counter of one day (YYYY-MM-DD) or month (YYYY-MM)."""
        rows = await self.db.all(
            "SELECT scope, amount FROM usage_counters WHERE period = ?", (period,)
        )
        return {scope: amount for scope, amount in rows}

    async def _try_add(self, tx: Tx, scope: str, period: str, n: int, cap: int | None) -> bool:
        """Add n unless that would pass the cap. One statement, so concurrent calls are exact."""
        if cap is not None and n > cap:
            return False
        sql = (
            "INSERT INTO usage_counters (scope, period, amount) VALUES (?, ?, ?) "
            "ON CONFLICT (scope, period) DO UPDATE SET "
            "amount = usage_counters.amount + excluded.amount"
        )
        if cap is None:
            return await tx.run(sql, (scope, period, n)) == 1
        sql += " WHERE usage_counters.amount + excluded.amount <= ?"
        return await tx.run(sql, (scope, period, n, cap)) == 1

    async def _subtract(self, tx: Tx, scope: str, period: str, n: int) -> None:
        await tx.run(
            "UPDATE usage_counters SET amount = CASE WHEN amount > ? THEN amount - ? ELSE 0 END "
            "WHERE scope = ? AND period = ?",
            (n, n, scope, period),
        )

    # ---- rate limits (exact sliding windows) ----
    async def hit(self, bucket: str, limit: int, window_s: float) -> int | None:
        """Count one attempt. None: allowed. Otherwise the seconds to wait; not counted."""
        async with self.db.tx() as tx:
            return await self._hit(tx, bucket, limit, window_s, self.now())

    async def take_back_hit(self, bucket: str) -> None:
        """Forget the last attempt, because it failed through no fault of the visitor."""
        async with self.db.tx() as tx:
            row = await tx.one(
                "UPDATE rate_windows SET bucket = bucket WHERE bucket = ? RETURNING hits_json",
                (bucket,),
            )
            if row:
                hits = json.dumps(json.loads(row[0])[:-1])
                sql = "UPDATE rate_windows SET hits_json = ? WHERE bucket = ?"
                await tx.run(sql, (hits, bucket))

    async def clear_hits(self, bucket: str) -> None:
        """Forget a bucket's attempts, e.g. after a successful sign-in."""
        await self.db.run("DELETE FROM rate_windows WHERE bucket = ?", (bucket,))

    async def _hit(
        self, tx: Tx, bucket: str, limit: int, window_s: float, now: datetime
    ) -> int | None:
        t = now.timestamp()
        # The no-op update locks the row until the transaction ends, so two instances cannot
        # both read the same hits and both add the last allowed one.
        row = await tx.one(
            "INSERT INTO rate_windows (bucket, expires_at, hits_json) VALUES (?, ?, '[]') "
            "ON CONFLICT (bucket) DO UPDATE SET expires_at = rate_windows.expires_at "
            "RETURNING hits_json",
            (bucket, t + window_s),
        )
        hits = [h for h in json.loads(row[0]) if h > t - window_s] if row else []
        if len(hits) >= limit:
            if limit < 1:
                return max(1, math.ceil(window_s))
            return max(1, math.ceil(hits[-limit] + window_s - t))
        hits.append(t)
        await tx.run(
            "UPDATE rate_windows SET hits_json = ?, expires_at = ? WHERE bucket = ?",
            (json.dumps(hits), t + window_s, bucket),
        )
        return None

    async def sweep(self) -> None:
        """Delete expired rate windows, sessions and email links, so those tables stay small."""
        now = self.now()
        await self.db.run("DELETE FROM rate_windows WHERE expires_at < ?", (now.timestamp(),))
        for table in ("sessions", "email_tokens"):
            await self.db.run(f"DELETE FROM {table} WHERE expires_at <= ?", (now.isoformat(),))

    # ---- API keys ----
    async def create_api_key(self, key: ApiKey, key_hash: str, tx: Tx | None = None) -> None:
        await (tx or self.db).run(
            f"INSERT INTO api_keys ({KEY_COLUMNS}, key_hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (key.id, key.name, key.prefix, key.created_at, key.revoked_at, key.rate_per_minute,
             key.daily_quota, key.monthly_claims, key.user_id, key_hash),
        )  # fmt: skip

    async def get_api_key_by_hash(self, key_hash: str) -> ApiKey | None:
        row = await self.db.one(
            f"SELECT {KEY_COLUMNS} FROM api_keys WHERE key_hash = ?", (key_hash,)
        )
        return key_from_row(row) if row else None

    async def list_api_keys(self, user_id: str | None = None) -> list[ApiKey]:
        """All keys, or only those of one account."""
        if user_id is None:
            rows = await self.db.all(f"SELECT {KEY_COLUMNS} FROM api_keys ORDER BY created_at")
        else:
            rows = await self.db.all(
                f"SELECT {KEY_COLUMNS} FROM api_keys WHERE user_id = ? ORDER BY created_at",
                (user_id,),
            )
        return [key_from_row(r) for r in rows]

    async def revoke_api_key(self, key_id: str, user_id: str | None = None) -> bool:
        """True if the key existed and was active (and, given user_id, is that account's)."""
        sql = "UPDATE api_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL"
        params: tuple = (self.now().isoformat(), key_id)
        if user_id is not None:
            sql += " AND user_id = ?"
            params += (user_id,)
        return await self.db.run(sql, params) == 1


class PgStore(Store):
    """The same store on Postgres (Neon), so checks, share links, API keys and limits survive
    restarts and are shared by every server instance."""

    def __init__(self, database_url: str, *, max_connections: int = 5):
        super().__init__(db=PgDb(database_url, SCHEMA, max_connections=max_connections))
