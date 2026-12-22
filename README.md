# Verity

**An evidence investigation desk: Verity checks text or an article claim by claim, with quotes
that are verified against their sources and a jury of two NVIDIA Nemotron models.**

- **Live demo:** https://verity-six-kappa.vercel.app
- **Video:** https://youtu.be/8Rp1KGfvxZM?si=J5ipQd2UCAO7FjVJ
- Built for the Nebius x NVIDIA Global AI Hackathon (track: Best Apps and Agents).

## What it does

- **Claim by claim.** Paste text (up to 5,000 characters) or an article URL. Verity finds up to
  three checkable claims and gives each one its own verdict: `TRUE`, `FALSE`, `MISLEADING` or
  `UNVERIFIED`, with a confidence and an explanation.
- **Verified quotes.** The model must quote its sources word for word, and code checks that each
  quote really appears in the page. Quotes that don't are thrown away, so made-up quotes never
  reach the screen.
- **Two-model jury.** Nemotron 3.5 Lightning drafts a verdict while Nemotron 3.5 Super judges the
  same evidence independently. If they disagree, or both find the evidence too weak, Verity searches
  again with the queries they ask for and Super makes the final ruling. Every result shows whether
  the jury agreed.
- **Fully auditable.** The model trace lists every AI call: which Nemotron model, which step,
  tokens, time and cost, and the cost of the web searches. A typical check takes 10–30 seconds.
- **Repeated claims are reused.** A claim checked before gets its earlier verdict with the date of
  that check: up to a week for settled facts, a few hours for recent events, and never past midnight
  UTC for a claim about "today" or "this year". "Check again" forces a new check.
- **Measured, not claimed.** A benchmark page compares a single model with the jury on a test set, and
  scores search and judging separately.
- **An API and accounts.** Other apps can check claims through [`/v1`](docs/API.md). Visitors can sign
  up for a monthly allowance, a history and API keys, and paid plans can be switched on
  ([docs/ACCOUNTS.md](docs/ACCOUNTS.md)).

## Benchmark

Share of claims with exactly the right verdict, 22 December 2026:

| Set | Claims | One model | Two-model jury |
|---|---|---|---|
| core: plain facts | 46 | 100% | 100% |
| hard: myths and near misses | 24 | 92% | 100% |
| tough: missing context, cause and effect, open questions | 76 | 50% | **75%** |

On the tough set only the jury was right on 21 claims and only the single model on 2 (p < 0.001). Of
the 19 claims the jury got wrong there, 5 were lost in the search and 14 in the judging. The most
common mistake, 8 of the 19, was to call a misleading claim true.

The labels were written by one person with AI help. Two people have not checked them yet, so these
numbers can still change. Method and intervals: [docs/BENCHMARK.md](docs/BENCHMARK.md) and
[eval/results/latest.md](eval/results/latest.md).

## How we use NVIDIA Nemotron on Nebius Token Factory

All AI inference runs on **Nebius Token Factory** (OpenAI-compatible API) with **NVIDIA Nemotron**
models only. No other model or AI API runs in the app. Model IDs come from environment variables,
and the app refuses to start if either one is not an NVIDIA model or if both are the same model
(the jury must be independent).

| Pipeline step | Model | Why this model |
|---|---|---|
| Extract checkable claims | `nvidia/Nemotron-3_5-Lightning` | Fast and cheap; reasoning on for this short step, which stopped it from inventing claims |
| Plan search queries (neutral, debunks, what the claim leaves out) | `nvidia/Nemotron-3_5-Lightning` | Fast, short structured output |
| Assess evidence and pick exact quotes | `nvidia/Nemotron-3_5-Lightning` | Reads up to 8 sources per claim in one call; reasoning off to keep it at 2–3 s |
| Draft verdict | `nvidia/Nemotron-3_5-Lightning` | First opinion |
| Independent jury verdict | `nvidia/Nemotron-3.5-Super-VL` | A larger, different model judging the same evidence on its own |
| Final ruling after a disagreement | `nvidia/Nemotron-3.5-Super-VL` | The stronger model settles disputes, with the extra evidence |

Until December 2026 the jury model was Nemotron 3 Ultra. Nebius has removed it from Token Factory, so
a deployment that still names it fails every check. Set `MODEL_JUDGE`, `PRICE_JUDGE_IN` and
`PRICE_JUDGE_OUT` as in `.env.example`.

Nemotron models on Token Factory offer function calling but no JSON mode, so every structured step
forces a tool call with a JSON schema. If the output is invalid, Verity sends the error back to the
model once (as a tool result) so it can correct itself. The mode is a setting per model: forced
tool call, optional tool call, or JSON parsed from text.
`docs/model_probe.md` records the probe that chose these models and modes.

## How we use Tavily

- **Search** with `basic` depth, 3 queries per claim, results cached for a few hours.
- **Full page text** (`include_raw_content`) so the model sees the passages most relevant to the
  claim, not only a short snippet. Quotes are verified against this text.
- **Domain diversity:** at most 2 sources per site and 8 per claim, ranked with a small, fixed list
  of reliable domains.
- **Extract** for article URLs, and **favicons** for the source list.
- Tavily's AI answer (`include_answer`) is never used: all reasoning is done by Nemotron.
- Optionally, recent events go to a **news search** instead (Tavily news, GDELT, GNews or
  NewsData.io): see [docs/DEV_NEWS_SEARCH.md](docs/DEV_NEWS_SEARCH.md).

## What a claim costs

| | Per claim | Where it comes from |
|---|---|---|
| Nemotron models | $0.002 to $0.004 | averages of the published benchmark runs (jury); more for hard claims |
| Tavily search | about $0.024 | 3 basic searches at $0.008 each, pay as you go |
| A claim reused from the cache | $0 | no search; the text it is in still needs its claims extracted |

Search is by far the larger part, which is why results are cached. The numbers for each check are in
its model trace, and `GET /api/admin/usage` adds them up per month and customer.

## Architecture

```mermaid
flowchart TD
    B["Browser (React + Vite)"] -- "POST /api/checks/stream (server-sent events)" --> A
    subgraph V["Vercel (one project, two services)"]
        F["frontend: static Vite build at /"]
        A["backend: FastAPI at /api"]
    end
    B --> F
    A --> I["1. Ingest: text, or URL via Tavily Extract"]
    I --> C["2. Extract claims (Lightning)"]
    C --> Q["3. Plan queries (Lightning)"]
    Q --> S["4. Tavily Search (cached)"]
    S --> E["5. Assess evidence (Lightning) + code quote check"]
    E --> D["6. Draft (Lightning) and jury (Super), in parallel"]
    D -- agree --> R["Result + model trace"]
    D -- "disagree / both unsure" --> X["Extra search, then final ruling (Super)"]
    X --> R
    C & Q & E & D & X -.-> T["Nebius Token Factory"]
```

- The web app is hosted on **Vercel** (Services: the FastAPI backend at `/api`, the Vite frontend at
  `/`). All AI calls go to Nebius Token Factory.
- Each check runs inside its request and streams live progress to the browser, ending with the
  full result. This suits serverless hosting, where work left running after a response may be paused.
- Web content is treated as untrusted data: it is tagged in prompts, the models are told never to
  follow instructions inside sources, and every quote shown is checked by code.
- Protection: 5 checks per visitor per 10 minutes, separate daily ceilings for visitors, free accounts,
  paid accounts and the operator's API keys, at most 3 claims and 2 extra queries per claim, and a 240-second time limit. Limits are
  counted in the database, so they hold however many servers are running.
- Storage: Postgres when `DATABASE_URL` is set, else a local SQLite file. Both run the same queries
  and the same tests.

## Benchmark

`scripts/run_eval.py` sends labeled claims through the full pipeline and compares a single model (the
Lightning draft) with the two-model jury. There are three sets, each claim with an evidence link:

| Set | Claims | What is in it |
|---|---|---|
| core | 46 | Plain facts and recent news, `TRUE` or `FALSE` |
| hard | 24 | Common myths, exact numbers and near misses, `TRUE` or `FALSE` |
| tough | 76 | All four labels: missing context, cause and effect, scope, several facts in one claim, open questions |

The only published result so far is core, from November 2026: the jury got all 46 right and the single
model 44, counting `MISLEADING` as right for a `FALSE` claim. That set is too easy to show whether a change helps, which is why the other two exist; **they have not been run yet**.
Runs from now on also score each stage, so that a wrong verdict can be put down to search, reading or
judging. [docs/BENCHMARK.md](docs/BENCHMARK.md) has the commands, the cost and the scoring rules.

Limits of this method: the sets are small, search results change over time, and one person wrote the
labels with AI help. [Two people still have to check them](eval/labeling/README.md).

## Run locally

Prerequisites: Python 3.12, Node.js 22.12+, a Nebius Token Factory API key and a Tavily API key.

```bash
cp .env.example .env    # then put NEBIUS_API_KEY and TAVILY_API_KEY in .env
make install            # Python venv + backend deps + frontend deps
make dev                # backend on :8000, frontend on http://localhost:5173
make test               # pytest + ruff + TypeScript + Vitest
```

### On Windows

Windows has no `make`, so run the commands behind it. In PowerShell, from the repo root, once:

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }    # then put both keys in .env
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
cd frontend
npm.cmd ci
cd ..
```

To start it, open two PowerShell windows in the repo root. The backend:

```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --env-file ../.env
```

The website, on http://localhost:5173:

```powershell
cd frontend
npm.cmd run dev
```

`npm.cmd` instead of `npm`, because PowerShell often blocks the `npm` script.

### Tests and checks

Set `TEST_DATABASE_URL` to a Postgres server to run the database tests on it as well (each test uses a
schema of its own and removes it). CI does this on every push.

To run it the way Vercel does: `npm i -g vercel`, then `vercel dev --local` from the repo root
(http://localhost:3000).

One real end-to-end check: `.venv/bin/python scripts/smoke_test.py --url http://localhost:8000`.

## Deploy

**Vercel (the live demo).** Import the GitHub repo as a new project, keep the **Services** preset
and root `./` (`vercel.json` defines both services), and add these environment variables:

| Name | Value |
|---|---|
| `NEBIUS_API_KEY` | your Nebius Token Factory API key |
| `TAVILY_API_KEY` | your Tavily API key |
| `MODEL_FAST` | `nvidia/Nemotron-3_5-Lightning` |
| `MODEL_JUDGE` | `nvidia/Nemotron-3.5-Super-VL` |
| `DATABASE_URL` | optional: a Postgres address (for example Neon). Without it, Vercel forgets checks, limits and API keys, and accounts are off |

Every other setting has a default (see `.env.example`). After deploying, `/api/health` should list
both models.

**Docker (any container host).** `docker build -t verity .` builds one image with the frontend and
backend. It listens on `$PORT` (default 8000) and needs the first 4 variables above. Set
`DATABASE_URL` too, or keep `/data` on a volume. Otherwise a new container starts without the old
checks and accounts; in that case set `ACCOUNTS_ENABLED=false`. `deploy/` also has
scripts for a Nebius AI Cloud Serverless Endpoint, which the live demo does not use.

## Limitations

- Verity depends on what web search finds, and it can be wrong. Treat a verdict as a starting point
  for your own reading, not a final answer.
- Not for medical, legal or financial decisions.
- English is the best tested language.
- Without `DATABASE_URL`, past checks are stored per server instance, so share links can stop working
  after a redeploy or when the host shuts an idle instance down.

## License and team

MIT (see `LICENSE`). Built by the Verity team.
