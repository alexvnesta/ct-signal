# CT Signal

**Live → [ctsignal.org](https://ctsignal.org)** (mirror:
[ct-signal.vercel.app](https://ct-signal.vercel.app)) · Deck → [/slides](https://ct-signal.vercel.app/slides) · Hack for Humanity · Challenge 4: CTData.org, Made Conversational

News happens → CT data answers. A continual loop that makes CTData.org
conversational **in reverse**: it asks Connecticut the questions its news
cycle is already asking, and answers them only with fetched numbers.

- **The AI decides relevance, nothing else.** News arrives as language;
  Data Commons speaks DCIDs — summarizing intent and picking the query is
  the model's whole job. It never writes a number.
- **Every figure is fetched.** Each card's provenance drawer names the
  dataset, variable, data date, and the literal query that produced it.
- **Closed-set by design.** The model picks only from a curated catalog
  (`catalog/indicators.yaml`); an unmatched story produces no card, and
  cache fills are labeled `cache`. Degrades, never wrong.

- `docs/proposal.md` — problem, solution, rubric mapping, pitch
- `docs/use_cases.md` — six cards, each traced to a live test
- `docs/judge-qa.md` — adversarial Q&A drill, by judge, with tiebreaker doctrine
- `docs/newsroom.md` — the plan from demo → legit news site (decisions, ladder, ops)
- `docs/BLOG.md` — story anatomy, archive, topic desks, indicator files, QA gates
- `docs/LAUNCH.md` — launch checklist and external delivery proof
- `docs/data_sources.md` — validation log (incl. failures: BLS v1 dead,
  data.ct.gov search is network-wide, DC needs a free key)
- `docs/TRAFFIC.md` — weekly traffic notes from cookieless Vercel analytics
- `docs/architecture.md` / `docs/plan-6h.md`

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # paste free key from apikeys.datacommons.org
```

## Run

```bash
python validate.py                    # validate catalog DCIDs (needs key)
python run.py --demo --once           # demo mode: fixtures fill Data Commons gaps
python run.py --interval-min 15       # continual loop for event day
python -m http.server -d output      # local preview: http://localhost:8000
```

`--demo` merges fixture headlines and serves Data Commons cards from
`fixtures/` (labeled `cache` in the UI) so the demo survives a missing key
or bad WiFi. The CT grand-list card runs live with no key.

**Status (2026-12-25):** live end-to-end. 22 indicators, 169 real Connecticut
towns, 236 sitemap paths, 126 tests passing. The front page and story pages
follow the Upshot-style redesign: one lead, three supporting stories, town
lookup, six numbers, and a latest list; serif story body, sans labels, one
caveat box, and collapsed sources. Stories now open with the finding and the
neighbor comparison, then carry a “Why we asked this” box, a “What this means
at home” worked example, “How we got here,” “What we’re watching next,” and
“How we reported this.” The byline is “By the CT Signal desk, which is
automated.” The desk calls itself the Clerk internally; it is not a person and
never invents quotes. The Hartford skyline backdrop is back behind the wordmark
on the front page and story pages. Charts ship desktop and mobile SVGs,
captions name frequency, geography, and span, and Hartford assessments use the
36.75% residential ratio. Lighthouse 100/100/100/100 on the front page and
story; 98+ on the remaining surfaces. Every desk opens with an evergreen
explainer; every town file carries a computed narrative, a FY2027 property/car
tax calculator, six years of mill-rate history, and cross-links. `/towns` adds
a mill-rate map, filter, and lowest/highest tables; `/compare` puts two or
three towns side by side; `/week` archives the Monday brief. Every indicator
file and the town table also serve raw CSV (`observations.csv`, `towns.csv`)
for readers who want the numbers, not the formatting. Keys live in `.env`
(git-ignored). The pulse workflow is scheduled every 15 minutes, though GitHub
currently dispatches it roughly every 8 hours; the watchdog audits the live
site daily.

## Layout

- `catalog/indicators.yaml` — the closed set the LLM/heuristics may pick from
- `catalog/context.yaml` — evergreen indicator context and desk explainers
- `docs/WALKTHROUGH.md` — six persona walkthroughs, friction points, and the
  retention/distribution plan
- `src/ctsignal/` — feeds → questions → sources → cards → publish
- `output/feed.json`, `output/index.html` — deterministic published feed
- `story/<id>/` — permalink story pages; `archive/<YYYY-MM>/` — every card
  ever, as JSON; `feed.xml` + `sitemap.xml`; `/towns` + `/town/<slug>`
  desk; `/indicators` + `/indicator/<id>` reference files; `/topic/<desk>`
  desks; `/about` `/masthead` `/corrections` `/sources` `/privacy` — the
  news site layer (`src/ctsignal/newsroom.py`, `towns.py`, `pages.py`)

## Deploy

Git-integrated static deploy to Vercel; **GitHub Actions (`pulse` workflow)
is scheduled to run one cycle every 15 minutes** and pushes — the commit is
the deploy and the audit trail. GitHub's scheduler currently dispatches it
roughly every 8 hours, so the watchdog is the independent freshness check.
The `digest` workflow drafts Sunday and sends Monday, and fails unless
Buttondown records a delivery. The `pulse` workflow also runs a Monday-after-noon
fallback that sends the same draft only if it has zero deliveries, so a missed
digest cron does not strand the weekly email. The Bluesky step posts material card changes;
on Mondays, when no card clears the gate, it posts the latest `/week` brief
once. Vercel Web Analytics is live and cookieless — aggregate page-path counts,
no cookies or cross-site profiles. Needs repo secrets `DC_API_KEY`
+ `GEMINI_API_KEY`; without them pulses degrade to heuristics + keyless
Socrata, never break the feed.

```bash
./deploy.sh --deploy   # publish current output/ (what CI does)
./deploy.sh --once     # manual cycle + push (laptop, optional now)
./deploy.sh --pin      # snapshot feed to fixtures/, push
```

Live at https://ctsignal.org. `.env` (all API
keys) is git- and Vercel-ignored; `SITE_URL`/`CONTACT_EMAIL` override the
canonical URL/contact defaults. Deployment Protection is OFF (project
settings) so anyone can view.
