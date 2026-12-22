# News search: Auto and News modes

Verity can search news articles instead of the general web. It is off until you choose a
provider.

## Which provider

| | `tavily` | `gdelt` | `gnews` | `newsdata` |
| --- | --- | --- | --- | --- |
| Cost | 1 Tavily credit per search, 2 with advanced depth | Free | Free plan; Essential is EUR 49.99 a month | Free plan; Basic is $199.99 a month |
| Commercial use | Allowed on every plan | Allowed | Not on the free plan; allowed on Essential | Unclear for the free plan: the terms contradict each other and the FAQ asks you to subscribe |
| Credit to show | None that we know of | "The GDELT Project" with a link to <https://www.gdeltproject.org/> | Check your plan | Check your plan |
| Key | The `TAVILY_API_KEY` you already have | None | `NEWS_API_KEY` | `NEWS_API_KEY` |
| Text to quote | Page text comes with the result | Titles only, so Verity must read the pages | Short snippet, and Verity reads the pages | Short snippet, and Verity reads the pages |
| Coverage | The last `NEWS_LOOKBACK_DAYS` days | About the last 3 months | The free plan delays articles by about 12 hours | The latest news; `NEWS_LOOKBACK_DAYS` is not used |
| Limits | Your Tavily credits and rate limit | One search per 5 seconds | The quota of your plan | The quota of your plan |

Prices and terms were checked in December 2026. Check them again before you rely on them.

**For a paid product use `tavily`.** It needs no new account, the licence is clear, and the
page text arrives clean, so Verity downloads no pages itself. **`gdelt` is the free option.** It
is slower, and it can find fewer usable sources, because every page has to be read first.

## Turn it on or switch

In `.env`, or in the environment settings of your host:

```
NEWS_PROVIDER=tavily       # or gdelt, gnews, newsdata; empty = off
NEWS_API_KEY=...           # only for gnews and newsdata
```

Restart the backend. `GET /api/health` then returns `"news_search": true`, and the input box
shows an **Auto | News** toggle. Nothing else changes when you switch; each provider has its own
cached results.

With billing on (`PADDLE_API_KEY` is set), the app does not start on `gnews` or `newsdata` until
you set `NEWS_COMMERCIAL_LICENSE=true`. Do that only once you have a plan that allows commercial
use.

Other settings, all optional:

| Setting | Default | Notes |
| --- | --- | --- |
| `NEWS_MAX_RESULTS` | 8 | Per search. At most 20 for `tavily` and 10 for `gnews`. |
| `NEWS_LOOKBACK_DAYS` | 30 | At most 90 for `gdelt`. |
| `NEWS_QUERIES_PER_CLAIM` | 2 | |
| `NEWS_MIN_SOURCES` | 3 | Fewer than this and one web search tops them up. |
| `NEWS_FETCH_PAGES` | true | Not used by `tavily`. `gdelt` always reads the pages, because it has no other text. |

`tavily` also follows `TAVILY_SEARCH_DEPTH`, `TAVILY_CHUNKS_PER_SOURCE` and `TAVILY_RAW_CONTENT`.
With the last one off, quotes can only come from Tavily's snippet.

## What the modes do

| Mode | Behaviour |
| --- | --- |
| `auto` (default) | The fast model marks each claim as time-sensitive or not while planning its searches (`time_sensitive` in the query plan). Recent-event claims go to the news provider; settled facts go to web search. |
| `news` | Every claim goes to the news provider first. |
| `web` | Web search only. |

`POST /api/checks` and `/api/checks/stream` accept `"mode": "auto" | "news" | "web"` next to
`text` or `url`.

A claim that goes to the news provider makes up to `NEWS_QUERIES_PER_CLAIM` news searches, then:

- `NEWS_MIN_SOURCES` or more sources: no web search.
- Fewer: one web search tops them up.
- The provider is down, out of quota, refuses the key, is too busy, or none of the articles it
  found can be read: the claim uses normal web search. A news outage never fails a check.

A claim card says when news search was used, alone or topped up by web search, and how many
independent outlets have a verified quote. Without that line the claim used web search only. Stored checks record it as `search: "web" | "news" | "mixed"`.

## Quotes and sources

Quotes are verified against the page text exactly like quotes from web search. If a page cannot
be read (blocked, paywalled, not HTML, too slow), the provider's snippet is used. GDELT has no
snippet, so such an article is dropped: a title alone cannot back a quote, and it does not count
towards `NEWS_MIN_SOURCES`. The same goes for a GDELT article whose text has nothing to do with
the claim. Page text is treated as untrusted data, like everything else from the web.

News results follow the cache rules of web search. They are kept until the end of the day (UTC), for
at most `SEARCH_CACHE_HOURS` and no longer than `CLAIM_CACHE_HOURS_RECENT`; they are kept apart per customer when `SHARE_CACHE_BETWEEN_CUSTOMERS=false`, and a check that asks for
a fresh search skips them and stores new ones. Results of a failed search are not kept.

## How GDELT is used

- **Keywords.** GDELT wants every word of a query in the article, so a whole question finds
  nothing. Verity reduces each query to at most 5 words: names (capitalised words) and numbers
  first, at most 4 of them if there are other words, then the other words from the left. Words
  such as "fact check", "latest" and "official" are dropped. So are month names and years within
  the days searched, because the search is already limited to those days. Words and numbers of
  one or two characters ("EU", "18") and decimals ("4.75") are dropped as well, because GDELT
  refuses a query with a word that is too short.
- **No query syntax.** Only letters and digits are sent, so quotes, brackets, `OR` or
  `site:example.com` in a query written by the model cannot change the search.
- **Waiting.** Searches wait in one queue per process, 5.5 seconds apart, first come first
  served. A search that would wait more than 30 seconds is not sent, and the claim uses web
  search. One check with 3 claims (6 searches) just fits. If you run several processes, each has
  its own queue; together they can go over GDELT's limit, which then answers with HTTP 429 and
  the claim uses web search.
- **Agency stories.** Many sites carry the same story under the same title. Only the first one is
  used.
- **Credit.** Show "The GDELT Project" with a link to <https://www.gdeltproject.org/> wherever its
  results are shown. The site does this by itself when `NEWS_PROVIDER=gdelt`
  (`frontend/src/components/GdeltCredit.tsx`). Do the same in an app that uses the API.

## How article pages are downloaded

Only for `gdelt`, `gnews` and `newsdata`; the code is in `backend/app/webpage.py`. The addresses
come from other people, so they could point into your own network. For every request, also after a
redirect:

- Only `http` and `https` on ports 80 and 443, and no user name or password in the URL.
- The host name is looked up first. If any address behind it is not public (private, loopback,
  link-local, shared, multicast, cloud metadata, or one of these inside an IPv6 address), nothing
  is requested.
- The connection goes to the address that was checked, so a second DNS answer changes nothing. The
  TLS certificate is still checked against the host name.
- At most 3 redirects. No cookies.
- HTML only, at most 1.5 MB after decompression, and 10 seconds for everything together.

Before, redirects were followed first and checked afterwards, and host names were not looked up.

**Proxies.** Page downloads ignore `HTTP_PROXY` and `HTTPS_PROXY`: a proxy would look up the host
again, after the check. If your server can only reach the internet through a proxy, no page can
be read. `tavily` does not notice, `gnews` and `newsdata` use their snippets, and `gdelt` always
falls back to web search. Calls to the news APIs themselves do use the proxy.

The key for GNews and NewsData.io is part of the request URL. Verity hides it in the log lines
that the HTTP library writes, and never puts that URL in an error.

None of the four providers is used as an AI service. The only models are the NVIDIA models through
Nebius, and Tavily is never asked for an AI answer.

## Benchmark

```bash
.venv/bin/python scripts/run_eval.py --search web    # baseline
.venv/bin/python scripts/run_eval.py --search auto
.venv/bin/python scripts/run_eval.py --search news
```

Only a full `--search web` run updates `eval/results/latest.json`. The news providers have not
been compared on the benchmark yet.
