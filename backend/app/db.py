"""One small async database layer with two backends: a local SQLite file and Postgres (Neon).

Every query in the app is written once, in the SQL both understand: `?` placeholders,
`INSERT ... ON CONFLICT ... DO UPDATE`, `RETURNING`. `db.one/all/run` execute one statement and
commit it; `async with db.tx() as tx:` groups several, all or nothing.

SQL passed here must not contain a literal `?` or `%`; send such text as a parameter.
"""

import asyncio
import hashlib
import sqlite3
import threading
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Protocol

Row = Sequence[Any]
Params = Sequence[Any]

# Any fixed number: all Verity instances take the same Postgres lock while creating tables.
SCHEMA_LOCK = 7_305_811


class Tx(Protocol):
    """Runs statements: inside one transaction, or (on the database itself) one at a time."""

    async def one(self, sql: str, params: Params = ()) -> Row | None: ...
    async def all(self, sql: str, params: Params = ()) -> list[Row]: ...
    async def run(self, sql: str, params: Params = ()) -> int:
        """Execute and return the number of rows changed."""
        ...


class Schema:
    """Tables, then columns added to tables that older versions created, then indexes. Every
    statement can run again safely."""

    def __init__(
        self,
        tables: Sequence[str],
        columns: Sequence[tuple[str, str, str]] = (),  # (table, column, type)
        indexes: Sequence[str] = (),
    ):
        self.tables = tuple(tables)
        self.columns = tuple(columns)
        self.indexes = tuple(indexes)

    @property
    def fingerprint(self) -> str:
        """Changes whenever the schema does, so a database that already has it is recognised."""
        blob = repr((self.tables, self.columns, self.indexes))
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


class SqliteDb:
    """A local file. Statements run in a worker thread, one at a time, in arrival order."""

    def __init__(self, path: str | Path, schema: Schema):
        # isolation_level=None: no implicit transactions; tx() issues BEGIN and COMMIT itself.
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._lock = asyncio.Lock()
        self._thread_lock = threading.Lock()  # one statement at a time on the connection
        self.conn.execute("PRAGMA journal_mode=WAL")
        for sql in schema.tables:
            self.conn.execute(sql)
        for table, column, type_ in schema.columns:
            existing = {row[1] for row in self.conn.execute(f"PRAGMA table_info({table})")}
            if column not in existing:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {type_}")
        for sql in schema.indexes:
            self.conn.execute(sql)

    async def open(self) -> None:
        """Nothing to do: the constructor opened the file and created the schema."""

    async def aclose(self) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    async def _call[T](self, fn: Callable[[], T]) -> T:
        """Run fn in a thread. If the caller is cancelled, still wait for fn to end, so the lock
        is never released (and a transaction never rolled back) under a running statement."""

        def locked() -> T:
            with self._thread_lock:
                return fn()

        future = asyncio.ensure_future(asyncio.to_thread(locked))
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            while not future.done():
                try:
                    await asyncio.wait([future])
                except asyncio.CancelledError:
                    continue
            if not future.cancelled():
                future.exception()  # mark as retrieved; the cancellation is what propagates
            raise

    async def one(self, sql: str, params: Params = ()) -> Row | None:
        async with self._lock:
            return await self._one(sql, params)

    async def all(self, sql: str, params: Params = ()) -> list[Row]:
        async with self._lock:
            return await self._all(sql, params)

    async def run(self, sql: str, params: Params = ()) -> int:
        async with self._lock:
            return await self._run(sql, params)

    async def _one(self, sql: str, params: Params) -> Row | None:
        rows = await self._all(sql, params)
        return rows[0] if rows else None

    async def _all(self, sql: str, params: Params) -> list[Row]:
        # fetchall also finishes the statement, which RETURNING needs before the commit.
        return await self._call(lambda: self.conn.execute(sql, params).fetchall())

    async def _run(self, sql: str, params: Params) -> int:
        return await self._call(lambda: self.conn.execute(sql, params).rowcount)

    @asynccontextmanager
    async def tx(self) -> AsyncIterator[Tx]:
        async with self._lock:
            try:
                await self._run("BEGIN IMMEDIATE", ())
                yield _SqliteTx(self)
                await self._run("COMMIT", ())
            except BaseException:
                with self._thread_lock:
                    if self.conn.in_transaction:
                        self.conn.execute("ROLLBACK")
                raise


class _SqliteTx:
    """Statements inside SqliteDb.tx(), which already holds the lock."""

    def __init__(self, db: SqliteDb):
        self._db = db

    async def one(self, sql: str, params: Params = ()) -> Row | None:
        return await self._db._one(sql, params)

    async def all(self, sql: str, params: Params = ()) -> list[Row]:
        return await self._db._all(sql, params)

    async def run(self, sql: str, params: Params = ()) -> int:
        return await self._db._run(sql, params)


def _pg(sql: str) -> str:
    return sql.replace("?", "%s")


class PgDb:
    """Postgres through a small connection pool.

    Neon's pooled connection string goes through PgBouncer in transaction mode, which does not
    support server-side prepared statements, so they are turned off (prepare_threshold=None).
    """

    def __init__(self, database_url: str, schema: Schema, *, max_connections: int = 5):
        from psycopg_pool import AsyncConnectionPool  # only needed for Postgres

        self.schema = schema
        self.pool = AsyncConnectionPool(
            database_url,
            min_size=0,  # serverless: do not hold idle connections open
            max_size=max_connections,
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": None},
        )

    async def open(self) -> None:
        await self.pool.open()
        if not await self._schema_is_current():
            await self._create_schema()

    async def _schema_is_current(self) -> bool:
        """Every cold start asks; it costs two reads instead of locking every table."""
        row = await self.one("SELECT to_regclass('schema_version') IS NOT NULL")
        if not row or not row[0]:
            return False
        row = await self.one("SELECT fingerprint FROM schema_version WHERE id = 1")
        return bool(row) and row[0] == self.schema.fingerprint

    async def _create_schema(self) -> None:
        """One transaction under one lock: `CREATE TABLE IF NOT EXISTS` alone fails when two
        instances start on an empty database at the same moment."""
        async with self.tx() as tx:
            await tx.run("SELECT pg_advisory_xact_lock(?)", (SCHEMA_LOCK,))
            for sql in self.schema.tables:
                await tx.run(sql)
            for table, column, type_ in self.schema.columns:
                await tx.run(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {type_}")
            for sql in self.schema.indexes:
                await tx.run(sql)
            await tx.run(
                "CREATE TABLE IF NOT EXISTS schema_version "
                "(id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL)"
            )
            await tx.run(
                "INSERT INTO schema_version (id, fingerprint) VALUES (1, ?) "
                "ON CONFLICT (id) DO UPDATE SET fingerprint = excluded.fingerprint",
                (self.schema.fingerprint,),
            )

    async def aclose(self) -> None:
        await self.pool.close()

    async def one(self, sql: str, params: Params = ()) -> Row | None:
        async with self.pool.connection() as conn:
            return await _PgTx(conn).one(sql, params)

    async def all(self, sql: str, params: Params = ()) -> list[Row]:
        async with self.pool.connection() as conn:
            return await _PgTx(conn).all(sql, params)

    async def run(self, sql: str, params: Params = ()) -> int:
        async with self.pool.connection() as conn:
            return await _PgTx(conn).run(sql, params)

    @asynccontextmanager
    async def tx(self) -> AsyncIterator[Tx]:
        async with self.pool.connection() as conn, conn.transaction():
            yield _PgTx(conn)


class _PgTx:
    def __init__(self, conn: Any):
        self._conn = conn

    async def one(self, sql: str, params: Params = ()) -> Row | None:
        cursor = await self._conn.execute(_pg(sql), tuple(params))
        return await cursor.fetchone()

    async def all(self, sql: str, params: Params = ()) -> list[Row]:
        cursor = await self._conn.execute(_pg(sql), tuple(params))
        return await cursor.fetchall()

    async def run(self, sql: str, params: Params = ()) -> int:
        cursor = await self._conn.execute(_pg(sql), tuple(params))
        return cursor.rowcount


Db = SqliteDb | PgDb
