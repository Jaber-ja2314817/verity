# Accounts, plans and payments

Visitors can use Verity without an account. An account adds its own monthly allowance, a history of
checks and API keys. Paid plans are optional and off until Paddle is configured.

Accounts are on wherever they can be kept: with `DATABASE_URL` set, or on any server whose disk is
not lost (so not on Vercel without a database). `ACCOUNTS_ENABLED=true` or `false` overrides that.
Verity can't tell whether a container's disk is kept: without `DATABASE_URL`, keep `/data` on a volume
or set `ACCOUNTS_ENABLED=false`.

## Plans

The plans are in [`backend/seed/plans.json`](../backend/seed/plans.json). **The prices and limits
there are a proposal: decide on them before you sell anything.**

| Plan | A month | Claims a month | Checks a day | Checks a minute | API keys |
| --- | --- | --- | --- | --- | --- |
| Free | $0 | 30 | 10 | 5 | 1 |
| Plus | $12 | 250 | 50 | 10 | 3 |
| Pro | $49 | 1,200 | 200 | 20 | 10 |
| Business | $149 | 4,000 | 400 | 30 | 25 |

What checks cost you is shown at `/admin` (per month and account) and under "Model trace" of each
result, and Paddle keeps a fee of every payment. A price should still cover both when a customer uses
every claim of the plan.

| Setting | Meaning |
| --- | --- |
| `summary` | Who the plan is for, in one short sentence. Shown on the pricing page |
| `monthly_claims` | Claims per calendar month (UTC), shared by the website and the account's API keys |
| `daily_checks` | Checks per UTC day |
| `rate_per_minute` | Checks per minute |
| `api_keys` | Active API keys |
| `price_usd` | Shown on the pricing page. Paddle charges the price behind `PADDLE_PRICE_IDS`, so keep both equal |

To add a plan, or to change a limit or a price, edit that file and restart; the pricing page follows by
itself. While billing is on, a new plan also needs a price in `PADDLE_PRICE_IDS`. The app does not start,
and says why, when the plans break one of these rules:

- The first plan is `free` and costs nothing. After it, every plan costs more than the one before.
- No limit gets smaller in a dearer plan.
- A claim never costs more in a dearer paid plan than in the one before it.

`GET /api/plans` always lists all plans. While billing is off, `billing` in it is `false`: the pricing
page then shows the paid plans as "Not on sale yet", and the server refuses to sell them.

What counts:

- A claim counts when it gets an answer, including UNVERIFIED and answers reused from the cache.
- A claim or check that fails does not count.
- A check reserves up to three claims when it starts and gives back what it did not use. With one
  claim left in the month, a check covers one claim. While running checks hold the last claims, a new
  one is refused for a moment ("try again when they have ended").

Whatever the plans allow, four daily ceilings limit what you can spend. Each group has its own, so one
group can never use up another's:

| Setting | Who shares it | Default |
| --- | --- | --- |
| `DAILY_CHECK_CAP` | Visitors who are not signed in | 150 |
| `MEMBER_DAILY_CHECK_CAP` | All free accounts, with their API keys | 150 |
| `PAID_DAILY_CHECK_CAP` | All accounts with a paid plan, with their API keys | 500 |
| `API_DAILY_CHECK_CAP` | API keys you made yourself at `/admin` | 150 |

**Raise `PAID_DAILY_CHECK_CAP` as you sell more plans**, or paying customers can be refused because of
each other: one Business customer may use 400 checks a day, most of the default. The app does not
start to sell when it is below the largest plan's `daily_checks`.

## Email

Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` and `PUBLIC_URL`. Then:

- **Signing up asks only for the address.** The email has a link, valid for 24 hours, to the page where
  the password is chosen. So only the owner of a mailbox can use an account with its address.
- **A forgotten password can be reset** with a link that is valid for one hour. That signs the account
  out everywhere. API keys keep working, and the page says how many there are.

Without email, people choose the password when they sign up, anyone can sign up with any address and a
forgotten password is lost, so set it up before selling plans. If you turn email on later, accounts
from before it must confirm their address once, through "Forgot password". That also ends the API keys
they had, because until then the account could have been anyone's.

## Payments with Paddle

Paddle is the seller of record: it charges the customer, handles sales tax and sends the invoices.
Test everything in the [sandbox](https://sandbox-vendors.paddle.com) first; it is a separate account
with separate keys.

1. **Catalog:** create one product per paid plan with a monthly price. Copy the price ids (`pri_...`).
2. **Checkout settings:** set the default payment link to `<PUBLIC_URL>/checkout`. In production,
   also request approval for your domain.
3. **Developer tools > Authentication:** create an API key that can read and write transactions and
   write subscriptions and customer portal sessions, and a client-side token.
4. **Developer tools > Notifications:** add a destination `<PUBLIC_URL>/api/billing/webhook` for all
   `subscription.*` events. Copy its secret key.
5. Set the variables and restart:

   ```
   PUBLIC_URL=https://verity.example
   PADDLE_ENVIRONMENT=sandbox
   PADDLE_API_KEY=...
   PADDLE_WEBHOOK_SECRET=...
   PADDLE_CLIENT_TOKEN=...
   PADDLE_PRICE_IDS={"plus":"pri_...","pro":"pri_...","business":"pri_..."}
   PAID_DAILY_CHECK_CAP=500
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
- An account has one open checkout. Asking again shows the same one, so paying in two tabs cannot start
  two plans. Between the payment and the webhook a new checkout is refused.
- Webhooks can arrive late, twice or out of order. Each subscription keeps the time of its newest
  event and ignores older ones.
- A cancelled plan ends on its last paid day, at the latest three days after it if Paddle's last webhook
  never arrives.
- Subscriptions made in the sandbox do not count once `PADDLE_ENVIRONMENT=production`: anyone can pay
  there with a test card.
- If an account ever has two plans that are both charged, or a deleted account is still charged, the
  server logs an error with the subscription ids. Refund and cancel them in Paddle.
- After a failed payment the plan keeps working while Paddle retries. Set in Paddle what happens when
  the retries end.
- Customers upgrade on their account page and pay the difference at once. To cancel, change the card
  or see invoices they use Paddle's customer portal. To move to a lower plan they cancel and choose the
  lower one when the paid period ends.
- After a price change, list the new price first and keep the old one, so that existing customers keep
  their plan: `"plus":["pri_new","pri_old"]`.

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
- The password is checked again at the moment it is used, so a sign-in or password change that was under
  way cannot undo a reset.
- An account can be deleted once its plan is cancelled and none of its checks is running. That deletes
  its checks (their share links stop working), API keys and sessions, and the rest of a paid period is
  lost. What stays, without the email address: usage counts and, for a paid plan, the subscription (the
  account's random id, Paddle's subscription and customer ids, the plan, its state and dates), so that a
  late charge can still be traced. Paddle keeps the payment records it has to keep.
