"""The database schema, shared by SQLite and Postgres (see db.py)."""

from .db import Schema

TABLES = (
    # ---- checks ----
    """CREATE TABLE IF NOT EXISTS checks (
      id TEXT PRIMARY KEY,
      created_at TEXT NOT NULL,
      status TEXT NOT NULL,
      record_json TEXT NOT NULL,
      owner TEXT,
      month TEXT,
      claims_reserved INTEGER NOT NULL DEFAULT 0,
      claims_counted INTEGER NOT NULL DEFAULT 0,
      alive_at TEXT
    )""",
    # ---- caches ----
    """CREATE TABLE IF NOT EXISTS search_cache (
      key TEXT PRIMARY KEY,
      created_at TEXT NOT NULL,
      response_json TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS result_cache (
      key TEXT PRIMARY KEY,
      created_at TEXT NOT NULL,
      expires_at TEXT NOT NULL,
      value_json TEXT NOT NULL
    )""",
    # ---- usage: one counter per (scope, period), e.g. ("claims:key:abc", "2026-12") ----
    """CREATE TABLE IF NOT EXISTS usage_counters (
      scope TEXT NOT NULL,
      period TEXT NOT NULL,
      amount BIGINT NOT NULL,
      PRIMARY KEY (scope, period)
    )""",
    """CREATE TABLE IF NOT EXISTS rate_windows (
      bucket TEXT PRIMARY KEY,
      expires_at DOUBLE PRECISION NOT NULL,
      hits_json TEXT NOT NULL
    )""",
    # ---- API keys ----
    """CREATE TABLE IF NOT EXISTS api_keys (
      id TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      key_hash TEXT NOT NULL UNIQUE,
      prefix TEXT NOT NULL,
      created_at TEXT NOT NULL,
      revoked_at TEXT,
      rate_per_minute INTEGER NOT NULL,
      daily_quota INTEGER NOT NULL,
      monthly_claims INTEGER,
      user_id TEXT
    )""",
    # ---- accounts ----
    """CREATE TABLE IF NOT EXISTS users (
      id TEXT PRIMARY KEY,
      email TEXT NOT NULL UNIQUE,
      password_hash TEXT NOT NULL,
      created_at TEXT NOT NULL,
      email_verified_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS sessions (
      token_hash TEXT PRIMARY KEY,
      user_id TEXT NOT NULL,
      created_at TEXT NOT NULL,
      expires_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS email_tokens (
      token_hash TEXT PRIMARY KEY,
      user_id TEXT NOT NULL,
      kind TEXT NOT NULL,
      expires_at TEXT NOT NULL
    )""",
    # ---- billing: written only by verified webhooks of the payment provider ----
    """CREATE TABLE IF NOT EXISTS subscriptions (
      id TEXT PRIMARY KEY,
      user_id TEXT,
      customer_id TEXT NOT NULL,
      plan_id TEXT,
      status TEXT NOT NULL,
      period_end TEXT,
      ends_at TEXT,
      occurred_at TEXT NOT NULL,
      environment TEXT
    )""",
    # The last checkout an account opened, so that it is not charged twice.
    """CREATE TABLE IF NOT EXISTS checkouts (
      user_id TEXT PRIMARY KEY,
      transaction_id TEXT NOT NULL,
      price_id TEXT NOT NULL,
      created_at TEXT NOT NULL
    )""",
)

# Columns added after the first release, for databases created before them.
COLUMNS = (
    ("checks", "owner", "TEXT"),
    ("checks", "month", "TEXT"),
    ("checks", "claims_reserved", "INTEGER NOT NULL DEFAULT 0"),
    ("checks", "claims_counted", "INTEGER NOT NULL DEFAULT 0"),
    ("checks", "alive_at", "TEXT"),
    ("api_keys", "monthly_claims", "INTEGER"),
    ("api_keys", "user_id", "TEXT"),
    ("subscriptions", "environment", "TEXT"),
)

INDEXES = (
    "CREATE INDEX IF NOT EXISTS checks_owner ON checks (owner, created_at)",
    "CREATE INDEX IF NOT EXISTS checks_open ON checks (created_at) "
    "WHERE status IN ('queued', 'running')",
    "CREATE INDEX IF NOT EXISTS usage_period ON usage_counters (period)",
    "CREATE INDEX IF NOT EXISTS api_keys_user ON api_keys (user_id)",
    "CREATE INDEX IF NOT EXISTS sessions_user ON sessions (user_id)",
    "CREATE INDEX IF NOT EXISTS email_tokens_user ON email_tokens (user_id)",
    "CREATE INDEX IF NOT EXISTS subscriptions_user ON subscriptions (user_id)",
)

SCHEMA = Schema(TABLES, COLUMNS, INDEXES)
