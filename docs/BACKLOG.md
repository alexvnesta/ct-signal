# CT Signal — Autonomous Agent Backlog & Growth Runbook

This backlog is structured so a weekly local maintenance agent (DeepSeek Harness
on `local-vllm/deepseek-v4.1-flash`, \$0 API spend) can steadily grow CT Signal's
Connecticut depth, search footprint, and reliability with **at most one clean,
tested PR per week** for ~2 minutes of human review.

---

## Weekly Maintainer Loop (DeepSeek Harness)

1. **Read** `AGENTS.md` first (all UX, chart, copy, and deploy invariants apply).
2. **Triage health:** inspect `data/failures.log` and `data/watchdog.json`. Fix
   any broken upstream schema, failing endpoint, or linkcheck warning *before*
   starting a feature item.
3. **Pick ONE unchecked item** from the highest priority section below.
4. **Work in an isolated git worktree** (`git worktree add -b feat/<slug> ...`).
   Never edit directly in a dirty primary checkout.
5. **Live-verify before committing:** probe any new API/Socrata endpoint live
   first, verify row counts and town canonicalization against `data/towns.json`,
   and verify `test_prose_slop.py` passes on all new templates.
6. **Rebuild & verify everything:**
   - Run full site rebuild (`publish.publish(...)` + `scripts/make_story_covers.py` + `scripts/make_digest.py`)
   - Run full test suite (`python -m unittest discover -s tests`)
   - Run `audit.internal_links()` and `audit.sitemap_gaps()` (both must return `[]`)
7. **Open 1 clean PR** summarizing the verified live numbers, changed files, and
   test counts. Never merge directly to `master` without human review when
   adding new datasets or UI surfaces.

---

## Weekly Distribution Loop (Sunday Evening, ~30s Human Approval)

1. Run `python3 scripts/weekly_social_draft.py` to refresh `output/weekly-draft.md`.
2. Present the four channel drafts (LinkedIn, `r/Connecticut`, Local Facebook
   Town Group / Nextdoor, Bluesky weekly thread) to Alex for 30-second approval.
3. **Community & Platform Guardrails (Non-Negotiable):**
   - **Never scrape private Facebook groups or Nextdoor.** Personal community
     threads are not public datasets and scraping violates platform ToS and
     reader trust.
   - **Never auto-post with bots to Reddit, Facebook groups, or Nextdoor.**
     Human-posted neighborly receipts only; organic sharing is driven by the
     1-click *"Copy town summary to share"* buttons on `/town/*` and `/compare`.
   - Automated posting is restricted to official API channels (Buttondown weekly
     digest + Bluesky via `scripts/ci_post_bsky.sh` with material-change gating).

---

## Prioritized Backlog

### P1 — High-Impact Connecticut Datasets (Keyless / Public APIs)

- [x] **Municipal Long-Term Debt per Capita (`ej6f-y2wf`)** — shipped 2026-12-29.
  - New `socrata.debt_per_capita` adapter divides
    `bonded_long_term_debt` by `population_state_dept_of_public_health`,
    excludes the parenthetical Groton (City) sub-entity, and yields 169
    towns (West Hartford $7,023 highest, statewide town median $1,741,
    FY ending 2023). Fixture test in `tests/test_reliability.py`, rows on
    `/story/f38a0fb3572a`, `/indicator/municipal_debt_per_capita`, every
    `/town/*` file and `/compare`.
- [x] **Tax-Exempt Property Share by Town (`xgef-f6jp`, `Tax exempt property as a percent of total`)** — shipped 2026-12-29.
  - Adapter now supports `scale`/`precision` (OPM stores 0–1 fractions),
    fixture test in `tests/test_reliability.py`, 169 towns verified
    (Mansfield 60.1% highest, statewide median 7.8%, grand list 2023);
    appears on `/story/06a9b9f00dfa`, `/indicator/tax_exempt_share`,
    every `/town/*` file and `/compare`.
- [ ] **CT Electric Vehicle Registrations by Town (`y7ky-5wcz`, `data.ct.gov`)**
  - *Why:* Live-updated Nov 2026 on `data.ct.gov`; high engagement for CT
    clean-energy & auto/credit-union underwriting prospects.
- [ ] **CT Residential Solar Installations by Town (`fvw8-89kt`, RSIP on `data.ct.gov`)**
  - *Why:* Pairs naturally with Eversource / Northeast electricity rate coverage
    and CT solar/heat-pump underwriting prospects.
- [ ] **CT EdSight / School Chronic Absenteeism or Graduation Rate by District**
  - *Why:* High-search-intent parent & homebuyer data alongside per-pupil
    spending on `/town/*` and `/compare`. Verify official CSDE open-data endpoint.

### P2 — Town Utility, Retention & SEO Polish

- [x] **Upgrade per-town share cards (`scripts/make_town_covers.py`)** — shipped 2026-12-29.
  - Added a second strip with FY2027 mill rate and 2024 median home sale
    (plus ranks) beneath the five Census numbers on all 169 PNGs.
- [x] **Add Mill Rate + 2024 Home Sale Price to `/towns` choropleth map pills** (shipped 2026-11-27 alongside 6-year mill rate history, Home/Car tax calculator toggle, and 10 lowest vs. 10 highest mill rates)
  - `/towns` now defaults to the FY2027 CT Mill Rate Map and supports 2024 home sales, school spending, and all 5 ACS Census measures.
- [x] **Print-friendly town dossier on `/town/*`** — shipped 2026-12-29.
  - "Print town sheet" button plus scoped `@media print` CSS hides nav,
    calculator, and chrome, and renders a clean 2-page dossier on the
    data-richest town (Hartford) with a printed URL/date header.
- [ ] **Saved-town annual change alerts (Buttondown tag flow)**
  - *Why:* Optional tag-based subscribe (`town:west-hartford`) so readers get an
    email when their specific town's mill rate, home sales, or grand list updates.

### P3 — Monetization & Partnership Milestones (Human-Led)

- [x] **Flip Vercel Web Analytics toggle ON in Vercel Dashboard** (enabled 2026-11-27 on free Hobby tier; triggers fresh edge mount of `/_vercel/insights/script.js`)
  - Code (`/_vercel/insights/script.js`) and `/privacy` disclosure are live; aggregate cookieless path/referrer counts are active.
- [x] **Baseline review (Search Console + Vercel Analytics + Buttondown)** — 2026-12-29.
  - 30-day Vercel: 270 visitors, 313 page views, 93% bounce; 18 Google
    referrals. Search Console 3-month: 13 clicks / 2,630 impressions,
    avg. position 27.6, town mill-rate queries leading. Buttondown: 2
    subscribers, 5 Bluesky followers. Full numbers in `docs/TRAFFIC.md`.
- [ ] **Outreach wave 1 (once >= 500–1,000 CT digest subscribers or steady `/town/*` search traffic)**
  - Send 10 short, proof-backed outreach notes pointing to `/partner` and
    `/week` to CT credit unions, regional real estate brokerages, clean-energy
    installers, and CTData / local newsrooms.
