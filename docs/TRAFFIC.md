# Traffic notes

A weekly record of what readers actually do on `ctsignal.org`. Numbers come
from the [Vercel Web Analytics dashboard](https://vercel.com/alexvnestas-projects/ct-signal/analytics?period=30d)
(Production, cookieless aggregate counts), checked against Google Search
Console and Buttondown where they add detail. Vercel scripts load only on
production and are disclosed on `/privacy`.

Vercel's 30-day figure and Search Console's 28-day click count cover different
windows and count different things; do not compare them as the same metric.
Referrer domains that are obviously crawlers (e.g. `aocr.org`, a known
ByteDance crawler referrer) should be called out, not counted as readers.

## Week ending 2026-12-25 (2026-W52)

**30 days, Nov 25 – Dec 25, 2026:** 270 visitors, 313 page views, 93% bounce
rate. Daily visitors ranged from 0–3 on most days to a single spike above 40
around Dec 6.

**7 days, Dec 19 – Dec 25:** 57 visitors, 72 page views, 98% bounce rate.

Top pages, last 30 days (visitors):

| Page | Visitors |
|---|---:|
| `/` | 21 |
| `/indicator/household_income` | 17 |
| `/story/90255dce8175` — 147 violent crimes per 100k (2023) | 15 |
| `/compare` | 11 |
| `/indicator/median_home_value` | 8 |
| `/story/916a9da3173f` — median household income $100,056 | 8 |
| `/indicator/prime_age_participation` | 7 |

Referrers, last 30 days (visitors): `google.com` 18, `bing.com` 5,
`aocr.org` 3 (crawler), `duckduckgo.com` 2, `chatgpt.com` 1,
`gemini.google.com` 1, `search.yahoo.com` 1.

Other signals available on the same date:

- Google Search Console email (28 days ending Nov 9, 2026): 5 clicks.
- Buttondown (Dec 1 monthly digest): 2 subscribers, 5 Bluesky followers;
  one organic subscriber came through `ctsignal.org/` on Oct 7.
- `data/interactions.json`: 5 events from Oct 3–6, likely test votes. No
  organic votes yet, so the attention-based question ranking has no reader
  signal to learn from.
- The W52 weekly email was reconstructed from the Dec 27 feed snapshot and
  sent Dec 29 (2 deliveries) after Sunday's draft job crashed on a missing
  `altair` install in `digest.yml`. The workflow now installs
  `requirements.txt`, and `data/digests/2026-W52.{html,json}` is the frozen
  issue behind both the email and `/week/2026-W52`.

### What we can learn

- **Search and AI answers are the intake, not social.** Google leads, with
  Bing, DuckDuckGo, Yahoo, ChatGPT and Gemini behind it. Excluding the
  `aocr.org` crawler, every listed referrer is a search or answer engine.
- **Indicator files do real work.** `/indicator/household_income` and
  `/indicator/median_home_value` draw more visitors than most stories, and
  `/compare` is fourth. People come for a measure, not a daily feed.
- **Income, home value and crime are the questions with pull.** Those three
  topics account for the top non-homepage pages. They are good candidates for
  deeper context, cross-links and periodic follow-ups.
- **One-page visits dominate.** 93% bounce over 30 days (98% over 7) means
  almost nobody clicks through from an indicator file to a related story or
  the compare tool. Internal links from indicator pages are the cheapest
  thing to test.
- **The Dec 6 spike is unexplained.** It could be a post, a newsletter issue
  or a crawler burst. Check what shipped that day before treating it as
  demand.

### Next week's checks

1. Repeat 30d and 7d counts; note whether the Dec 6 spike repeats.
2. Pull Search Console's query report, not just the click email, to see the
   actual search phrases.
3. Check whether `/week` and the Buttondown digest move story-page visits.
4. Watch for the first organic `/api/vote` events; until then, attention
   ranking is running on zero reader signal.

## Search Console read — 2026-12-29

Read directly from Search Console (domain property `ctsignal.org`, Performance
→ Search results and Indexing → Pages) alongside Vercel Analytics.

| Window | Clicks | Impressions | Avg. CTR | Avg. position |
|---|---:|---:|---:|---:|
| Last 28 days (Nov 30 – Dec 27) | 4 | 1,100 | 0.4% | 30.3 |
| Last 3 months (Sep 30 – Dec 27) | 13 | 2,630 | 0.5% | 27.6 |

Top queries, last 3 months (clicks / impressions):
`median household income ct by town` 1/6, `list all` 1/1,
`town of east granby` 1/1, `east haddam` 0/28, `ct signal` 0/24,
`working age usa` 0/22, `wilton ct` 0/15, `median income in ct` 0/5.
Last 28 days is dominated by town mill-rate queries (`manchester ct mill rate`
11 impressions, `farmington ct mill rate` 7, `mill rate naugatuck ct` 6,
`berlin ct mill rate` 4), all with 0 clicks so far.

Top landing pages, last 3 months: `/towns` 3 clicks / 147 impressions,
`/towns.html` 2/154, `/story/916a9da3173f` (household income) 1/97,
`/story/0125297ea839` (rent) 1/81, `/story/0785479c5e31` (weather) 1/55,
`/town/vernon` 1/47, `/` 1/33.

Indexing → Pages: **242 indexed, 15 not indexed** (6 "Page with redirect",
2 "Alternate page with proper canonical tag", 6 "Crawled – currently not
indexed", 1 "Discovered – currently not indexed"). No manual actions.
The canonical pair is `/towns.html` and `/privacy.html`, both serving 200
with `rel=canonical` to their extensionless URLs; the two story and two
legacy redirects (`/methodology`, `/sources`, `/story/a9f3ddd2243a`,
`/story/ed851796295a`) are now 308s. Added 301 redirects for
`/towns.html` and `/privacy.html` to consolidate the duplicate signal.

### What this changes

- **Impressions are town-level, not story-level.** The queries with real
  volume are `<town> ct mill rate` and `<town> ct`; the top landing pages
  are `/towns`, `/town/*`, and the income/rent stories. That is the same
  conclusion Vercel's referral and page data pointed to.
- **Position ~28 with 0.5% CTR is a ranking problem, not a crawl problem.**
  Google sees ~2,600 impressions a quarter but almost none reach page 1.
  More pages alone will not move this; deeper town-level content and
  internal links from indicator files into `/towns` and `/compare` are the
  levers.
- **Canonical cleanup is now a 301, not a 200 + canonical.** `/towns.html`
  alone had 154 impressions in 3 months while marked not indexed; Google
  should now consolidate those onto `/towns`.

### Town-page SEO pass (2026-12-29)

Google's snippet for `/town/manchester` opened with the grand-list sentence
even though the query was `manchester ct mill rate`. Changed town `<title>`
to include the exact FY2027 rate (`Manchester, CT Mill Rate FY2027 (41.00
mills) & Property Tax · CT Signal`), moved the mill-rate sentence to the
front of the lede, and added a "Towns with similar FY2027 mill rates" block
with six peer-town links on every `/town/*` file. Also added two new
local-finance datasets (tax-exempt property share, bonded debt per
resident) to town files and `/compare`. Measure in 2–4 weeks: GSC
position/CTR on `<town> ct mill rate` queries and Vercel `/town/*`
pageviews.
