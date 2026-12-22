# Accounts, plans and payments

Visitors can use Verity without an account. An account adds its own monthly allowance, a history of
checks and API keys. Paid plans are optional and off until Paddle is configured.

Accounts are on wherever they can be kept: with `DATABASE_URL` set, or on any server whose disk is
not lost (so not on Vercel without a database). `ACCOUNTS_ENABLED=true` or `false` overrides that.

## Plans

Limits and prices are in [`backend/seed/plans.json`](../backend/seed/plans.json). **The prices and
limits there are placeholders: decide on them before you sell anything.**

| Setting | Meaning |
| --- | --- |
| `monthly_claims` | Claims per calendar month (UTC), shared by the website and the account's API keys |
| `daily_checks` | Checks per UTC day |
| `rate_per_minute` | Checks per minute |
| `api_keys` | Active API keys |
| `price_usd` | Shown on the pricing page. Paddle charges the price behind `PADDLE_PRICE_IDS`, so keep both equal |

What counts:

- A claim counts when it gets an answer, including UNVERIFIED and answers reused from the cache.
- A claim or check that fails does not count.
- A check reserves up to three claims when it starts and gives back what it did not use. With one
  claim left in the month, a check covers one claim.

Whatever the plans allow, three daily ceilings limit what you can spend: `DAILY_CHECK_CAP` (visitors),
`MEMBER_DAILY_CHECK_CAP` (all accounts together) and `API_DAILY_CHECK_CAP` (all API keys together).
**Raise the last two before selling**, or paying customers can be refused because of others.

## Email

Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` and `PUBLIC_URL`. New
accounts must then confirm their address, and passwords can be reset. Without email, anyone can sign
up with any address and a forgotten password is lost, so set it up before selling plans.

## Payments with Paddle

Paddle is the seller of record: it charges the customer, handles sales tax and sends the invoices.
Test everything in the [sandbox](https://sandbox-vendors.paddle.com) first; it is a separate account
with separate keys.

1. **Catalog:** create one product per paid plan with a monthly price. Copy the price ids (`pri_...`).
2. **Checkout settings:** set the default payment link to `<PUBLIC_URL>/checkout`. In production,
   also request approval for your domain.
3. **Developer tools > Authentication:** create an API key with write access to transactions,
   subscriptions and customer portal sessions, and a client-side token.
4. **Developer tools > Notifications:** add a destination `<PUBLIC_URL>/api/billing/webhook` for all
   `subscription.*` events. Copy its secret key.
5. Set the variables and restart:

   ```
   PUBLIC_URL=https://verity.example
   PADDLE_ENVIRONMENT=sandbox
   PADDLE_API_KEY=...
   PADDLE_WEBHOOK_SECRET=...
   PADDLE_CLIENT_TOKEN=...
   PADDLE_PRICE_IDS={"plus":"pri_...","pro":"pri_..."}
   SHARE_CACHE_BETWEEN_CUSTOMERS=false
   ```

The app does not start with billing half configured; the error says what is missing. It also refuses
to sell with a news source that is not licensed for it.

`SHARE_CACHE_BETWEEN_CUSTOMERS` decides whether one customer can get a result cached for another.
Tavily asks companies to confirm that use with support@tavily.com first. With `false`, each customer
has a separate cache, which saves less money.

How it works:

- The server creates the checkout, and `/checkout` opens it. A plan changes only when Paddle's signed
  webhook arrives, never because of something the browser says.
- Webhooks can arrive late, twice or out of order. Each subscription keeps the time of its newest
  event and ignores older ones.
- After a failed payment the plan keeps working while Paddle retries. Set in Paddle what happens when
  the retries end.
- Customers upgrade on their account page and pay the difference at once. To cancel, change the card
  or see invoices they use Paddle's customer portal. To move to a lower plan they cancel and choose the
  lower one when the paid period ends.
- After a price change, list the new price first and keep the old one, so that existing customers keep
  their plan: `{"plus":["pri_new","pri_old"],"pro":"pri_..."}`.

Not tested yet: everything above ran against a stand-in for Paddle's API, not against Paddle itself.
Buy, upgrade and cancel a plan in the sandbox before going live. You also need terms of service, a
privacy policy and a refund policy; Paddle checks for them when it approves your domain.

## Security

- Passwords are stored as salted scrypt hashes; sessions, email links and API keys only as SHA-256
  hashes of random tokens.
- The session cookie is httpOnly, SameSite=Lax, and Secure on https. Requests that change something
  need the header `X-Requested-With: verity`, which other websites cannot send.
- Sign-in attempts are limited per address (10 in 15 minutes) and per IP (40). Sign-ups are limited to
  `SIGNUPS_PER_IP_PER_DAY`.
- With email on, neither sign-up nor password reset reveals whether an address has an account.
- Deleting an account deletes its checks, API keys and sessions. Usage counts stay under a random id.
  Paddle keeps the payment records it has to keep.
