# Verity API (v1)

Check a claim, headline or article from your own app. Interactive docs: `/v1/docs`
(OpenAPI: `/v1/openapi.json`).

## Quick start

```bash
curl -X POST "https://YOUR-VERITY-HOST/v1/checks?wait=true" \
  -H "Authorization: Bearer vrt_YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"text": "The Eiffel Tower was completed in 1889.", "mode": "auto"}'
```

`wait=true` holds the request until the verdict is ready (about 10 to 30 seconds) and returns
`200` with the full result. Without it you get `202` and an `id`, and poll
`GET /v1/checks/{id}` until `status` is `done` or `error`.

> **On Vercel always use `wait=true`.** Without it the check runs after the response is sent,
> and a serverless host may pause it. On the Docker/Render backend both ways work.

## Endpoints

| Method and path | What it does |
| --- | --- |
| `POST /v1/checks` | Start a check. Body: `text` **or** `url`, optional `mode` (`auto` default, `news`, `web`), optional `fresh` (`true` ignores cached results). Query: `wait=true`. |
| `GET /v1/checks/{id}` | Status and result. Only the key that started the check can read it. |
| `GET /v1/usage` | This key's limits, today's checks and this month's claims. |

Input limits are the same as the website: text up to `MAX_INPUT_CHARS` (5,000), or a link.
Up to 3 claims per check are verified.

### Result

```json
{
  "id": "k3T9xQ1aB2c",
  "status": "done",
  "created_at": "2026-11-03T15:20:00+00:00",
  "language": "en",
  "duration_s": 9.1,
  "claims_counted": 1,
  "claims": [
    {
      "id": 1,
      "text": "The Eiffel Tower was completed in 1889.",
      "verdict": "TRUE",
      "confidence": 96,
      "explanation": "...",
      "models_agreed": true,
      "search": "web",
      "failed": false,
      "checked_at": "2026-11-03T15:20:00+00:00",
      "sources": [
        {
          "id": 1, "url": "https://...", "title": "...", "domain": "...",
          "published_date": "2025-05-01", "reliability": "high",
          "stance": "supports", "quote": "Sentence copied word for word from the page.",
          "context": "",
          "cited": true
        }
      ]
    }
  ],
  "skipped_claims": [{"text": "It is beautiful.", "reason": "opinion"}]
}
```

- `verdict` is `TRUE`, `FALSE`, `MISLEADING` or `UNVERIFIED`. **UNVERIFIED means "not enough
  reliable evidence", not false.** Show it as such.
- `confidence` is 0 to 100. Every `quote` is verified to appear in the source page. So is `context`:
  a second sentence from the same page that may show what the claim leaves out. It is filled in only
  when the verdict is `MISLEADING`, and not for every source.
- `models_agreed` is false when the two independent models disagreed and a debate round decided.
- `search` says where the sources came from: `web`, `news` or `mixed`.
- `checked_at` is when the claim was checked. It is earlier than `created_at` when the result was
  reused: a claim checked in the last 7 days (6 hours for recent events and `UNVERIFIED`) is not
  searched again. A result about a recent event, or a claim with words like "today" or "this year", is
  never reused after midnight UTC. Send `"fresh": true` to force a new check.
- `claims_counted` is how many claims this check used from the monthly allowance (see below).
- `failed: true` marks a claim that could not be checked, for example because the search was down. Its
  `verdict` is `UNVERIFIED` only as a placeholder, and it is not counted.
- `status: "error"` comes with a user-safe `error` message.

## Authentication, limits, errors

Send `Authorization: Bearer vrt_...` on every request. A key has three limits, all exact:

- **Claims per month** (calendar month, UTC). This is the unit of pricing. A claim counts when it gets
  an answer, including `UNVERIFIED` and reused results. Failed checks and failed claims are free.
- **Checks per day** (UTC).
- **Checks per minute.**

A check reserves up to 3 claims while it runs and gives back what it did not use. When fewer are left,
it covers only that many; the others are listed in `skipped_claims`. When running checks hold all that
are left, a new check gets `429` with `Retry-After: 30`. A key made on an account page uses
the account's plan, shared with the website; a key made by the operator has its own limits.

`GET /v1/usage`:

```json
{
  "key_id": "k1", "name": "News app",
  "rate_per_minute": 10, "daily_quota": 200, "used_today": 12, "remaining_today": 188,
  "month": "2026-12", "monthly_claims": 1000, "claims_used": 340, "claims_remaining": 660
}
```

`monthly_claims` and `claims_remaining` are `null` for a key without a monthly limit.

| Status | Meaning |
| --- | --- |
| `400` | Invalid body (text too short or long, both or neither of `text`/`url`, bad `mode`). Not counted. |
| `401` | Missing, wrong or revoked key. |
| `404` | Unknown check id, or a check that belongs to another key. |
| `429` | The key's limit per minute, per day or per month is reached, or running checks hold its last claims. `Retry-After` says how many seconds to wait. |
| `503` | The daily capacity shared with other customers is reached. `Retry-After` is seconds to 00:00 UTC. |

Errors look like `{"detail": "..."}`.

## Managing keys (you, the operator)

The easy way: open **/admin** on your site, sign in with the admin secret, and create, copy and
revoke keys there. Developers get a public guide at **/developers**. The curl commands below do
the same from a terminal.

Set `ADMIN_SECRET` (at least 24 characters) on the server. Without it these endpoints are off.

```bash
# create (the key is shown once)
curl -X POST https://YOUR-HOST/api/admin/keys \
  -H "Authorization: Bearer $ADMIN_SECRET" -H "Content-Type: application/json" \
  -d '{"name": "News app", "rate_per_minute": 10, "daily_quota": 200, "monthly_claims": 1000}'

# list (names, prefixes, usage today and this month; never the keys)
curl https://YOUR-HOST/api/admin/keys -H "Authorization: Bearer $ADMIN_SECRET"

# claims, reused claims and cost per customer for one month (for invoices)
curl "https://YOUR-HOST/api/admin/usage?month=2026-12" -H "Authorization: Bearer $ADMIN_SECRET"

# revoke
curl -X DELETE https://YOUR-HOST/api/admin/keys/KEY_ID -H "Authorization: Bearer $ADMIN_SECRET"
```

Keys are stored as SHA-256 hashes. A wrong admin secret 10 times from one IP locks that IP out
for 10 minutes. Omitted limits use `API_DEFAULT_RATE_PER_MINUTE`,
`API_DEFAULT_DAILY_QUOTA` and `API_DEFAULT_MONTHLY_CLAIMS`. Keys created before monthly claims existed
have no monthly limit; their claims are counted all the same.

In the usage report, `site` is everyone who used the website without signing in, `key:...` is an API
key and `user:...` an account. `cost_usd` is what the models and searches cost you, at the prices in
the `PRICE_...` settings.

## Storage: Neon Postgres

Without `DATABASE_URL` Verity uses a local SQLite file. That is fine for the Docker/Render
backend with a disk, but on Vercel the file disappears, which is why share links vanished and
why API keys could not persist there.

1. Create a free project at <https://neon.tech> and copy the **pooled** connection string.
2. Set `DATABASE_URL` to it (locally in `.env`; on Vercel, in **Preview** first).
3. Start the backend. The tables are created automatically.

Checks, share links, caches, usage, accounts and API keys then live in Postgres and are shared by
every instance. Keep one database per environment (preview vs production), so test keys never
work on the judged site.

## Limits to know

- `API_DAILY_CHECK_CAP` (150) limits all keys made at `/admin` together, separately from the website and
  from accounts. Raise it before you sell more than that. Keys of accounts count with their account:
  see [ACCOUNTS.md](ACCOUNTS.md).
- Checks are private to their key: they are not reachable through the website's share links.
- The API is not rate-limited by IP; the key is the identity. Protect keys like passwords.
