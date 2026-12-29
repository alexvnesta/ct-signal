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
