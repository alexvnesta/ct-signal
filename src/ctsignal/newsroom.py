"""Newsroom site layer: story pages, archive, RSS, JSON feed, sitemap.

Durable, linkable objects — the atom of a news site — published beside the
rolling feed. Everything is static and committed, so git history doubles as
the audit trail. Absolute URLs (canonical, OG, RSS) use SITE_URL; on-site
navigation stays root-relative so the deploy preview works on any host.
"""
from __future__ import annotations

import csv
import datetime as dt
import email.utils
import html
import io
import json
import re
import shutil

import yaml

from . import angles, config, releases, theme, util

_ESC = html.escape


def _parse(ts: str) -> dt.datetime:
    return dt.datetime.fromisoformat(ts)


def _rfc822(ts: str) -> str:
    return email.utils.format_datetime(_parse(ts))


def _pretty(ts: str) -> str:
    d = util.et(ts)
    return f"{d:%B} {d.day}, {d.year}, {util.clock(d)}"


def _pretty_time(ts: str) -> str:
    """Same Eastern wall clock, machine-readable."""
    return f'<time datetime="{ts}">{_pretty(ts)}</time>'


def _day(ts: str) -> str:
    return ts[:10]


def _short_date(ts: str) -> str:
    d = util.et(ts)
    return f"{d:%B} {d.day}, {d.year}"


def _data_date(value) -> str:
    """Human label for the observation date carried by a card. Annual
    vintage ('2025'), monthly ('2026-10'), daily ('2026-11-21'), and the
    local fiscal label ('FY2027') all stay honest instead of being forced
    into one timestamp shape."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            d = dt.date.fromisoformat(text)
            return f"{d:%B} {d.day}, {d.year}"
        if re.fullmatch(r"\d{4}-\d{2}", text):
            d = dt.date.fromisoformat(text + "-01")
            return f"{d:%B} {d.year}"
        if re.fullmatch(r"\d{4}", text):
            return text
    except ValueError:
        pass
    return text


def _headline_date(value: str) -> str:
    """Compact month form for display type; the byline keeps the full date."""
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            d = dt.date.fromisoformat(value)
            return f"{d:%b} {d.day}, {d.year}"
        if re.fullmatch(r"\d{4}-\d{2}", value):
            d = dt.date.fromisoformat(value + "-01")
            return f"{d:%b} {d.year}"
    except ValueError:
        pass
    return value


def _display_prose(text: str) -> str:
    """Render prose dates the way people say them. The card JSON keeps ISO
    for machines; the page keeps months for readers."""
    return re.sub(r"\b\d{4}-\d{2}(?:-\d{2})?\b",
                  lambda m: _data_date(m.group(0)), str(text))


_TOPIC_LABELS = {"local-finance": "Taxes", "equity": "Equity",
                 "justice": "Justice", "weather": "Weather",
                 "housing": "Housing", "economy": "Economy"}
_DESK_LABELS = {"stackup": "Economy desk", "local": "Towns desk",
                "national": "National desk", "ct": "Connecticut desk"}


def topic_label(topic: str) -> str:
    return _TOPIC_LABELS.get(str(topic), str(topic).replace("-", " ").title())


def desk_label(stream: str) -> str:
    return _DESK_LABELS.get(str(stream), str(stream).replace("-", " ").title() + " desk")


def _finding(card: dict) -> str:
    """The headline is the finding, not the standing question. Derived from
    the answer so every page is reproducible from its own card JSON; the
    question survives as the deck, never as a duplicated H1."""
    if card.get("indicator") == "mill_rates":
        m = angles.mill_rates(card)
        if m and m["top_bill_town"] != m["top_town"]:
            return (f"{m['top_town']} has Connecticut's highest tax rate. "
                    f"On a $300,000 house, {m['top_bill_town']}'s bill is higher")
    raw = str(card.get("answer_text") or card.get("question") or "").strip()
    # The answer often carries a receipt tail after an em dash; the headline
    # needs the finding before it.
    raw = raw.split(" — ")[0]
    # First sentence only, so a reporting caveat does not become display type.
    raw = re.split(r"(?<=[.!?])\s+", raw)[0]
    # Peer-rank comparisons belong in the lede, not the headline.
    raw = re.sub(r",\s+(?:the\s+)?\d+(?:st|nd|rd|th)-[A-Za-z][A-Za-z-]*"
                 r"\s+of\s+\d+\s+peers\.?$", "", raw)
    raw = re.sub(r",\s+the fastest growth of \d+ towns\.?$", "", raw)
    raw = re.sub(r",\s+adding \$[\d.]+[BMK]\.?$", "", raw)
    raw = re.sub(r",\s+\d+(?:\.\d+)? times .*\.?$", "", raw)
    # A few indicators use a town-first preamble. This is a plain-language
    # compression of the same fact, not a second claim.
    raw = re.sub(r"\bled the \d+ towns measured in\b",
                 "led Connecticut towns in", raw)
    # Raw ISO dates belong in JSON, not display type.
    raw = re.sub(r"\b\d{4}-\d{2}(?:-\d{2})?\b",
                 lambda m: _headline_date(m.group(0)), raw)
    # If a future template still produces a long line, fall back to the
    # first comma clause rather than letting the H1 run to four lines.
    if len(raw) > 95:
        cut = raw.find(", ")
        if cut >= 55:
            raw = raw[:cut]
    raw = raw.rstrip(" .")
    return raw or str(card.get("question") or "").strip()


def _peer_label(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return f"{n} peers"
    if n == 51:
        return "50 states and D.C."
    if n == 52:
        return "50 states, D.C. and Puerto Rico"
    return f"{n} peers"


def _sort_time(card: dict) -> str:
    """Latest public change: first publish or a later data revision."""
    return max(str(card.get("generated_at") or ""),
               str(card.get("revalidated_at") or ""))


def _story_lede(card: dict) -> str:
    """Continuation lede that avoids repeating the H1 finding word-for-word.
    Derived strictly from answer_text without inventing numbers or claims."""
    full = _display_prose(str(card.get("answer_text") or "")).strip()
    if not full:
        return ""
    finding = _finding(card)
    if finding and full.rstrip(".").lower() == finding.rstrip(".").lower():
        return ""
    if finding and full.startswith(finding + ", "):
        tail = full[len(finding) + 2:].strip()
        if tail.startswith("the "):
            if "peer" in tail:
                out = "That ranks " + tail[4:]
                out = re.sub(r"of (\d+) peers", lambda m: f"of {_peer_label(m.group(1))}", out)
                return out.rstrip(".") + "."
            return "That is " + tail
        return "That is " + tail
    if " — " in full:
        tail = full.split(" — ", 1)[1].strip()
        if tail:
            return tail[:1].upper() + tail[1:]
    if ", adding " in full:
        tail = full.split(", adding ", 1)[1].strip()
        if tail:
            subject = finding.split(" led ", 1)[0] if " led " in finding else "That"
            return f"{subject} added {tail}"
    return full


def _chart_svg_src(card: dict) -> str | None:
    """Cache-busted URL for a card's server-rendered paper SVG, or None."""
    svg = config.ROOT / "assets" / f"chart-{card['id']}.svg"
    if not svg.exists():
        return None
    stamp = svg.with_name(svg.name + ".ver")
    try:
        ver = f"?v={stamp.read_text().strip()[:12]}"
    except OSError:
        ver = ""
    return f"/assets/chart-{card['id']}.svg{ver}"


def permalink(card: dict) -> str:
    return f"{config.SITE_URL}/story/{card['id']}"


def _spec_json(obj) -> str:
    # Chart islands are JSON-in-HTML: neutralize both "</" and "<!--" so no
    # external string (town names, feed text inside altair data) can flip the
    # parser state; absolute us.json for deep story pages.
    blob = json.dumps(obj, sort_keys=True, default=str).replace("</", "<\\/")
    blob = blob.replace("<!--", "<\\u0021--")
    return blob.replace('"us.json"', f'"{_ESC(config.SITE_URL)}/us.json"')



def _trigger_html(card: dict) -> str:
    prefix, title = theme.trigger_parts(card)
    return (f'<div class="card"><h2 class="label">In the news</h2>'
            f'<div style="font-size:1.05rem;line-height:1.35">{prefix}{title}</div></div>')


def _provenance_html(card: dict) -> str:
    cites = "<br>".join(f'<a href="{_ESC(c)}">{_ESC(c)}</a>' for c in card["citations"])
    vals = card.get("answer_values") or {}
    if vals.get("date"):
        data_date = f' · data as of <b>{_ESC(_data_date(str(vals.get("date"))))}</b>'
    else:
        data_date = ' · data vintage: see query above'
    cache = ' <span class="badge">cache</span>' if card.get("cache") else ""
    return (f'<div class="card provenance"><h2 class="label">'
            f'Provenance · fetched, never written</h2>'
            f'<div class="meta">dataset: {cites}<br>query: <code>{_ESC(str(card["query"]))}</code>'
            f'<br>published {_pretty_time(card["generated_at"])}{data_date}{cache}</div></div>')


def _story_og(card: dict) -> str | None:
    """Per-story cover if generated (scripts/make_story_covers.py); the
    generic cover otherwise. Checked at build time so a missing PNG never
    yields a 404 og:image."""
    p = _cover_path(card)
    return f"{config.SITE_URL}/assets/story-{card['id']}.png" if p else None


def _cover_path(card: dict):
    """The story's OG card on disk, or None (generic og-cover fallback)."""
    p = config.ROOT / "assets" / f"story-{card['id']}.png"
    return p if p.exists() else None


def _thumb_path(card: dict):
    """Sentence-free board thumbnail (same generator), or None — a missing
    PNG never yields a broken img on the board."""
    p = config.ROOT / "assets" / f"story-{card['id']}-thumb.png"
    return p if p.exists() else None


def _place_line(card: dict) -> str:
    """One derived sentence about where the middle of the pack sits, computed
    from the chart rows the card already carries. Nothing is invented: the
    only number is the median of the peers being shown. Percent indicators
    say points, because a difference of two percents is not two percent."""
    if card.get("stream") != "stackup":
        return ""
    values = (card.get("chart") or {}).get("data", {}).get("values") or []
    peers = [float(v["value"]) for v in values if "value" in v]
    if len(peers) < 40:
        return ""
    ours = [float(v["value"]) for v in values if v.get("highlight") and "value" in v]
    if not ours:
        return ""
    peers.sort()
    mid = len(peers) // 2
    median = (peers[mid] if len(peers) % 2
              else (peers[mid - 1] + peers[mid]) / 2)
    gap = ours[0] - median
    money = card["answer_text"].count("$") > 0
    if money:
        med_txt = f"${abs(median):,.0f}"
        gap_txt = f"${abs(gap):,.0f}"
    elif card["answer_text"].count("%") > 0:
        med_txt = f"{abs(median):.1f}%"
        step = 0.1
        gap_txt = f"{abs(gap):.1f} points"
        if abs(gap) < step:
            gap_txt = f"{abs(gap):.2f} points"
    else:
        dec = 0 if abs(median) >= 10 else 1
        fmt = f"{{:,.{dec}f}}"
        med_txt = fmt.format(abs(median))
        gap_txt = fmt.format(abs(gap))
        if "100k" in card["answer_text"]:
            med_txt, gap_txt = f"{med_txt} crimes", f"{gap_txt} crimes"
    if abs(gap) < 1e-9:
        return ""
    side = "above" if gap > 0 else "below"
    title = card.get("chart", {}).get("title", {}).get("text", "").lower()
    cadence = " a month" if "rent" in title else ""
    return (f'<p class="meta" style="margin:.7rem 0 0">Half the peer group '
            f'sits under {med_txt}{cadence}. Connecticut is {gap_txt} {side} '
            f'the middle.</p>')


def _chart_span(card: dict) -> tuple[str, str]:
    """First and last date in a chart's own data, across layers. Captions
    should describe the picture the reader sees, not a remembered series."""
    chart = card.get("chart") or {}
    dates: list[str] = []

    def walk(obj):
        if isinstance(obj, dict):
            data = obj.get("data")
            if isinstance(data, dict) and isinstance(data.get("values"), list):
                for row in data["values"]:
                    if isinstance(row, dict) and isinstance(row.get("date"), str):
                        dates.append(row["date"])
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for value in obj:
                walk(value)

    walk(chart)
    return (min(dates), max(dates)) if dates else ("", "")


def chart_intro(card: dict, *, on_home: bool = False) -> tuple[str, str]:
    """(caption, aria-label) for a card's primary chart — the honest artwork
    line, shared by the story page and the home hero so the lead's picture
    is never a different sentence from the story's picture."""
    kind = card.get("chart_kind", "rank_strip")
    src_tail = ("Source and query on the story page."
                if on_home else "Source and query below.")
    if card.get("stream") == "national":
        if card.get("series_freq") == "daily":
            chart = card.get("chart") or {}
            names = (((chart.get("encoding") or {}).get("color") or {})
                     .get("scale") or {}).get("domain") or []
            named = ("Bradley Intl (orange) and Danbury (gray)"
                     if names == ["Bradley Intl", "Danbury"]
                     else ", ".join(names) or "the stations")
            latest = (card.get("answer_values") or {}).get("date")
            tail = (f"the window ends {_display_prose(str(latest))}"
                    if latest else "the newest observation is at the right edge")
            desc = (f"Daily station readings, {named}, each measured against "
                    f"its own 1991–2020 normals; {tail}. {src_tail}")
            label = (f'Daily station trend chart for '
                     f'“{_display_prose(card["question"])}”. '
                     f'{_display_prose(card["answer_text"])}')
            return desc, label
        freq = card.get("series_freq")
        cadence = ("Weekly" if freq == "weekly" else
                   "Quarterly" if freq == "quarterly" else "Monthly")
        first, last = _chart_span(card)
        title_obj = (card.get("chart") or {}).get("title")
        title_text = (title_obj.get("text") if isinstance(title_obj, dict)
                      else str(title_obj or ""))
        hay = (title_text + " " + str(card.get("answer_text") or "")).lower()
        if "connecticut" in hay:
            subject = "Connecticut"
        elif "northeast" in hay:
            subject = "Northeast urban"
        else:
            subject = "US"
        span = (f", {first[:4]}–{last[:4]}" if first and last else "")
        desc = (f"{cadence} {subject} series{span}; the newest observation "
                f"is at the right edge. {src_tail}")
        label = (f'{subject} trend chart for “{_display_prose(card["question"])}”. '
                 f'{_display_prose(card["answer_text"])}')
        return desc, label
    if card.get("stream") == "local":
        # Derived from the chart's own data: a memorized sentence fitted
        # one dataset and lied about the next (it claimed grand-list
        # growth under a mill-rate chart for exactly one commit).
        chart = card.get("chart") or {}
        ct = chart.get("title") or {}
        what = ct.get("text") if isinstance(ct, dict) else str(ct)
        cd = (chart.get("data") or {}).get("values", [])
        hl = next((r.get("state") for r in cd if r.get("highlight")), None)
        desc = (f'{what or "Connecticut towns ranked"}; '
                f'{f"{hl} highlighted in orange" if hl else "ranked first to last"}'
                f". {src_tail}")
        label = (f'Town ranking chart for '
                 f'“{_display_prose(card["question"])}”. '
                 f'{_display_prose(card["answer_text"])}')
    elif kind == "trend":
        first, last = _chart_span(card)
        span = f", {first[:4]}–{last[:4]}" if first and last else ""
        desc = ("Monthly series, Connecticut (orange) against the United "
                f"States average{span}. {src_tail}")
        label = (f'Time-trend chart for '
                 f'“{_display_prose(card["question"])}”. '
                 f'{_display_prose(card["answer_text"])}')
    else:
        m = re.search(r"of (\d+) peers", str(card.get("answer_text") or ""))
        n = int(m.group(1)) if m else None
        rows = len(((card.get("chart") or {}).get("data") or {}).get("values", []))
        if n and rows and rows < n:
            if rows <= 10:
                desc = ("Top 10 peers; Connecticut highlighted in orange. "
                        f"{src_tail}")
            else:
                desc = ("Top 10 peers, plus Connecticut; Connecticut "
                        f"highlighted in orange. {src_tail}")
        else:
            desc = ("Every peer ranked; Connecticut highlighted in orange. "
                    f"{src_tail}")
        label = (f'Peer ranking chart for '
                 f'“{_display_prose(card["question"])}”. '
                 f'{_display_prose(card["answer_text"])}')
    return desc, label


def _vote_widget(card: dict) -> str:
    """First-party attention, no cookies: one beacon per page view, one vote
    per browser (localStorage). Counts are stored, never displayed — a young
    paper should not print its small numbers in public. Votes are explicit
    clicks only: an automatic page-view beacon records a reader’s presence
    without consent, and we removed ours (2026-10-06) rather than argue
    that first-party counts are not tracking."""
    vid = card["id"]
    return f"""<div class="vote"><span>Was this story useful?</span>
<button data-v="u" aria-label="yes, mark this story useful"><svg class="bolt" viewBox="0 0 12 18" aria-hidden="true" style="width:.72em;height:1em"><path fill="currentColor" d="M7.4 0 0 10.6h4.7L3.2 18l8.8-11.2H6.9L8.9 0z"/></svg> Yes</button>
<button data-v="d" aria-label="no, not useful yet">No</button></div>
<script>
(() => {{
  const k = "ctv:{vid}", id = "{vid}";
  const bs = document.querySelectorAll(".vote button");
  const lock = (d) => bs.forEach((b) => {{ b.disabled = true;
    if (b.dataset.v === d) b.setAttribute("data-chosen", ""); }});
  const done = localStorage.getItem(k);
  if (done) lock(done);
  else bs.forEach((b) => b.onclick = () => {{
    localStorage.setItem(k, b.dataset.v); lock(b.dataset.v);
    fetch("/api/vote", {{ method: "POST",
      body: JSON.stringify({{ id, dir: b.dataset.v === "u" ? "up" : "down" }}) }})
      .catch(() => {{}});
  }});
}})();
</script>"""


def _siblings_html(card: dict, cards: list[dict]) -> str:
    """Trigger-grouping: one headline can open several honest questions;
    the story pages point at each other instead of pretending to be alone."""
    url = (card.get("headline") or {}).get("url")
    if not url:
        return ""
    sibs = [c for c in (cards or [])
            if c.get("id") != card["id"]
            and (c.get("headline") or {}).get("url") == url]
    if not sibs:
        return ""
    lis = "".join(f'<li style="padding:.2rem 0">'
                  f'<a href="/story/{c["id"]}">{_ESC(_finding(c))}</a></li>'
                  for c in sibs)
    label = "Same headline, more honest questions"
    if str((card.get("headline") or {}).get("source") or "").lower() == "ct signal":
        label = "More from the same record"
    return (f'<div class="card"><h2 class="label">{label}</h2>'
            f'<ul style="list-style:none;margin:.2rem 0 0;padding:0">{lis}'
            f'</ul></div>')


_TOWN_METRIC = {"household_income": ("income", "income"),
                "poverty": ("poverty", "poverty"),
                "median_rent": ("rent", "gross rent"),
                "median_home_value": ("value", "home value")}


def _same_story(a: dict, b: dict) -> bool:
    if a.get("id") == b.get("id"):
        return False
    va = a.get("answer_values") or {}
    vb = b.get("answer_values") or {}
    if (va.get("value") == vb.get("value")
            and str(va.get("date")) == str(vb.get("date"))
            and {a.get("indicator"), b.get("indicator")}
            == {"unemployment", "ct_unemployment"}):
        return True
    return _finding(a) == _finding(b)


def _related_html(card: dict, cards: list[dict]) -> str:
    """Recirculation the desk can do honestly: same-desk links that exist,
    the town bridge that serves the tagline, and the board's own order for
    prev/next — no fabricated "related" guesses."""
    esc = html.escape
    lis = []
    desk_count = 0
    sib_url = (card.get("headline") or {}).get("url")
    sib_ids = {c["id"] for c in (cards or [])
               if c.get("id") != card["id"] and sib_url
               and (c.get("headline") or {}).get("url") == sib_url}
    for c in (cards or []):
        if (c.get("id") != card["id"] and c.get("topic") == card.get("topic")
                and c["id"] not in sib_ids
                and not _same_story(card, c)):
            lis.append(f'<li style="padding:.15rem 0"><a href="/story/{c["id"]}">'
                       f'{esc(_finding(c))}</a></li>')
            desk_count += 1
            if desk_count == 3:
                break
    if not desk_count and card.get("topic"):
        lis.append(f'<li style="padding:.15rem 0"><a href="/topic/'
                   f'{esc(str(card["topic"]))}">{esc(_desk_label(card["topic"]))} '
                   'desk &rarr;</a></li>')
    town = _TOWN_METRIC.get(card.get("indicator"))
    if town:
        lis.append(f'<li style="padding:.15rem 0"><a href="/towns#m={town[0]}">'
                   f'Compare all 169 Connecticut towns by {town[1]} →</a></li>')
    else:
        lis.append('<li style="padding:.15rem 0"><a href="/towns">'
                   'See these measures for every Connecticut town →</a></li>')
    order = sorted((c for c in (cards or [])
                    if c.get("generated_at") and not _same_story(card, c)),
                   key=lambda c: c["generated_at"], reverse=True)
    ids = [c["id"] for c in order]
    pn = ""
    if card["id"] in ids:
        i = ids.index(card["id"])
        older = (f'<a href="/story/{ids[i + 1]}">Previous story →</a>'
                 if i + 1 < len(ids) else "")
        newer = (f'<a href="/story/{ids[i - 1]}">← Newer story</a>'
                 if i > 0 else "")
        pn = (f'<p class="meta" style="display:flex;justify-content:space-between;'
              f'gap:1rem;margin:.5rem 0 0">{newer}{older}</p>')
    return (f'<div class="card"><h2 class="label">Keep reading</h2>'
            f'<ul style="margin:.2rem 0 0;padding-left:1.1rem">{"".join(lis)}</ul>'
            f'{pn}</div>')


# --------------------------------------------------------- story context ---
# Phase 2 of the blog design: computed context, never generated filler. A
# "what changed" line is built only from two archived observations. "Why it
# matters" comes from an evergreen editorial file. "What to watch" appears
# only when the desk calendar actually carries a future event for the metric.
_CATALOG_CACHE: dict | None = None
_CONTEXT_CACHE: dict | None = None
_SEEDS_CACHE: list[dict] | None = None
_OBSERVATIONS_CACHE: dict | None = None

_TOWN_TABLE = {
    "mill_rates": ("rate", "Mill rate (mills per $1,000)", "rate"),
    "grand_list_growth": ("pct", "Net grand list growth (%)", "pct"),
    "equalized_grand_list": ("pct", "Equalized assessment growth (%)", "pct"),
    "housing_permits": ("value", "New housing units permitted", None),
    "home_sales_price": ("value", "Median single-family sale price", "usd"),
    "school_spending_per_pupil": ("value", "Education spending per pupil", "usd"),
    "tax_exempt_share": ("value", "Tax-exempt share of assessment", "pct1"),
    "municipal_debt_per_capita": ("value", "Bonded long-term debt per resident", "usd"),
}


def _catalog_index() -> dict:
    """Indicator metadata keyed by id, loaded once per render cycle."""
    global _CATALOG_CACHE
    if _CATALOG_CACHE is None:
        from . import questions
        try:
            catalog = questions.load_catalog()
        except (OSError, ValueError, yaml.YAMLError):
            catalog = {}
        _CATALOG_CACHE = {
            item["id"]: item
            for section in ("stackup", "local", "national")
            for item in catalog.get(section, [])
            if item.get("id")
        }
    return _CATALOG_CACHE


def _context_file() -> dict:
    """The editorial context file, loaded once per render cycle."""
    global _CONTEXT_CACHE
    if _CONTEXT_CACHE is None:
        path = config.ROOT / "catalog" / "context.yaml"
        try:
            data = yaml.safe_load(path.read_text())
        except (OSError, ValueError, yaml.YAMLError):
            data = {}
        _CONTEXT_CACHE = data or {}
    return _CONTEXT_CACHE


def _context_index() -> dict:
    """Evergreen editorial context, separate from the data catalog."""
    return _context_file().get("indicators", {}) or {}


def _desk_index() -> dict:
    """Evergreen desk explainers, keyed by topic id."""
    return _context_file().get("desks", {}) or {}


def _indicator_meta(card: dict) -> dict:
    return _catalog_index().get(str(card.get("indicator") or ""), {})


def _indicator_label(card: dict) -> str:
    meta = _indicator_meta(card)
    label = str(meta.get("title") or meta.get("chart_label") or "").strip()
    if not label:
        chart_title = (card.get("chart") or {}).get("title") or {}
        label = str(chart_title.get("text") if isinstance(chart_title, dict)
                    else chart_title or "").strip()
        label = re.sub(r"\s*\(top 10 towns\)\s*$", "", label, flags=re.I)
        label = re.sub(r",\s*(?:FY)?\d{4}\s*$", "", label)
    if not label:
        label = str(card.get("indicator") or "Indicator").replace("_", " ")
        label = label[:1].upper() + label[1:]
    return label


def _indicator_path(card: dict) -> str:
    return f"/indicator/{card.get('indicator') or 'unknown'}"


def _observation_key(value) -> int:
    """Comparable ordinal for every vintage label the cards carry: daily,
    monthly, annual, and the local fiscal year. Unknown labels stay at 0."""
    text = str(value or "").strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return int(dt.date.fromisoformat(text).strftime("%Y%m%d"))
        if re.fullmatch(r"\d{4}-\d{2}", text):
            return int(dt.date.fromisoformat(text + "-01").strftime("%Y%m%d"))
        if re.fullmatch(r"\d{4}", text):
            return int(text + "1231")
        fy = re.fullmatch(r"FY(\d{4})", text)
        if fy:
            return int(fy.group(1) + "0630")
    except ValueError:
        pass
    return 0


def _observation_records() -> dict:
    """Newest archived print per indicator per observation date. The raw
    archive is the audit trail; the rendered table never invents history."""
    global _OBSERVATIONS_CACHE
    if _OBSERVATIONS_CACHE is None:
        out: dict[str, dict[int, dict]] = {}
        for path in config.ARCHIVE_DIR.rglob("*.json"):
            try:
                rec = json.loads(path.read_text())
            except (json.JSONDecodeError, OSError):
                continue
            indicator = str(rec.get("indicator") or "")
            vals = rec.get("answer_values") or {}
            key = _observation_key(vals.get("date"))
            if not indicator or not key:
                continue
            slot = out.setdefault(indicator, {})
            prev = slot.get(key)
            if prev is None or str(rec.get("generated_at") or "") > \
                    str(prev.get("generated_at") or ""):
                slot[key] = rec
        _OBSERVATIONS_CACHE = out
    return _OBSERVATIONS_CACHE


def _prior_observation(card: dict) -> dict | None:
    """The newest archived observation strictly older than this card's data
    date. A newer archived print is not "prior" just because it has an older
    timestamp; only observation dates are compared."""
    vals = card.get("answer_values") or {}
    key = _observation_key(vals.get("date"))
    if not key or vals.get("value") is None:
        return None
    records = _observation_records().get(str(card.get("indicator") or ""), {})
    prior = [k for k in records if k < key]
    return records[max(prior)] if prior else None


def _num(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _value_text(meta: dict, value) -> str:
    from . import cards as _cards
    number = _num(value)
    if number is None:
        return _ESC(str(value))
    unit = str((meta or {}).get("unit") or "")
    try:
        if "precision" not in (meta or {}) and unit in ("index", "weeks"):
            base = f"{number:.1f}"
        else:
            base = _cards.display(meta or {}, number)
    except (KeyError, ValueError):
        base = f"{number:,.2f}".rstrip("0").rstrip(".")
    suffix = str((meta or {}).get("suffix") or "")
    if suffix:
        return base
    if unit == "%" or unit == "percent":
        return base + ("%" if not base.endswith("%") else "")
    if unit == "°F":
        return base + ("°F" if not base.endswith("°F") else "")
    if unit == "USD":
        return base if base.startswith("$") else "$" + base
    if unit == "index":
        return base
    if unit == "USD/kWh":
        return base + " per kWh"
    if unit:
        return base + " " + unit
    return base


def _delta_text(meta: dict, delta: float) -> str:
    unit = str((meta or {}).get("unit") or "")
    size = abs(delta)
    if unit in ("percent", "%"):
        return f"{size:.1f} points"
    if unit == "USD":
        return f"${size:,.0f}"
    if unit == "°F":
        return f"{size:.1f}°F"
    if unit == "weeks":
        return f"{size:.1f} weeks"
    if unit == "claims":
        return f"{size:,.0f} claims"
    if unit == "index":
        return f"{size:.1f} points on the index"
    if unit == "USD/kWh":
        return f"${size:.3f} per kWh"
    return f"{size:,.1f}"


def _what_changed_paragraph(card: dict) -> str:
    prior = _prior_observation(card)
    if not prior:
        return ""
    cur = card.get("answer_values") or {}
    pri = prior.get("answer_values") or {}
    current = _num(cur.get("value"))
    previous = _num(pri.get("value"))
    if current is None or previous is None:
        return ""
    meta = _indicator_meta(card)
    cur_date = _data_date(str(cur.get("date") or ""))
    pri_date = _data_date(str(pri.get("date") or ""))
    delta = current - previous
    cur_text = _value_text(meta, current)
    pri_text = _value_text(meta, previous)
    if abs(delta) < 1e-9:
        text = (f"The current print is {cur_text} ({_ESC(cur_date)}), "
                f"unchanged from {pri_text} ({_ESC(pri_date)}).")
    else:
        direction = "up" if delta > 0 else "down"
        text = (f"The current print is {cur_text} ({_ESC(cur_date)}), "
                f"{direction} {_delta_text(meta, delta)} from {pri_text} "
                f"({_ESC(pri_date)}).")
    if card.get("indicator") == "weather_anomaly":
        text += (" The anomaly is a trailing 30-day window, so this compares "
                 "consecutive daily vintages rather than two calendar months.")
    return f'<p>{text}</p>'


def _next_seed(card: dict) -> dict | None:
    """A future calendar hook for this indicator, if one exists. Past seeds
    are history and are not dressed up as a forecast."""
    global _SEEDS_CACHE
    if _SEEDS_CACHE is None:
        try:
            data = yaml.safe_load(config.SEEDS_PATH.read_text()) or {}
        except (OSError, ValueError, yaml.YAMLError):
            data = {}
        _SEEDS_CACHE = data.get("seeds", []) or []
    today = util.et(dt.datetime.now(dt.timezone.utc)).date()
    candidates = []
    for seed in _SEEDS_CACHE:
        if str(seed.get("indicator") or "") != str(card.get("indicator") or ""):
            continue
        try:
            when = dt.date.fromisoformat(str(seed.get("date") or ""))
        except ValueError:
            continue
        if today <= when <= today + dt.timedelta(days=90):
            candidates.append((when, seed))
    return min(candidates, key=lambda pair: pair[0])[1] if candidates else None


def _watch_paragraph(card: dict) -> str:
    seed = _next_seed(card)
    if not seed:
        return ""
    when = _data_date(str(seed["date"]))
    reason = str(seed.get("reason") or "").strip()
    if reason:
        return (f'<p>The next desk-calendar hook is {_ESC(reason)}, on '
                f'{_ESC(when)}. This page is rebuilt when the series prints '
                f'again.</p>')
    return (f'<p>The next desk-calendar hook is {_ESC(when)}. This page is '
            f'rebuilt when the series prints again.</p>')


def _context_html(card: dict) -> str:
    why = str((_context_index().get(str(card.get("indicator") or ""), {})
               or {}).get("why") or "").strip()
    changed = _what_changed_paragraph(card)
    if card.get("indicator") in ("unemployment", "ct_unemployment"):
        changed = ""
    if card.get("stream") == "stackup" and _prior_observation(card):
        changed = ""
    parts = []
    if changed:
        parts.append(f'<h2 class="label">How we got here</h2>{changed}')
    if why:
        parts.append(f'<h2 class="label">Why it matters</h2><p>{_ESC(why)}</p>')
    indicator = str(card.get("indicator") or "")
    if not indicator:
        return ""
    label = _ESC(_indicator_label(card))
    parts.append(
        f'<p class="meta"><a href="{_indicator_path(card)}">Read the '
        f'{label} indicator file →</a></p>')
    return f'<div class="card context">{"".join(parts)}</div>'


def _chart_values(card: dict) -> list[dict]:
    """Rows from the primary chart and the peer map's embedded rows, deduped.
    The map carries the full peer set even when the bar chart is trimmed to
    the top 10, so the receipt table and CSV keep every row."""
    rows = []

    def walk(obj):
        if isinstance(obj, dict):
            vals = obj.get("values")
            if isinstance(vals, list):
                rows.extend(r for r in vals if isinstance(r, dict))
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for value in obj:
                walk(value)

    walk(card.get("chart") or {})
    walk(card.get("chart2") or {})
    seen = set()
    out = []
    for row in rows:
        key = tuple(sorted((k, str(v)) for k, v in row.items() if k != "short"))
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def _chart_csv(card: dict) -> str:
    """The chart's own rows as CSV. Same data the reader sees, no new
    fetch and no invented columns. Town charts store the place in `state`;
    the export names that column `town` so it reads correctly."""
    rows = _chart_values(card)
    if not rows:
        return ""
    town_rows = bool(card.get("towns"))

    def name(key: str) -> str:
        return "town" if town_rows and key == "state" else key

    skip = {"highlight", "short"}
    keys = []
    for key in ("date", "series", "town", "rank", "value"):
        if any(name(k) == key for row in rows for k in row):
            keys.append(key)
    for row in rows:
        for key in row:
            mapped = name(key)
            if (mapped not in keys and mapped not in skip
                    and not isinstance(row[key], (dict, list))):
                keys.append(mapped)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(keys)
    for row in rows:
        writer.writerow([
            row.get("state", "") if town_rows and key == "town"
            else row.get(key, "") for key in keys])
    return buf.getvalue()


def _table_cell(value, meta: dict, kind: str | None = None) -> str:
    number = _num(value)
    if number is None:
        return _ESC(str(value))
    if kind == "rate":
        return f"{number:,.2f}"
    if kind == "pct":
        return f"{number:.2f}%"
    if kind == "pct1":
        return f"{number:.1f}%"
    if kind == "usd":
        return f"${number:,.0f}"
    unit = str((meta or {}).get("unit") or "")
    if unit == "USD":
        return f"${number:,.0f}"
    if unit == "USD/kWh":
        return f"${number:.3f}"
    if unit in ("percent", "%"):
        return f"{number:.1f}%"
    if unit == "°F":
        return f"{number:.1f}°F"
    if unit == "per 100k":
        return f"{number:,.2f}"
    if unit == "index":
        return f"{number:.1f}"
    if unit == "units":
        return f"{number:,.0f}"
    if unit in ("weeks", "claims"):
        return f"{number:,.1f}" if unit == "weeks" else f"{number:,.0f}"
    return f"{number:,.0f}" if abs(number) >= 100 else f"{number:.2f}"


def _table_shell(cols: list[tuple[str, str, bool]], rows: list[list[str]],
                 summary: str, note: str, caption: str) -> str:
    head = "".join(
        f'<th scope="col"{num_class}>{_ESC(label)}</th>'
        for label, _, numeric in cols
        for num_class in [' class="num"' if numeric else ""])
    body = "".join(
        '<tr>' + ''.join(
            f'<td{num_class}>{cell}</td>'
            for cell, (_, _, numeric) in zip(row, cols)
            for num_class in [' class="num"' if numeric else ""])
        + '</tr>'
        for row in rows)
    return (f'<details class="databox"><summary>{_ESC(summary)}</summary>'
            f'<div class="tablewrap"><table class="datatable">'
            f'<caption class="sr-only">{_ESC(caption)}</caption>'
            f'<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'
            f'<p class="meta">{_ESC(note)}</p></details>')


def _data_table_html(card: dict) -> str:
    """A collapsed receipt for every chart with more than 12 rows. Town
    cards use the full 169-row snapshot; chart cards keep the complete short
    series and trim long series to the latest observations."""
    towns = [row for row in (card.get("towns") or []) if _is_town(row)]
    meta = _indicator_meta(card)
    if len(towns) > 12:
        indicator = str(card.get("indicator") or "")
        key, heading, kind = _TOWN_TABLE.get(
            indicator,
            ("value", _indicator_label(card), None),
        )
        if key == "value":
            first = towns[0]
            key = ("rate" if "rate" in first else
                   "pct" if "pct" in first else "value")
        rows = []
        for i, row in enumerate(towns):
            rank = row.get("rank", i + 1)
            rows.append([_ESC(str(rank)), _ESC(str(row.get("town") or "")),
                         _table_cell(row.get(key), meta, kind)])
        summary = f"See all {len(towns)} town rows behind the chart"
        note = ("The chart shows the ranked top 10; this table keeps every "
                "town row in the snapshot.")
        cols = [("Rank", "", False), ("Town", "", False),
                (heading, "", True)]
        return _table_shell(cols, rows, summary, note,
                            f"Town rows behind the chart: {heading}")

    chart_rows = _chart_values(card)
    if len(chart_rows) <= 12:
        return ""
    has_series = any(row.get("series") for row in chart_rows)
    has_rank = any(row.get("rank") is not None for row in chart_rows)
    truncated = False
    if len(chart_rows) > 60:
        truncated = True
        if has_series:
            groups: dict[str, list[dict]] = {}
            for row in chart_rows:
                groups.setdefault(str(row.get("series") or ""), []).append(row)
            chart_rows = [row for group in groups.values()
                          for row in group[-12:]]
        else:
            chart_rows = chart_rows[-24:]
    if has_rank:
        chart_rows = sorted(chart_rows,
                            key=lambda row: int(row.get("rank") or 999))
    else:
        chart_rows = sorted(chart_rows,
                            key=lambda row: str(row.get("date") or ""))
    label = _indicator_label(card)
    unit = str(meta.get("unit") or "")
    if unit and unit not in label:
        label = f"{label} ({unit})"
    if has_series:
        cols = [("Date", "", False), ("Series", "", False),
                (label, "", True)]
        rows = [[_ESC(_data_date(str(row.get("date") or ""))),
                 _ESC(str(row.get("series") or "")),
                 _table_cell(row.get("value"), meta)] for row in chart_rows]
        count = len(rows)
        summary = (f"See all {count} observations behind the chart"
                   if not truncated
                   else f"See {count} recent observations behind the chart")
        note = ("Observations are listed by date; the chart holds the full "
                "series." if not truncated else
                "Latest 12 observations per series; the chart holds the full "
                "series.")
        answer_date = str((card.get("answer_values") or {}).get("date") or "")
        chart_date = max((str(row.get("date") or "") for row in chart_rows),
                         default="")
        if answer_date and chart_date and \
                _observation_key(answer_date) > _observation_key(chart_date):
            note += (f" Chart rows stop at {_ESC(_data_date(chart_date))}; "
                     f"the answer uses the {_ESC(_data_date(answer_date))} "
                     "vintage.")
    elif has_rank:
        townish = card.get("stream") == "local"
        cols = [("Rank", "", False),
                ("Town" if townish else "Peer", "", False),
                (label, "", True)]
        rows = [[_ESC(str(row.get("rank") or "")),
                 _ESC(str(row.get("state") or row.get("town") or "")),
                 _table_cell(row.get("value"), meta)] for row in chart_rows]
        count = len(rows)
        summary = f"See all {count} {'town' if townish else 'peer'} rows behind the chart"
        note = "Rank, peer, and value are carried straight from the chart data."
    else:
        cols = [("Date", "", False), (label, "", True)]
        rows = [[_ESC(_data_date(str(row.get("date") or ""))),
                 _table_cell(row.get("value"), meta)] for row in chart_rows]
        count = len(rows)
        summary = (f"See all {count} observations behind the chart"
                   if not truncated
                   else f"See the latest {count} observations behind the chart")
        note = ("The chart holds the complete series." if not truncated else
                "Latest 24 observations; the chart holds the complete series.")
    return _table_shell(cols, rows, summary, note,
                        f"Observations behind the chart: {label}")


def _lowest_mill_rates_html(card: dict) -> str:
    """Beside the 10-highest chart on the mill-rates story & indicator file,
    surface the 10 lowest-taxing municipalities so readers searching 'lowest
    property taxes in Connecticut' see both ends of the distribution."""
    if card.get("indicator") != "mill_rates":
        return ""
    towns = [r for r in (card.get("towns") or []) if _is_town(r)]
    if len(towns) < 20:
        return ""
    fy = _ESC(str((card.get("answer_values") or {}).get("date") or "FY2027"))
    lowest = list(reversed(towns[-10:]))
    rows = ""
    for r in lowest:
        s = _slug(r["town"])
        mv = f'{r["mv_rate"]:.2f}' if r.get("mv_rate") is not None else "—"
        rows += (
            f'<tr><td>{r.get("rank", "")}</td>'
            f'<td><a href="/town/{_ESC(s)}">{_ESC(r["town"])}</a></td>'
            f'<td class="num">{r["rate"]:.2f}</td>'
            f'<td class="num">{mv}</td></tr>'
        )
    return (
        f'<div class="card"><h2 class="label">Lowest mill rates in Connecticut ({fy})</h2>'
        '<p class="meta" style="margin:.15rem 0 .65rem">Low mill rates often pair '
        'with high home values — click any town to run its home &amp; car property '
        'tax calculator or see its 6-year mill rate history.</p>'
        '<div class="tablewrap"><table class="datatable">'
        '<thead><tr><th scope="col">Rank</th><th scope="col">Town</th>'
        '<th scope="col" class="num">Real property</th>'
        '<th scope="col" class="num">Car (MV)</th></tr></thead>'
        f'<tbody>{rows}</tbody></table></div></div>'
    )


def _rank_overlap_note(card: dict) -> str:
    """Name nearby states whose margins overlap Connecticut's, so a close
    rank is not presented as a firm position."""
    ind = str(card.get("indicator") or "")
    av = card.get("answer_values") or {}
    if not ind or av.get("moe") is None or av.get("rank") is None:
        return ""
    path = config.ROOT / "indicator" / ind / "observations.csv"
    if not path.exists():
        return ""
    try:
        rows = list(csv.DictReader(path.open()))
    except OSError:
        return ""
    if not rows or "moe" not in rows[0]:
        return ""
    try:
        ct_rank = int(av.get("rank"))
        ct_val = float(av.get("value"))
        ct_moe = float(av.get("moe"))
    except (TypeError, ValueError):
        return ""
    near = []
    for r in rows:
        if r.get("state") == "Connecticut":
            continue
        try:
            rank = int(r["rank"])
            val = float(r["value"])
            moe = float(r["moe"])
        except (TypeError, ValueError):
            continue
        if abs(rank - ct_rank) <= 3 and abs(val - ct_val) <= ct_moe + moe:
            near.append((abs(rank - ct_rank), rank, str(r["state"])))
    if not near:
        return ""
    near.sort()
    names = ", ".join(name for _, _, name in near[:3])
    if len(near) >= 2:
        return (" Connecticut's margin of error overlaps several states, "
                f"including {names}, so its rank is not firm.")
    return (f" Connecticut's margin of error overlaps {names}, so its rank "
            "is not firm.")


def _caveat_html(card: dict) -> str:
    """One honest limit, in plain language. The Upshot habit: say what the
    number does not establish before the reader has to guess."""
    stream = str(card.get("stream") or "")
    indicator = str(card.get("indicator") or "")
    specific = {
        "unemployment": ("This counts people who looked for work, not jobs. "
                         "It doesn't say why Connecticut's rate rose while "
                         "the nation's fell, and it doesn't break out race, "
                         "gender, or age. The FRED series has no October 2025 "
                         "observation; the chart connects September to "
                         "November."),
        "mill_rates": ("This is an estimate on one house value. It excludes "
                       "exemptions, special districts, and phase-ins, and it "
                       "does not tell you what either town provides for the "
                       "money."),
        "housing_permits": ("A permit is not a finished home. It can be "
                            "delayed, changed, or never built. The count is "
                            "units, not buildings. The state planning office "
                            "counts units produced separately, so its "
                            "production figure can differ from the permit "
                            "count."),
        "median_rent": ("Median rent is a survey estimate, not a lease. It "
                        "mixes new and old leases; it is gross rent, so it "
                        "includes utilities when the tenant pays them, and it "
                        "is not what a vacant apartment costs today. ACS "
                        "estimates carry margins of error; a one-year change "
                        "can be within them."),
        "median_home_value": ("Median home value is an estimate, not a sale "
                              "price. It includes homes that have not sold "
                              "recently. ACS estimates carry margins of error; "
                              "a one-year change can be within them."),
        "poverty": ("The poverty line is national and varies by family size; "
                    "it does not adjust for Connecticut's cost of living, so "
                    "it undercounts people who are struggling here. ACS "
                    "estimates carry margins of error; a one-year change can "
                    "be within them."),
        "household_income": ("Median income is a survey estimate; it does not "
                             "tell you about the top or bottom of the "
                             "distribution. ACS estimates carry margins of "
                             "error; a one-year change can be within them."),
        "northeast_electricity": ("The Northeast urban average is a regional "
                                  "price, not a Connecticut bill. Your rate "
                                  "depends on your utility and usage."),
        "school_spending_per_pupil": ("Per-pupil spending is a budget figure, "
                                      "not a measure of outcomes."),
        "equalized_grand_list": ("Equalized assessed value is a tax base, not "
                                 "market value. A revaluation can move it "
                                 "without new construction."),
        "home_sales_price": ("Recorded sales are closed transactions; they "
                             "do not include every home or every buyer."),
    }
    if indicator in specific:
        text = specific[indicator]
        moe = (card.get("answer_values") or {}).get("moe")
        if indicator in ("median_rent", "median_home_value", "poverty",
                         "household_income"):
            text = text.replace(
                "ACS estimates carry margins of error; a one-year change "
                "can be within them.", "").strip()
            if moe is not None:
                if indicator == "poverty":
                    text += (f" The Census margin of error for Connecticut is "
                             f"±{float(moe):.1f} points.")
                else:
                    text += (f" The Census margin of error for Connecticut is "
                             f"±${float(moe):,.0f}.")
            else:
                text += (" ACS estimates carry margins of error; a one-year "
                         "change can be within them.")
    elif indicator in ("ct_unemployment", "weather_anomaly"):
        text = ("This is a Connecticut series, not a national one. It is "
                "here for the state picture; the national number is context.")
    elif stream == "national":
        text = ("This is a national or regional series, not a Connecticut "
                "measurement. It is here for context; the state number is "
                "the one to use for Connecticut.")
    elif stream == "stackup":
        text = ("A peer rank compares states on one measure. It does not "
                "explain why the gap exists, and a one-place move can be "
                "within the source's margin of error.")
    elif indicator == "mill_rates":
        text = ("Mill rates are levied on assessed value, not market value. "
                "The estimate here uses each town's residential assessment "
                "ratio and excludes exemptions, special districts, and "
                "phase-ins.")
    elif stream == "local":
        text = ("Town tables are annual snapshots. A single project, "
                "revaluation, or small-number estimate can move one year; "
                "the rank is not a forecast.")
    else:
        text = ("This is one measure from one dataset. It does not establish "
                "cause, and small differences can fall within the source's "
                "margin of error.")
    if stream == "stackup":
        text += _rank_overlap_note(card)
    link = ""
    if indicator == "mill_rates":
        link = (' <a href="https://www.hartfordct.gov/Government/Departments/'
                'Tax" rel="noopener">Hartford publishes its residential '
                'ratio for the current tax year here.</a>')
    elif indicator == "housing_permits":
        link = (' <a href="https://ctmirror.org/2026/12/07/'
                'ct-housing-report-hb-8002/" rel="noopener">CT Mirror reports '
                'the state planning office counted 7,273 units produced in '
                '2025.</a>')
    return (f'<div class="card caveat"><h2 class="label">What this doesn’t '
            f'tell you</h2><p>{_ESC(text)}{link}</p></div>')


def _opening_parts(card: dict, siblings: list[dict] | None = None) -> list[str]:
    """Plain-text opening paragraphs built from the card's own rows."""
    indicator = str(card.get("indicator") or "")
    parts: list[str] = []
    if indicator == "unemployment":
        f = angles.unemployment(card, siblings)
        if f and f["all_neighbors_lower"]:
            first = (
                f"Connecticut's unemployment rate was {f['value']:.1f}% in "
                f"{_data_date(f['date'])}, higher than every state that "
                f"borders it. Massachusetts and New York were at "
                f"{f['neighbors']['Massachusetts']:.1f}%; Rhode Island was at "
                f"{f['neighbors']['Rhode Island']:.1f}%.")
            if f["only_dc_higher"] and f.get("dc_value") is not None:
                first += f" Only D.C., at {f['dc_value']:.1f}%, was higher."
            parts.append(first)
            second = []
            if (f.get("us_value") is not None
                    and f.get("us_year_ago") is not None
                    and f.get("year_ago") is not None
                    and f["year_ago"] < f["us_year_ago"]
                    and f["value"] > f["us_value"]):
                crossed = f.get("crossed_above")
                crossed_txt = (f" in {_data_date(crossed)}"
                               if crossed else "")
                second.append(
                    f"A year ago, Connecticut's rate was lower than the "
                    f"nation's. It crossed above{crossed_txt} and is now "
                    f"{f['value']:.1f}%, against {f['us_value']:.1f}% "
                    f"nationally.")
            elif f["year_ago"] is not None:
                delta = f["value"] - f["year_ago"]
                direction = "higher" if delta > 0 else "lower"
                second.append(
                    f"The rate is {abs(delta):.1f} points {direction} than in "
                    f"{_data_date(f['year_ago_key'])}, when it was "
                    f"{f['year_ago']:.1f}%.")
            if f["flat_since"] and f["flat_months"] >= 2:
                second.append(
                    f"It has been {f['value']:.1f}% every month since "
                    f"{_data_date(f['flat_since'])}.")
            if f.get("median") is not None:
                second.append(f"The median state was {f['median']:.1f}%.")
            if second:
                parts.append(" ".join(second))
    elif indicator == "mill_rates":
        m = angles.mill_rates(card)
        if m and m["top_bill_town"] != m["top_town"]:
            rank = m.get("top_bill_rank")
            rank_txt = f" ranks {rank}th of 169 towns" if rank else ""
            parts.append(
                f"{m['top_town']} has Connecticut's highest property-tax "
                f"rate: {m['top_rate']:.2f} mills in fiscal 2027. But on a "
                f"${m['example']:,} house, {m['top_town']}'s bill{rank_txt}; "
                f"{m['top_bill_town']}'s is highest.")
            parts.append(
                f"{m['top_bill_town']}'s {m['top_bill_rate']:.2f} mills "
                f"produce an estimated ${m['top_bill']:,.0f} a year. "
                f"{m['top_town']}'s {m['top_rate']:.2f} mills produce about "
                f"${m['top_town_bill']:,.0f}, because {m['top_town']} "
                f"assesses residential property at "
                f"{m['top_ratio'] * 100:.2f}% of market value, not 70%.")
    elif indicator == "housing_permits":
        h = angles.housing_permits(card)
        if h:
            change = h.get("change")
            change_pct = h.get("change_pct")
            if change is not None and change_pct is not None and h.get("prior"):
                verb = "up from" if change > 0 else "down from"
                parts.append(
                    f"Connecticut permitted {h['total']:,} new housing units "
                    f"in 2025, {verb} {h['prior']:,} in 2024, a "
                    f"{abs(change_pct):.0f}% {'increase' if change > 0 else 'decrease'}. "
                    f"{h['top_town']} alone permitted {h['top_units']:,}, "
                    f"about {h['top_share']:.0f}% of the state total.")
            else:
                parts.append(
                    f"{h['top_town']} permitted {h['top_units']:,} new housing "
                    f"units in 2025, about {h['top_share']:.0f}% of the "
                    f"{h['total']:,} permitted statewide.")
            parts.append(
                f"The top 10 towns permitted {h['top10_units']:,}, or "
                f"{h['top10_share']:.0f}% of the total. The median town "
                f"permitted {h['middle_units']:.0f}.")
            if h["below10"]:
                parts.append(
                    f"{h['below10']} towns permitted fewer than 10 units; "
                    f"{len(h['zeros'])} were listed at zero.")
            declines = h.get("top_declines") or []
            if len(declines) == 2:
                a, b = declines
                parts.append(
                    f"The biggest year-over-year declines were in "
                    f"{a['town']} ({a['prior']} to {a['value']}) and "
                    f"{b['town']} ({b['prior']} to {b['value']}).")
    if not parts and card.get("stream") == "stackup":
        meta = _indicator_meta(card)
        pm = angles.peer_median(card)
        if pm:
            med_val = (pm.get("median_states")
                       if pm.get("median_states") is not None
                       else pm["median"])
            gap = pm["value"] - med_val
            med_txt = _value_text(meta, med_val)
            gap_txt = _delta_text(meta, gap)
            side = "above" if gap > 0 else "below"
            title = str((card.get("chart") or {}).get("title") or "").lower()
            cadence = " a month" if "rent" in title else ""
            parts.append(
                f"The median state was {med_txt}{cadence}; Connecticut was "
                f"{gap_txt} {side} the middle.")
        prior = _prior_observation(card)
        if prior:
            prev = _num((prior.get("answer_values") or {}).get("value"))
            cur = _num((card.get("answer_values") or {}).get("value"))
            if prev is not None and cur is not None and abs(cur - prev) > 1e-9:
                label = {
                    "median_rent": "median rent",
                    "median_home_value": "median home value",
                    "household_income": "median household income",
                    "poverty": "poverty rate",
                    "violent_crime": "reported violent crime rate",
                }.get(indicator, _indicator_label(card).lower())
                verb = "rose" if cur > prev else "fell"
                parts.insert(
                    0,
                    f"Connecticut's {label} {verb} "
                    f"{_delta_text(meta, abs(cur - prev))} in a year, to "
                    f"{_value_text(meta, cur)}.")
    if parts:
        return parts
    lede = _story_lede(card)
    if lede:
        return [lede]
    hh = angles.household(card, siblings)
    if hh:
        return [hh["text"]]
    return []


def _opening_html(card: dict, siblings: list[dict] | None = None) -> str:
    parts = _opening_parts(card, siblings)
    out = []
    for i, text in enumerate(parts):
        cls = ' class="storylede"' if i == 0 else ""
        out.append(f"<p{cls}>{_ESC(text)}</p>")
    return "".join(out)


def opening_text(card: dict, siblings: list[dict] | None = None) -> str:
    parts = _opening_parts(card, siblings)
    return parts[0] if parts else ""


def _household_html(card: dict, siblings: list[dict] | None = None) -> str:
    h = angles.household(card, siblings)
    if not h:
        return ""
    link = ""
    if h.get("link"):
        link = (f' <a href="{_ESC(h["link"])}" rel="noopener">'
                f'{_ESC(h.get("link_text") or "Read the report")}</a>')
    return (f'<div class="card household"><h2 class="label">What this means '
            f'at home</h2><p>{_ESC(h["text"])}{link}</p></div>')


def _watch_html(card: dict) -> str:
    text = angles.watch(card)
    if not text:
        seed = _next_seed(card)
        if seed:
            when = _data_date(str(seed["date"]))
            text = (f"The next desk-calendar hook is {when}. This page is "
                    f"rebuilt when the series prints again.")
    if not text:
        return ""
    src = releases.source(card)
    link = (f' <a href="{_ESC(src)}" rel="noopener">Release schedule</a>'
            if src else "")
    return (f'<div class="card watch"><h2 class="label">What we’re watching '
            f'next</h2><p>{_ESC(text)}{link}</p></div>')


def _source_name(card: dict) -> str:
    cites = " ".join(str(c) for c in card.get("citations") or [])
    if "fred" in cites:
        return "the Federal Reserve's FRED series"
    if "census" in cites:
        return "the Census Bureau's ACS tables"
    if "data.ct.gov" in cites or "socrata" in cites:
        return "the Connecticut Open Data Portal"
    if "datacommons" in cites:
        return "Data Commons"
    return "the cited public dataset"


def _method_html(card: dict) -> str:
    label = _indicator_label(card)
    source = _source_name(card)
    vals = card.get("answer_values") or {}
    when = _data_date(vals.get("date"))
    date_bit = f" The latest data is {when}." if when else ""
    ratio_note = ""
    if card.get("stream") == "stackup" and int(vals.get("n") or 0) == 52:
        ratio_note = ('<p class="meta">Peer ranks cover 50 states, D.C., and '
                      'Puerto Rico; “median state” uses the 50 states.</p>')
    if card.get("indicator") == "mill_rates":
        ratio_note = ('<p class="meta">The 36.75% Hartford residential ratio '
                      'comes from the <a href="https://www.hartfordct.gov/'
                      'Government/Departments/Tax" rel="noopener">City of '
                      'Hartford tax office</a>, not the state data portal.</p>')
    return (
        '<div class="card method"><h2 class="label">How we reported this</h2>'
        f'<p>We fetched the numbers from {_ESC(source)} and compared the '
        f'rows ourselves.{_ESC(date_bit)} This is a data story: we did '
        f'not interview anyone, and no language model wrote or rounded the '
        f'number.</p>'
        f'{ratio_note}'
        '<p class="meta">A program fetched these numbers and placed them in '
        'sentences written in advance. If something looks wrong, '
        '<a href="/corrections">tell us</a>.</p></div>'
    )


def _why_we_asked_html(card: dict) -> str:
    prefix, title = theme.trigger_parts(card)
    if not (card.get("headline") or {}).get("title"):
        return (
            '<div class="card why"><h2 class="label">Why we asked this</h2>'
            '<p>No headline started this one. The desk asked it because the '
            'data showed something worth explaining.</p></div>'
        )
    if str(prefix).strip().lower().startswith("ct signal"):
        note = "This one started with our own data, not a news peg."
    elif card.get("indicator") in ("unemployment", "ct_unemployment"):
        note = ("The data doesn't break out race or gender; it compares "
                "Connecticut with the 50 states and D.C.")
    else:
        note = {
            "median_rent": ("The data can compare Connecticut's rent with "
                            "other states, not explain what is pushing it up."),
            "housing_permits": ("The data can show where permits went, not "
                                "why a town approved or delayed them."),
            "poverty": ("The data can compare poverty rates, not explain "
                        "what is driving the change."),
            "median_home_value": ("The data can compare home values, not "
                                  "explain what is driving them."),
            "household_income": ("The data can compare incomes, not explain "
                                 "what is driving them."),
            "violent_crime": ("The data can compare reported crime, not "
                              "explain what is behind it."),
        }.get(card.get("indicator"),
              "The data can answer the comparison, not the cause.")
    return (
        '<div class="card why"><h2 class="label">Why we asked this</h2>'
        f'<p>{prefix}{title}</p>'
        f'<p class="meta">{_ESC(note)}</p></div>'
    )


def story_html(card: dict, siblings: list[dict] | None = None) -> str:
    q = _ESC(card["question"])
    a = _ESC(_story_lede(card))
    url = permalink(card)
    desc, label = chart_intro(card)
    desc, label = _display_prose(desc), _display_prose(label)
    chart = theme.viz(_spec_json(card["chart"]), "chart", label=label,
                      caption=desc, preview_src=_chart_svg_src(card))
    chart2 = ""
    if card.get("chart2"):
        chart2 = theme.viz(_spec_json(card["chart2"]), "chart2",
                           label=f'United States map, same data: '
                                 f'{_display_prose(card["answer_text"])}',
                           caption="Peer map; Connecticut outlined. "
                                   "AlbersUSA omits DC and Puerto Rico.")
    cache_badge = ' <span class="badge">cache</span>' if card.get("cache") else ""
    finding = _finding(card)
    vals = card.get("answer_values") or {}
    data_date = _data_date(vals.get("date"))
    actions: list[str] = []
    png = config.ROOT / "assets" / f"share-{card['id']}.png"
    if png.exists():
        stamp = png.with_name(png.name + ".ver")
        try:
            ver = f"?v={stamp.read_text().strip()[:12]}"
        except OSError:
            ver = ""
        actions.append(
            f'<a href="/assets/share-{card["id"]}.png{ver}">'
            'Download this chart (PNG, 2×)</a>')
    if _chart_csv(card):
        actions.append(
            f'<a href="{_indicator_path(card)}/observations.csv">'
            'Download the chart data (CSV)</a>')
    cite_text = (f'{finding}. CT Signal'
                 + (f' (data as of {data_date})' if data_date else '')
                 + f', {url}')
    actions.append(
        f'<button type="button" id="cite-btn" '
        f'data-cite="{_ESC(cite_text)}">Copy citation</button>')
    action_bar = (
        '<div class="chart-actions">' + "".join(actions) + '</div>'
        '<script>(function(){var b=document.getElementById("cite-btn");'
        'if(!b)return;function ok(){b.textContent="Citation copied";'
        'b.classList.add("cite-ok");setTimeout(function(){'
        'b.textContent="Copy citation";b.classList.remove("cite-ok");},2200);}'
        'function fb(t){var a=document.createElement("textarea");a.value=t;'
        'a.style.position="fixed";a.style.opacity="0";document.body.appendChild(a);'
        'a.select();try{document.execCommand("copy");ok();}catch(e){}a.remove();}'
        'b.onclick=function(){var t=b.dataset.cite||"";'
        'if(navigator.clipboard&&navigator.clipboard.writeText){'
        'navigator.clipboard.writeText(t).then(ok,function(){fb(t);});'
        '}else{fb(t);}};})();</script>'
    )
    kicker = (f'<a class="klink" href="/topic/{_ESC(card["topic"])}">'
              f'{_ESC(topic_label(card["topic"]))}</a>{cache_badge}')
    og = _story_og(card)
    # The finding owns the H1; the standing question becomes the deck. The
    # 1200×630 social cover is kept out of the reading column so the page
    # opens with type, not a picture of type. It remains the OG artifact.
    meta = [f'Published {_pretty_time(card["generated_at"])}']
    rev = card.get("revalidated_at")
    if rev and str(rev) != str(card["generated_at"]):
        label = ("Margin added" if card.get("revision_kind") == "margin"
                 else "Updated")
        meta.append(f'{label} <time datetime="{rev}">{_ESC(_short_date(rev))}</time>')
    if data_date:
        meta.append(f'<b>Data as of {_ESC(_headline_date(str(vals.get("date"))))}</b>')
    story_meta = '<span class="sep">·</span>'.join(
        f'<span>{m}</span>' for m in meta)
    body = f"""<article class="wrap col story">
<div class="breadcrumb"><a href="/archive">← All stories</a></div>
<header class="storyhead">
<div class="kicker">{kicker}</div>
<h1 class="storyh1">{_ESC(finding)}</h1>
<p class="storyq">{q}</p>
<p class="byline">By the CT Signal desk, which is automated. <a href="/about">How this works.</a></p>
<p class="storymeta">{story_meta}</p>
</header>
{_opening_html(card, siblings)}
{_why_we_asked_html(card)}
<div class="card"><h2 class="label">The evidence</h2>{chart}{chart2}</div>
{_lowest_mill_rates_html(card)}
{_household_html(card, siblings)}
{_context_html(card)}
{_watch_html(card)}
{_caveat_html(card)}
{_method_html(card)}
{_vote_widget(card)}
{_siblings_html(card, siblings)}
{_related_html(card, siblings)}
<details class="sources"><summary>Sources, data and downloads</summary>
{_provenance_html(card)}
{_freshness_html(card)}
{_data_table_html(card)}
{action_bar}
<details class="embed"><summary>Embed this story</summary>
<p class="meta">Free to embed with attribution — the embed stays updated as
the underlying data refreshes.</p>
<textarea id="embed-snippet" name="embed-snippet" aria-label="Embed code for this story" readonly rows="2" onclick="this.select()">&lt;iframe src="{_ESC(config.SITE_URL)}/story/{card["id"]}/embed" width="100%" height="540" style="border:0;border-radius:10px" loading="lazy" title="{_ESC(card["question"])}"&gt;&lt;/iframe&gt;</textarea>
</details>
</details>
<p class="meta">Found an error? Corrections are public, annotated, and diffable —
see <a href="/corrections">the corrections policy</a>.</p>
</article>"""
    story_desc = (finding if card.get("indicator") == "mill_rates"
                  else card["answer_text"][:200])
    return theme.page(
        title=f"{finding} · CT Signal",
        desc=story_desc,
        path=f"/story/{card['id']}",
        body=body, compact=False, og_type="article", og_title=finding,
        og_desc=story_desc, published=card["generated_at"],
        image=og,
        json_ld=theme.graph_json_ld(
            theme.article_json_ld(
                card_id=card["id"], headline=finding,
                description=story_desc,
                published=card["generated_at"], section=card["topic"],
                image=og,
                modified=card.get("revalidated_at")),
            theme.breadcrumb_json_ld([
                ("CT Signal", f"{config.SITE_URL}/"),
                ("Stories", f"{config.SITE_URL}/archive"),
                (finding, f"{config.SITE_URL}/story/{card['id']}"),
            ])))



def embed_html(card: dict) -> str:
    """Chromeless story card for iframes. Canonical points at the story so
    embeds consolidate link equity instead of duplicating it."""
    label = f'{card["question"]}. {card["answer_text"]}'
    chart = theme.viz(_spec_json(card["chart"]), "chart", label=label,
                      caption=None)
    body = f"""<div style="background:var(--bg);color:var(--ink);
font:16px/1.6 var(--sans);padding:1rem 1.2rem;min-height:100vh;box-sizing:border-box">
<div class="kicker"><a class="klink" href="/story/{card["id"]}" target="_blank"
rel="noopener">{_ESC(card["topic"])}</a> · CT Signal</div>
<h1 style="font:700 1.25rem/1.3 var(--serif);margin:.4rem 0">{_ESC(card["question"])}</h1>
<div class="answerbox" style="font-size:.95rem">{_ESC(_display_prose(card["answer_text"]))}</div>
{chart}
<p class="meta" style="margin:.8rem 0 0">Data refreshes automatically ·
<a href="/story/{card["id"]}" target="_blank" rel="noopener">full story with
provenance →</a></p>
</div>"""
    head = theme.head(title=f'{card["question"]} · embedded on CT Signal',
                      desc=card["answer_text"][:200],
                      path=f'/story/{card["id"]}', og_type="article")
    return f'<!doctype html><html lang="en">{head}<body>{body}' \
           f'{theme.VEGA_LOAD}</body></html>\n'


def _observation_value(vals: dict) -> tuple[float, str] | None:
    """Comparable value for the vintage table: the card's direct value, or
    a local card's top-town growth when the card has no single statewide
    number."""
    if vals.get("value") is not None:
        number = _num(vals.get("value"))
        if number is not None:
            return number, "value"
    top = vals.get("top") or {}
    if top.get("pct") is not None:
        number = _num(top.get("pct"))
        if number is not None:
            return number, "top-growth"
    return None


def _indicator_vintages(card: dict) -> list[dict]:
    """Current and prior observation dates for one indicator. Only the
    newest archived print per observation date survives, because within a
    day repeated builds are deploy noise, not new data."""
    vals = card.get("answer_values") or {}
    key = _observation_key(vals.get("date"))
    current = _observation_value(vals)
    rows = []
    if key and current is not None:
        rows.append({"key": key, "date": vals.get("date"),
                     "value": current[0], "kind": current[1],
                     "published": card.get("generated_at")})
        records = _observation_records().get(str(card.get("indicator") or ""), {})
        for old_key in sorted((k for k in records if k < key), reverse=True)[:7]:
            old = records[old_key]
            value = _observation_value(old.get("answer_values") or {})
            if value is None:
                continue
            rows.append({"key": old_key,
                         "date": (old.get("answer_values") or {}).get("date"),
                         "value": value[0], "kind": value[1],
                         "published": old.get("generated_at")})
    return rows


def _indicator_vintages_html(card: dict) -> str:
    rows = _indicator_vintages(card)
    if len(rows) < 2:
        return ""
    meta = _indicator_meta(card)
    cells = []
    for row in rows:
        if row["kind"] == "top-growth":
            value = f"{row['value']:.1f}%"
        else:
            value = _value_text(meta, row["value"])
        published = (f'<time datetime="{_ESC(str(row["published"]))}">'
                     f'{_ESC(_short_date(str(row["published"])))}</time>'
                     if row.get("published") else "unknown")
        cells.append(
            f'<tr><td>{_ESC(_data_date(str(row["date"])))}</td>'
            f'<td class="num">{value}</td><td>{published}</td></tr>')
    return (f'<h2 class="label">Vintages on record</h2>'
            f'<div class="tablewrap"><table class="datatable vintages">'
            f'<thead><tr><th scope="col">Data as of</th>'
            f'<th scope="col" class="num">Value</th>'
            f'<th scope="col">Published</th></tr></thead><tbody>'
            + "".join(cells) + '</tbody></table></div>'
            f'<p class="meta">Each row is a different observation date. '
            f'Repeated builds of one vintage are not listed. The '
            f'<a href="/archive">public archive</a> keeps the raw JSON.</p>')


def _related_measures_html(card: dict) -> str:
    """Contextual next steps from an indicator file. Readers who arrive on a
    measure via search often stop after one page; links to measures that
    answer the adjacent question and to the town comparison tool give them
    somewhere to go without inventing a story that is not there."""
    current = str(card.get("indicator") or "")
    ctx = (_context_index().get(current) or {}).get("related") or []
    cat = _catalog_index()
    links = []
    for other in ctx:
        if other == current or other not in cat:
            continue
        label = _indicator_label({"indicator": other})
        links.append(f'<a href="/indicator/{_ESC(other)}">{_ESC(label)}</a>')
    if not links:
        return ""
    return (
        '<div class="card"><h2 class="label">Related measures</h2>'
        '<p>' + ' &middot; '.join(links) + '</p>'
        '<p class="meta">Put two towns side by side on '
        '<a href="/compare">Compare towns</a>, or see '
        '<a href="/indicators">all indicator files</a>.</p></div>')


def indicator_html(card: dict) -> str:
    """A stable, evergreen URL for one measure: the current story, the
    computed change, why the measure matters, and every observation date on
    record. The page lives across cards and data refreshes."""
    label = _indicator_label(card)
    question = _ESC(card["question"])
    answer = _ESC(_display_prose(card["answer_text"]))
    finding = _ESC(_finding(card))
    vals = card.get("answer_values") or {}
    data_date = _data_date(str(vals.get("date") or ""))
    trail = []
    if data_date:
        trail.append(f'<b>Data as of {_ESC(data_date)}</b>')
    trail.append(f'Published {_ESC(_short_date(card["generated_at"]))}')
    meta = [f'Current story: <a href="/story/{card["id"]}">{finding}</a>',
            '<span class="sep">·</span> ' + ' &middot; '.join(trail)]
    desc, chart_label = chart_intro(card)
    chart = theme.viz(_spec_json(card["chart"]), "chart",
                      label=_display_prose(chart_label),
                      caption=_display_prose(desc),
                      preview_src=_chart_svg_src(card))
    why = str((_context_index().get(str(card.get("indicator") or ""), {})
               or {}).get("why") or "").strip()
    changed = _what_changed_paragraph(card)
    watch = _watch_paragraph(card)
    context = []
    if changed:
        context.append(f'<h2 class="label">What changed</h2>{changed}')
    if why:
        context.append(f'<h2 class="label">Why it matters</h2><p>{_ESC(why)}</p>')
    if watch:
        context.append(f'<h2 class="label">What to watch</h2>{watch}')
    context_html = ('<div class="card context">' + ''.join(context) +
                    '</div>') if context else ""
    related_html = _related_measures_html(card)
    vintages = _indicator_vintages_html(card)
    vintages_html = f'<div class="card">{vintages}</div>' if vintages else ""
    csv_link = (f'<p class="meta"><a href="{_indicator_path(card)}/observations.csv">'
                'Download the chart data (CSV)</a> · every row behind the chart.</p>'
                if _chart_csv(card) else "")
    body = f"""<article class="wrap col">
<div class="breadcrumb"><a href="/indicators">← All indicator files</a></div>
<header class="bloghead">
<div class="label">Indicator file</div>
<h1>{_ESC(label)}</h1>
<p class="blogdek">{question}</p>
<p class="storymeta">{''.join(f'<span class="long">{m}</span>' for m in meta)}</p>
</header>
<div class="card"><h2 class="label">Latest finding</h2>
<p class="indicator-finding">{answer}</p>
{chart}
{_data_table_html(card)}
{csv_link}
</div>
{related_html}
{_lowest_mill_rates_html(card)}
{context_html}
{vintages_html}
{_provenance_html(card)}
<p class="meta">Read <a href="/story/{card["id"]}">the full story</a> for the
news trigger and correction path. Every card on this site is reproducible
from its committed JSON.</p>
</article>"""
    url = f"{config.SITE_URL}{_indicator_path(card)}"
    ld = theme.graph_json_ld(
        {"@type": "WebPage",
         "@id": f"{url}#webpage",
         "url": url,
         "name": label,
         "description": (f"{card.get('question', '')} Latest finding: "
                         f"{_finding(card)}")[:300],
         "isPartOf": {"@type": "WebSite", "@id": f"{config.SITE_URL}/#website"},
         "about": {"@type": "Thing", "name": label},
         "inLanguage": "en-US"},
        theme.breadcrumb_json_ld([
            ("CT Signal", f"{config.SITE_URL}/"),
            ("Indicator files", f"{config.SITE_URL}/indicators"),
            (label, url),
        ]))
    return theme.page(
        title=f"{label} · indicator file · CT Signal",
        desc=(f"{card.get('question', '')} Latest finding: "
              f"{_finding(card)}")[:200],
        path=_indicator_path(card), body=body, compact=True,
        og_title=f"{label} — CT Signal", image=_story_og(card),
        json_ld=ld)


def indicators_html(cards: list[dict]) -> str:
    """Index of stable indicator pages, grouped by desk. This is a reading
    path into the measures themselves, not another feed."""
    current: dict[str, dict] = {}
    for card in sorted(cards, key=lambda c: c.get("generated_at", ""),
                       reverse=True):
        current.setdefault(str(card.get("indicator") or ""), card)
    groups: dict[str, list[dict]] = {}
    for card in current.values():
        groups.setdefault(str(card.get("topic") or ""), []).append(card)
    blocks = []
    for topic in sorted(groups):
        rows = sorted(groups[topic], key=lambda c: _indicator_label(c).lower())
        items = []
        for card in rows:
            vals = card.get("answer_values") or {}
            when = _data_date(str(vals.get("date") or ""))
            items.append(
                f'<li class="archive-item"><div class="archive-row">'
                f'<h3><a href="{_indicator_path(card)}">'
                f'{_ESC(_indicator_label(card))}</a></h3>'
                f'<span class="archive-meta">{_ESC(_desk_label(topic))} desk'
                + (f' · data as of {_ESC(when)}' if when else "") +
                f'</span></div>'
                f'<p class="archive-q">{_ESC(card["question"])}</p>'
                f'<p class="archive-q">Latest: '
                f'<a href="/story/{card["id"]}">{_ESC(_finding(card))}</a></p>'
                f'</li>')
        desk = _desk_index().get(topic) or {}
        blurb = str(desk.get("blurb") or "").strip()
        blocks.append(
            f'<h2 class="archive-month"><a href="/topic/{_ESC(topic)}">'
            f'{_ESC(_desk_label(topic))}</a></h2>'
            + (f'<p class="deskblurb">{_ESC(blurb)}</p>' if blurb else "")
            + f'<ul class="archive-list">{"".join(items)}</ul>')
    body = f"""<article class="wrap col">
<div class="breadcrumb"><a href="/">← The board</a></div>
<header class="bloghead">
<div class="label">Reference</div>
<h1>Indicator files</h1>
<p class="blogdek">{len(current)} stable pages, one for every measure the
desk currently answers. Each keeps the latest finding, the change from its
prior vintage, why the number matters, and the observation dates on record.</p>
</header>
{"".join(blocks)}
</article>"""
    ld = theme.graph_json_ld(
        {"@type": "CollectionPage",
         "@id": f"{config.SITE_URL}/indicators#webpage",
         "url": f"{config.SITE_URL}/indicators",
         "name": "CT Signal indicator files",
         "description": "Stable reference pages for every measure CT Signal "
                        "currently tracks.",
         "isPartOf": {"@type": "WebSite", "@id": f"{config.SITE_URL}/#website"},
         "inLanguage": "en-US"},
        theme.breadcrumb_json_ld([
            ("CT Signal", f"{config.SITE_URL}/"),
            ("Indicator files", f"{config.SITE_URL}/indicators"),
        ]))
    return theme.page(
        title="Indicator files · CT Signal",
        desc="Stable reference pages for every measure CT Signal tracks, "
             "with the current finding, prior vintage, and why it matters.",
        path="/indicators", body=body, compact=True,
        og_title="Indicator files — CT Signal", json_ld=ld)


def _topics(cards: list[dict]) -> dict:
    out: dict = {}
    for c in sorted(cards, key=lambda c: c["generated_at"], reverse=True):
        out.setdefault(c["topic"], []).append(c)
    return out


def _desk_label(topic: str) -> str:
    return topic.replace("-", " ").title()


def _desk_intro_html(topic: str) -> str:
    """Evergreen explainer for a desk, from catalog/context.yaml."""
    desk = _desk_index().get(topic) or {}
    blurb = str(desk.get("blurb") or "").strip()
    question = str(desk.get("question") or "").strip()
    if not blurb:
        return ""
    q = (f'<p class="meta">Standing question: {_ESC(question)}</p>'
         if question else "")
    return (f'<div class="card deskintro">'
            f'<h2 class="label">About this desk</h2>'
            f'<p>{_ESC(blurb)}</p>{q}</div>')


def _topic_chips(topics: list[str], active: str | None = None) -> str:
    links = ['<a href="/archive"%s>All</a>' % (
        ' aria-current="page"' if active is None else "")]
    for topic in topics:
        mark = ' aria-current="page"' if topic == active else ""
        links.append(f'<a href="/topic/{_ESC(topic)}"{mark}>'
                     f'{_ESC(_desk_label(topic))}</a>')
    return ('<nav class="topicchips" aria-label="Browse stories by desk">'
            + "".join(links) + "</nav>")


def _archive_item(card: dict) -> str:
    when = card.get("generated_at", "")
    date = _ESC(_short_date(when)) if when else "date unknown"
    topic = card.get("topic", "")
    return (
        f'<li class="archive-item">'
        f'<div class="archive-row">'
        f'<h3><a href="/story/{card["id"]}">{_ESC(_finding(card))}</a></h3>'
        f'<span class="archive-meta">'
        f'<a href="/topic/{_ESC(topic)}">{_ESC(_desk_label(topic))} desk</a> '
        f'&middot; {date}</span></div>'
        f'<p class="archive-q">{_ESC(card.get("question", ""))}</p></li>')


def _topic_files_html(topic: str, current: dict[str, dict] | None) -> str:
    """The stable reference files for one desk. These pages survive cards;
    the story list above them does not replace them."""
    entries = []
    for indicator, card in (current or {}).items():
        if indicator and str(card.get("topic") or "") == topic:
            entries.append((_indicator_label(card), indicator, card))
    if not entries:
        return ""
    entries.sort(key=lambda item: item[0].lower())
    rows = []
    for label, indicator, card in entries:
        when = str((card.get("answer_values") or {}).get("date") or "")
        date = _data_date(when) if when else ""
        rows.append(
            f'<li><a href="/indicator/{_ESC(indicator)}">{_ESC(label)}</a>'
            f'<span>{_ESC(date)}</span></li>' if date else
            f'<li><a href="/indicator/{_ESC(indicator)}">{_ESC(label)}</a>'
            f'<span>current</span></li>')
    return (f'<div class="card topicfiles"><h2 class="label">Indicator files'
            f'</h2><p class="meta">Stable reference pages for this desk: one '
            f'measure, its latest finding, and every vintage on record.</p>'
            f'<ul class="filelist">' + "".join(rows) + '</ul></div>')


def _archive_blocks(cards: list[dict]) -> str:
    months: dict[str, list[dict]] = {}
    for card in cards:
        months.setdefault(card.get("generated_at", "?")[:7], []).append(card)
    blocks = []
    for month in sorted(months, reverse=True):
        rows = sorted(months[month], key=lambda c: c.get("generated_at", ""),
                      reverse=True)
        try:
            label = f"{dt.date.fromisoformat(month + '-01'):%B %Y}"
        except ValueError:
            label = month
        blocks.append(
            f'<h2 class="archive-month">{_ESC(label)}</h2>'
            f'<ul class="archive-list">'
            + "".join(_archive_item(c) for c in rows) + "</ul>")
    return "".join(blocks)


def _item_list_json_ld(cards: list[dict]) -> dict:
    """The visible list, typed: search engines get the same order the page
    shows, with each finding as its own ListItem."""
    return {"@type": "ItemList",
            "itemListElement": [
                {"@type": "ListItem", "position": i,
                 "url": f"{config.SITE_URL}/story/{c['id']}",
                 "name": _finding(c)}
                for i, c in enumerate(cards, start=1)]}


def topic_html(topic: str, cards: list[dict],
               topics: list[str] | None = None,
               current: dict[str, dict] | None = None) -> str:
    label = _ESC(_desk_label(topic))
    topics = topics or sorted({c.get("topic", "") for c in cards
                               if c.get("topic")})
    body = f"""<article class="wrap col">
<div class="breadcrumb"><a href="/archive">← All stories</a></div>
<header class="bloghead">
<div class="label">Topic desk</div>
<h1>{label}</h1>
<p class="blogdek">{len(cards)} finding{'s' if len(cards) != 1 else ''} from
this desk, newest first — each with its data vintage and the question behind
it.</p>
{_topic_chips(topics, topic)}
</header>
{_desk_intro_html(topic)}
{_archive_blocks(cards)}
{_topic_files_html(topic, current)}
</article>"""
    url = f"{config.SITE_URL}/topic/{topic}"
    ld = theme.graph_json_ld(
        {"@type": "CollectionPage",
         "@id": f"{url}#webpage", "url": url,
         "name": f"{_desk_label(topic)} stories — CT Signal",
         "description": f"All CT Signal findings on {_desk_label(topic)}: "
                        "charts, rankings, and the query behind every number.",
         "mainEntity": _item_list_json_ld(cards),
         "isPartOf": {"@type": "WebSite", "@id": f"{config.SITE_URL}/#website"},
         "inLanguage": "en-US"},
        theme.breadcrumb_json_ld([
            ("CT Signal", f"{config.SITE_URL}/"),
            ("Stories", f"{config.SITE_URL}/archive"),
            (_desk_label(topic), url),
        ]))
    return theme.page(
        title=f"{_desk_label(topic)} stories · CT Signal",
        desc=f"All CT Signal findings on {_desk_label(topic)}: charts, "
             "rankings, and the query behind every number.",
        path=f"/topic/{topic}", body=body, compact=True,
        og_title=f"{_desk_label(topic)} — CT Signal", json_ld=ld)



def rss_xml(cards: list[dict]) -> str:
    cards = sorted(cards, key=_sort_time, reverse=True)
    items = []
    for c in cards:
        src_prefix, trig = theme.trigger_parts(c)
        story = permalink(c)
        art = ""
        png = _cover_path(c)
        if png:
            art = (f'<enclosure url="{config.SITE_URL}/assets/story-{c["id"]}.png"'
                   f' length="{png.stat().st_size}" type="image/png"/>')
        rev_note = (" Census margin of error added; the estimate did not "
                    "change." if c.get("revision_kind") == "margin" else "")
        desc = (f'{_ESC(c["answer_text"])}{_ESC(rev_note)}<br/><br/>'
                f'<a href="{story}">Read the full story with the chart and '
                f'the query</a><br/><br/>Source: {src_prefix}{trig}')
        items.append(
            f'<item><title>{_ESC(c["question"])}</title>{art}'
            f'<link>{story}</link><guid isPermaLink="true">{story}</guid>'
            f'<pubDate>{_rfc822(_sort_time(c))}</pubDate>'
            f'<category>{_ESC(c["topic"])}</category>'
            f'<description>{desc}</description></item>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
        f'<title>CT Signal</title><link>{config.SITE_URL}/</link>'
        f'<atom:link href="{config.SITE_URL}/feed.xml" rel="self" type="application/rss+xml"/>'
        '<description>Connecticut data answers to the questions its news cycle is '
        'already asking. Automated data desk — know where you live.'
        '</description><language>en-us</language>'
        '<docs>https://www.rssboard.org/rss-specification</docs>'
        '<generator>CT Signal pipeline</generator>'
        '<ttl>15</ttl>'
        f'<managingEditor>{config.CONTACT_EMAIL} (CT Signal)</managingEditor>'
        f'<webMaster>{config.CONTACT_EMAIL} (CT Signal)</webMaster>'
        f'<lastBuildDate>{_rfc822(max((_sort_time(c) for c in cards), default=""))}</lastBuildDate>'
        + "".join(items) + '</channel></rss>\n'
    )


def json_feed(cards: list[dict]) -> str:
    cards = sorted(cards, key=_sort_time, reverse=True)
    items = []
    for c in cards:
        h = c.get("headline") or {}
        src = f'{h["source"]} — ' if h.get("source") else ""
        trig = f' Source: {src}{h["title"]}' if h.get("title") else ""
        it = {
            "id": permalink(c),
            "url": permalink(c),
            "title": c["question"],
            "content_text": (c["answer_text"]
                             + (" Census margin of error added; the estimate "
                                "did not change." if c.get("revision_kind") == "margin" else "")
                             + trig),
            "date_published": _sort_time(c),
            "_tags": [c["topic"]],
        }
        png = _cover_path(c)
        if png:
            it["image"] = f"{config.SITE_URL}/assets/story-{c['id']}.png"
            it["attachments"] = [{
                "url": f"{config.SITE_URL}/assets/story-{c['id']}.png",
                "mime_type": "image/png",
                "size_in_bytes": png.stat().st_size,
            }]
        items.append(it)
    feed = {
        "version": "https://jsonfeed.org/version/1.1",
        "title": "CT Signal",
        "home_page_url": config.SITE_URL + "/",
        "feed_url": config.SITE_URL + "/feed.json",
        "description": "Connecticut data answers to the questions its news "
                       "cycle is already asking. Every number fetched, never "
                       "written.",
        "favicon": f"{config.SITE_URL}/assets/favicon.svg",
        "items": items,
    }
    return json.dumps(feed, indent=2, ensure_ascii=False) + "\n"


def sitemap_xml(cards: list[dict]) -> str:
    from . import pages
    now = _day(dt.datetime.now(dt.timezone.utc).isoformat())
    parts = [f'<url><loc>{config.SITE_URL}/</loc><lastmod>{now}</lastmod></url>']
    for c in cards:
        parts.append(f'<url><loc>{permalink(c)}</loc>'
                     f'<lastmod>{_day(c["generated_at"])}</lastmod></url>')
    archive = []
    story_dir = config.ROOT / "story"
    live_ids = {c["id"] for c in cards}
    redirect_sources: set[str] = set()
    try:
        vcfg = json.loads((config.ROOT / "vercel.json").read_text())
        for r in vcfg.get("redirects", []):
            src = str(r.get("source") or "")
            if src.startswith("/story/"):
                redirect_sources.add(src.split("/")[-1])
    except (OSError, ValueError):
        pass
    if story_dir.exists():
        for d in story_dir.iterdir():
            if (d.is_dir() and (d / "index.html").exists()
                    and d.name not in live_ids
                    and d.name not in redirect_sources):
                archive.append(f'<url><loc>{config.SITE_URL}/story/{d.name}'
                               f'</loc><lastmod>{now}</lastmod></url>')
    parts.extend(archive)
    for topic, tcards in _topics(cards).items():
        newest = max(_day(c["generated_at"]) for c in tcards)
        parts.append(f'<url><loc>{config.SITE_URL}/topic/{topic}</loc>'
                     f'<lastmod>{newest}</lastmod></url>')
    for p in sorted(pages._PAGES):
        parts.append(f'<url><loc>{config.SITE_URL}/{p}</loc>'
                     f'<lastmod>{now}</lastmod></url>')
    parts.append(f'<url><loc>{config.SITE_URL}/towns</loc>'
                 f'<lastmod>{now}</lastmod></url>')
    parts.append(f'<url><loc>{config.SITE_URL}/compare</loc>'
                 f'<lastmod>{now}</lastmod></url>')
    parts.append(f'<url><loc>{config.SITE_URL}/archive</loc>'
                 f'<lastmod>{now}</lastmod></url>')
    parts.append(f'<url><loc>{config.SITE_URL}/week</loc>'
                 f'<lastmod>{now}</lastmod></url>')
    wdir = config.ROOT / "week"
    if wdir.exists():
        for d in sorted(wdir.iterdir(), reverse=True):
            if d.is_dir() and (d / "index.html").exists():
                parts.append(f'<url><loc>{config.SITE_URL}/week/{d.name}</loc>'
                             f'<lastmod>{now}</lastmod></url>')
    parts.append(f'<url><loc>{config.SITE_URL}/indicators</loc>'
                 f'<lastmod>{now}</lastmod></url>')
    seen = set()
    for c in sorted(cards, key=lambda card: card.get("generated_at", ""),
                    reverse=True):
        indicator = str(c.get("indicator") or "")
        if not indicator or indicator in seen:
            continue
        seen.add(indicator)
        parts.append(f'<url><loc>{config.SITE_URL}{_indicator_path(c)}</loc>'
                     f'<lastmod>{_day(c["generated_at"])}</lastmod></url>')
    # Town pages come from the desk's own snapshot, not from which cards
    # happen to name towns today: every built town page is a real page, and
    # the desk is the site's largest section. Cards may cite towns too —
    # those lastmods follow the card that cited them.
    built_towns = {d.name for d in (config.ROOT / "town").iterdir()
                   if d.is_dir() and (d / "index.html").exists()} \
        if (config.ROOT / "town").exists() else set()
    cited, card_day = set(), {}
    for c in cards:
        for row in (c.get("towns") or [])[:200]:
            if not _is_town(row):
                continue
            slug = _slug(row["town"])
            cited.add(slug)
            card_day[slug] = max(card_day.get(slug, ""),
                                 _day(c["generated_at"]))
    for slug in sorted(built_towns):
        when = card_day.get(slug, now)
        parts.append(f'<url><loc>{config.SITE_URL}/town/{slug}</loc>'
                     f'<lastmod>{when}</lastmod></url>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(parts) + '</urlset>\n')


def write_all(cards: list[dict]) -> None:
    """Idempotent: rebuilds every story page, archive copy, feeds, sitemap."""
    global _OBSERVATIONS_CACHE
    from . import pages, share

    # Archive observations are written below. Start from disk, then refresh
    # after the loop so indicator pages see today's vintages too.
    _OBSERVATIONS_CACHE = None
    pages.write_pages()
    assets = config.ROOT / "assets"
    assets.mkdir(exist_ok=True)
    util.atomic_write_text(assets / "site.css", theme.CSS)
    for card in cards:
        share.export(card, assets)       # dark 2x PNG for social/download
        share.export_svg(card, assets)   # paper SVG for instant SSR paint
        arch = config.ARCHIVE_DIR / card["generated_at"][:7]
        arch.mkdir(parents=True, exist_ok=True)
        # The archive page promises superseded vintages are "kept
        # forever" — an id-only filename silently overwrote the prior
        # version within the same month. Data date makes every print
        # of every card a durable, diffable artifact.
        stamp = str(card.get("answer_values", {}).get("date")
                    or card["generated_at"][:10]).replace(":", "-")
        arch_path = arch / f"{card['id']}-{stamp}.json"
        # The archive is the audit trail: the first print of a vintage stays.
        # A presentation-only rebuild must not overwrite the original JSON.
        if not arch_path.exists():
            arch_path.write_text(
                json.dumps(card, indent=2, sort_keys=True, default=str))
        story = config.STORY_DIR / card["id"]
        story.mkdir(parents=True, exist_ok=True)
        util.atomic_write_text(story / "index.html", story_html(card, cards))
        emb = story / "embed"
        emb.mkdir(exist_ok=True)
        util.atomic_write_text(emb / "index.html", embed_html(card))
    history = _archive_index()
    _OBSERVATIONS_CACHE = None
    current_by_indicator: dict[str, dict] = {}
    for card in sorted(cards, key=lambda item: item.get("generated_at", ""),
                       reverse=True):
        current_by_indicator.setdefault(str(card.get("indicator") or ""),
                                        card)
    idir = config.ROOT / "indicator"
    idir.mkdir(parents=True, exist_ok=True)
    for indicator, card in sorted(current_by_indicator.items()):
        if not indicator:
            continue
        folder = idir / indicator
        folder.mkdir(parents=True, exist_ok=True)
        util.atomic_write_text(folder / "index.html", indicator_html(card))
        csv_text = _chart_csv(card)
        if csv_text:
            util.atomic_write_text(folder / "observations.csv", csv_text)
        else:
            stale_csv = folder / "observations.csv"
            if stale_csv.exists():
                stale_csv.unlink()
    live_indicators = set(current_by_indicator)
    for stale in idir.iterdir():
        if stale.is_dir() and stale.name not in live_indicators:
            shutil.rmtree(stale)
    root_ind = config.ROOT / "indicators"
    root_ind.mkdir(parents=True, exist_ok=True)
    util.atomic_write_text(root_ind / "index.html", indicators_html(cards))
    topics = sorted({c.get("topic", "") for c in history if c.get("topic")})
    tdir = config.ROOT / "topic"
    tdir.mkdir(exist_ok=True)
    for topic, tcards in _topics(history).items():
        hd = tdir / topic
        hd.mkdir(exist_ok=True)
        util.atomic_write_text(hd / "index.html",
                               topic_html(topic, tcards, topics,
                                          current_by_indicator))
    troot = config.ROOT / "town"
    # One page per town, every local fact that town has: two cards may
    # measure the same place (grand-list growth and the current tax rate),
    # and last-writer-wins would silently drop one of them.
    by_town: dict[str, dict[str, tuple[dict, dict]]] = {}
    for c in cards:
        for row in (c.get("towns") or []):
            if not _is_town(row):
                continue
            by_town.setdefault(row["town"], {})[c["indicator"]] = (row, c)
    for town, pieces in by_town.items():
        hd = troot / _slug(town)
        hd.mkdir(parents=True, exist_ok=True)
        util.atomic_write_text(hd / "index.html", town_html(town, pieces))
        util.atomic_write_text(hd / "feed.xml",
                               town_feed(town, _slug(town), cards))
    if troot.exists():
        live = {_slug(r["town"]) for c in cards
                for r in (c.get("towns") or []) if _is_town(r)}
        for stale in troot.iterdir():
            if stale.is_dir() and stale.name not in live:
                shutil.rmtree(stale)
    util.atomic_write_text(config.ARCHIVE_DIR / "index.html",
                           archive_html(cards, history))
    from . import towns as _towns
    _towns.write_compare(cards)
    write_week_pages(cards)
    if cards:
        util.atomic_write_text(config.ROOT / "feed.xml", rss_xml(cards))
        util.write_json(config.ROOT / "feed.json", json.loads(json_feed(cards)))
        util.atomic_write_text(config.ROOT / "sitemap.xml", sitemap_xml(cards))


def _slug(name: str) -> str:
    import re as _re
    return _re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# A deck card can carry a statewide total alongside its 169 real town rows.
# That aggregate is a spreadsheet convenience, not a place page: rendering it
# produced a fake /town/total page (and sitemap entry) with no town identity.
_TOWN_AGGREGATES = {"total", "connecticut", "statewide"}


def _is_town(row: dict) -> bool:
    name = str(row.get("town") or "").strip().lower()
    return bool(name) and name not in _TOWN_AGGREGATES


def _freshness_html(card: dict) -> str:
    """Honesty strip: how many archived vintages exist for this card."""
    vers = sorted(set(config.ARCHIVE_DIR.glob(f"*/{card['id']}-*.json"))
                | set(config.ARCHIVE_DIR.glob(f"*/{card['id']}.json")))
    if len(vers) < 2:
        return ""
    return (f'<p class="meta">This story refreshes automatically with its '
            f'dataset &mdash; {len(vers)} archived snapshots on record in '
            f'<a href="/archive">the public archive</a>.</p>')


_MY_TOWN_BTN = r"""
<span id="mt-wrap"></span>
<script>(function(){var s="%s",w=document.getElementById("mt-wrap"),cur=null;
try{cur=localStorage.getItem("ct-town");}catch(e){}
if(cur===s){w.innerHTML=' <button id="mt-b" class="ytbtn">\u2713 your town</button>'
 +' \u00b7 <a href="/towns">change</a>';
 w.querySelector("#mt-b").onclick=function(){try{localStorage.removeItem("ct-town");}catch(e){}
  w.innerHTML=' <a href="/towns">not that? pick on the towns page</a>';};}
else{w.innerHTML=' <button id="mt-b" class="ytbtn">Make this my town</button>';
 w.querySelector("#mt-b").onclick=function(){try{localStorage.setItem("ct-town",s);}catch(e){}
  w.innerHTML=' \u2713 saved \u00b7 <a href="/towns">view your numbers</a>';};}})();</script>"""


def town_feed(town: str, slug: str, cards: list[dict]) -> str:
    """A per-town Atom feed: the return channel a remembered town still
    lacks. Static, honest entries only — the stories that measure this town
    and the vintage of its data file. No database, no new service."""
    from . import towns as _tw
    snap = _tw.snapshot()
    fetched = (snap or {}).get("fetched_at", "")
    esc = html.escape
    base = f"{config.SITE_URL}/town/{slug}"
    bridge = set(_tw.STORY_FOR.values())          # stories every town file leans on
    entries, stamps = [], []
    def _rfc3339(iso: str) -> str:
        try:
            return util.parse_ts(iso).isoformat()
        except Exception:
            return ""
    for c in (cards or []):
        local = any((r.get("town") or "").lower() == town.lower()
                    for r in (c.get("towns") or []))
        if local or c["id"] in bridge:
            stamp = _rfc3339(c["generated_at"])
            stamps.append(stamp)
            href = f"{config.SITE_URL}/story/{c['id']}"
            entries.append(
                f"<entry><title>{esc(c['question'])}</title>"
                f'<link href="{href}"/><id>{href}</id>'
                f"<updated>{stamp}</updated>"
                f"<summary>{esc(c['answer_text'][:160])}</summary></entry>")
    if fetched:
        stamps.append(_rfc3339(fetched))
        entries.append(
            f"<entry><title>{esc(town)} data file current through "
            f"{esc((snap or {}).get('vintage', ''))}</title>"
            f'<link href="{base}"/>'
            f"<id>{base}?v={esc(fetched[:10])}</id>"
            f"<updated>{_rfc3339(fetched)}</updated>"
            "<summary>Every number on the town file, with its source "
            "and vintage.</summary></entry>")
    # <updated> must reflect the newest entry, not the snapshot date.
    updated = max((t for t in stamps if t), default=_rfc3339(
        dt.datetime.now(dt.timezone.utc).isoformat()))
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<feed xmlns="http://www.w3.org/2005/Atom">'
            f'<title>CT Signal \u2014 {esc(town)}</title>'
            f'<link href="{base}"/><link rel="self" '
            f'href="{base}/feed.xml"/>'
            f'<updated>{updated}</updated>'
            f'<id>{base}/feed.xml</id>{"".join(entries)}</feed>')


def _town_lede(town: str, pieces: dict, rec: dict | None,
               snap: dict | None) -> str:
    """A short narrative top block built only from numbers on the page.

    Each sentence names its own dataset and vintage, so the lede never
    implies that a grand-list year, a mill-rate year and a Census five-year
    estimate came from one file. The mill rate opens the paragraph because
    "<town> CT mill rate" is the question readers and search engines ask.
    """
    from . import towns as _tw
    parts = []
    mr = pieces.get("mill_rates")
    if mr:
        row, card = mr
        av = card.get("answer_values", {})
        fy = str(av.get("date", "")).replace("FY", "")
        rate = row.get("rate")
        vs = row.get("vs_state")
        n = av.get("n") or len(card.get("towns") or [])
        if rate is not None:
            s = (f"{_ESC(town)}, CT's FY{fy} mill rate is {rate:.2f} mills "
                 "per $1,000 of taxable value")
            if row.get("rank") and n:
                s += f", {_tw._ord(row['rank'])}-highest of {n} Connecticut towns"
            elif vs is not None:
                s += f", {vs:.2f}× the statewide average"
            parts.append(s + ".")
    gl = pieces.get("grand_list_growth") or pieces.get("equalized_grand_list")
    if gl:
        row, card = gl
        n = card.get("answer_values", {}).get("n") or len(card.get("towns") or [])
        pct = row.get("pct")
        rank = row.get("rank")
        if pct is not None:
            verb = "grew" if pct >= 0 else "fell"
            s = (f"Its net grand list {verb} {abs(pct):.1f}% "
                 "between the latest two assessment rolls")
            if rank and n:
                s += f", {_tw._ord(rank)}-highest of {n} Connecticut places"
            parts.append(s + ".")
    hs = pieces.get("home_sales_price")
    if hs:
        row, card = hs
        yr = str((card.get("answer_values") or {}).get("date") or "")
        if row.get("value") is not None:
            s = (f"Single-family homes sold for a median of "
                 f"${row['value']:,.0f} in {yr}")
            if row.get("sales"):
                s += f" ({row['sales']:,} recorded sales)"
            parts.append(s + ".")
    if rec:
        bits = []
        if rec.get("income") is not None:
            bits.append(f"median household income at ${rec['income']:,.0f}")
        if rec.get("poverty") is not None:
            bits.append(f"{rec['poverty']:.1f}% of residents below poverty")
        if bits:
            vintage = (snap or {}).get("vintage", "")
            parts.append(f"The Census Bureau's {vintage} estimate puts "
                         + " and ".join(bits) + ".")
    if not parts:
        return ""
    return f'<p class="townlede">{" ".join(parts)}</p>'


def _town_nearby_html(town: str, pieces: dict) -> str:
    """Six towns with the closest mill rates. Gives each of the 169 town
    files a useful route to its peers instead of dead-ending at /towns."""
    from . import towns as _tw
    mr = pieces.get("mill_rates")
    if not mr:
        return ""
    row, card = mr
    av = card.get("answer_values") or {}
    fy = str(av.get("date") or "FY2027")
    rate = row.get("rate")
    if rate is None:
        return ""
    peers = []
    for r in card.get("towns") or []:
        name = str(r.get("town") or "")
        val = r.get("rate")
        if not name or name == town or val is None:
            continue
        peers.append((abs(float(val) - float(rate)), r))
    peers.sort(key=lambda pair: (pair[0], str(pair[1]["town"])))
    rows = []
    for _, peer in peers[:6]:
        name = str(peer["town"])
        rk = (f"{_tw._ord(peer['rank'])}-highest"
              if isinstance(peer.get("rank"), int) else "\u2014")
        rows.append(
            f'<tr><td><a href="/town/{_ESC(_slug(name))}">{_ESC(name)}</a></td>'
            f'<td>{float(peer["rate"]):.2f} mills</td>'
            f'<td>{rk}</td></tr>')
    return (
        f'<div class="card"><h2 class="label">Towns with similar {fy} mill rates</h2>'
        '<div class="tablewrap"><table class="datatable"><thead><tr>'
        '<th scope="col">Town</th><th scope="col" class="num">Real property</th>'
        '<th scope="col" class="num">Statewide rank</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
        '<p class="meta">Closest real-property mill rates to '
        f'{_ESC(town)} ({rate:.2f} mills). '
        f'<a href="/indicator/mill_rates">Full {fy} mill-rate ranking</a> '
        '· <a href="/towns">all 169 towns</a>.</p></div>')


def _town_related_html(pieces: dict) -> str:
    """Cross-links from a town file to its indicator files and desks."""
    rows = []
    for indicator, (row, card) in sorted(pieces.items()):
        label = _indicator_label(card)
        date = str((card.get("answer_values") or {}).get("date") or "")
        if not date:
            date = _short_date(card.get("generated_at", ""))
        rows.append(
            f'<li><a href="/indicator/{_ESC(indicator)}">{_ESC(label)}</a>'
            f'<span>{_ESC(date)}</span></li>')
    topics = sorted({card.get("topic") for _, card in pieces.values()
                     if card.get("topic")})
    for topic in topics:
        rows.append(
            f'<li><a href="/topic/{_ESC(topic)}">{_ESC(_desk_label(topic))} '
            f'desk</a><span>desk</span></li>')
    rows.append('<li><a href="/towns">All 169 town files</a>'
                '<span>index</span></li>')
    return ('<div class="card related"><h2 class="label">Keep reading</h2>'
            '<ul class="filelist">' + "".join(rows) + '</ul></div>')


def _town_kpis_html(town: str, pieces: dict, rec: dict | None,
                    snap: dict | None) -> str:
    """Scannable 4-up summary strip at the top of every town page."""
    from . import towns as _tw
    cards: list[tuple[str, str, str]] = []
    mr = pieces.get("mill_rates")
    if mr:
        row, card = mr
        av = card.get("answer_values") or {}
        n = av.get("n") or len(card.get("towns") or [])
        fy = str(av.get("date", "")).replace("FY", "")
        cards.append((
            f"FY{fy} mill rate" if fy else "Mill rate",
            f'{row["rate"]:.2f}',
            f'{_tw._ord(row["rank"])}-highest of {n}',
        ))
        if av.get("state") and rec and rec.get("value"):
            ratio = _tw.assess_ratio_for(town)
            est = rec["value"] * ratio * row["rate"] / 1000
            cards.append((
                "Est. median home tax",
                f"${est:,.0f}/yr",
                f'{ratio * 100:.2f}% of ${rec["value"]:,.0f}',
            ))
    if rec:
        n_acs = (snap or {}).get("n") or 169
        if rec.get("income") is not None:
            rk = rec.get("income_rank")
            cards.append((
                "Median income",
                f'${rec["income"]:,.0f}',
                f'{_tw._ord(rk)}-highest of {n_acs}' if rk else "ACS 5-yr",
            ))
        if rec.get("poverty") is not None:
            rk = rec.get("poverty_rank")
            cards.append((
                "Below poverty",
                f'{rec["poverty"]:.1f}%',
                f'{_tw._ord(rk)}-highest of {n_acs}' if rk else "ACS 5-yr",
            ))
    if len(cards) < 4:
        gl = pieces.get("grand_list_growth") or pieces.get("equalized_grand_list")
        if gl:
            row, card = gl
            n = card.get("answer_values", {}).get("n") or len(card.get("towns") or [])
            cards.append((
                "Grand list change",
                f'{row["pct"]:+.1f}%',
                f'{_tw._ord(row["rank"])}-highest of {n}',
            ))
    if not cards:
        return ""
    items = "".join(
        f'<div class="town-kpi"><div class="town-kpi-k">{_ESC(k)}</div>'
        f'<div class="town-kpi-v">{_ESC(v)}</div>'
        f'<div class="town-kpi-s">{_ESC(s)}</div></div>'
        for k, v, s in cards[:4]
    )
    return f'<div class="town-kpis" aria-label="{_ESC(town)} key figures">{items}</div>'


def _town_share_bar_html(town: str, slug: str, pieces: dict,
                         rec: dict | None, snap: dict | None) -> str:
    """Action bar on every town page: jump straight into a side-by-side
    comparison or copy a clean plain-text receipt summary for local town
    groups, Nextdoor, or neighborhood emails."""
    lines = [f"{town}, CT — official public data snapshot (CT Signal):"]
    mr = pieces.get("mill_rates")
    if mr:
        row, card = mr
        av = card.get("answer_values") or {}
        fy = str(av.get("date", "")).replace("FY", "")
        n = av.get("n") or len(card.get("towns") or [])
        from . import towns as _tw
        tax_bit = ""
        if rec and rec.get("value"):
            ratio = _tw.assess_ratio_for(town)
            est = rec["value"] * ratio * row["rate"] / 1000
            tax_bit = f" (est. ${est:,.0f}/yr on a ${rec['value']:,.0f} home)"
        lines.append(
            f"- FY{fy} mill rate: {row['rate']:.2f} mills "
            f"({_tw._ord(row['rank'])}-highest of {n}){tax_bit}")
    hs = pieces.get("home_sales_price")
    if hs:
        row, card = hs
        yr = str((card.get("answer_values") or {}).get("date") or "")
        lines.append(
            f"- {yr} median single-family home sale: ${row['value']:,.0f} "
            f"({row.get('sales', 0):,} sales)")
    sc = pieces.get("school_spending_per_pupil")
    if sc:
        row, card = sc
        yr = str((card.get("answer_values") or {}).get("date") or "")
        lines.append(f"- {yr} public school spending: ${row['value']:,.0f}/pupil")
    te = pieces.get("tax_exempt_share")
    if te:
        row, card = te
        yr = str((card.get("answer_values") or {}).get("date") or "")
        lines.append(f"- {yr} tax-exempt share of property assessment: {row['value']:.1f}%")
    debt = pieces.get("municipal_debt_per_capita")
    if debt:
        row, card = debt
        yr = str((card.get("answer_values") or {}).get("date") or "")
        lines.append(f"- FY{yr} bonded long-term debt per resident: ${row['value']:,.0f}")
    if rec and rec.get("income") is not None:
        lines.append(
            f"- Median household income: ${rec['income']:,.0f} "
            f"({(snap or {}).get('vintage', 'ACS 5-yr')})")
    lines.append(f"Full sources & tax estimator: {config.SITE_URL}/town/{slug}")
    summary = "\n".join(lines)
    js_sum = json.dumps(summary)
    return f"""<div class="town-actions">
 <a class="town-act-pri" href="/compare?a={_ESC(slug)}">Compare {_ESC(town)} with another town &rarr;</a>
 <button type="button" id="copy-town-sum" class="town-act-btn">Copy town summary to share</button>
 <button type="button" id="print-town" class="town-act-btn">Print town sheet</button>
 </div>
 <script>(function(){{
   var btn=document.getElementById("copy-town-sum"); if(!btn)return;
  var txt={js_sum};
  btn.addEventListener("click",function(){{
    var orig=btn.textContent;
    function done(){{btn.textContent="\u2713 Summary copied";btn.classList.add("copied");
      setTimeout(function(){{btn.textContent=orig;btn.classList.remove("copied");}},2400);}}
    if(navigator.clipboard&&navigator.clipboard.writeText){{
      navigator.clipboard.writeText(txt).then(done).catch(fallback);
    }}else fallback();
    function fallback(){{
      var ta=document.createElement("textarea");ta.value=txt;
      ta.style.position="fixed";ta.style.opacity="0";document.body.appendChild(ta);
      ta.select();try{{document.execCommand("copy");done();}}catch(e){{}}
      document.body.removeChild(ta);
    }}
  }});
  var pr=document.getElementById("print-town");
  if(pr)pr.addEventListener("click",function(){{window.print();}});
}})();</script>"""


_TOWN_PRINT_CSS = """<style>
@media screen{.town-print-head{display:none}}
@media print{
 @page{margin:9mm}
 body{background:#fff!important;color:#111!important;font-size:8.5pt;line-height:1.3}
 header.site,footer.site,.breadcrumb,.town-actions,.taxcalc,
 .skip,.home-townpick,.no-print,button,input,select,figure .vizwrap,
 .viz,.town-sub,.meta,p.sub,.card.related,.state-link{display:none!important}
 main#main,article.wrap{width:100%!important;max-width:none!important;
  margin:0!important;padding:0!important;gap:.35rem!important}
 .card,.town-kpis,.towntab,.datatable,.town-print-head{
  background:#fff!important;border-color:#bbb!important;color:#111!important;
  box-shadow:none!important;padding:.35rem!important;margin:0!important}
 .town-kpi{padding:.3rem!important}
 .town-kpi-k,.town-kpi-v,.town-kpi-s,.towntab td,.datatable td,
 .towntab th,.datatable th{color:#111!important;padding:.15rem .3rem!important}
 h1,h2,h3{break-after:avoid;margin:.25rem 0!important;font-size:11pt}
 p{margin:.2rem 0!important}
 a{color:#111!important;text-decoration:underline}
 table,.town-kpis{break-inside:avoid}
 .town-print-head{display:block!important;font-size:7.5pt;color:#444;
  border-bottom:1px solid #bbb;padding-bottom:3pt;margin-bottom:5pt}
}
</style>"""


def _tax_estimator_html(town: str, rate: float, state_rate: float | None,
                        assess_ratio: float, default_val: int, fy: str,
                        mv_rate: float | None = None) -> str:
    """Zero-backend interactive CT home & car (motor vehicle) property tax
    estimator embedded directly on every town page."""
    init_assessed = round(default_val * assess_ratio)
    init_annual = round(init_assessed * rate / 1000)
    init_monthly = round(init_annual / 12)
    state_note = ""
    if state_rate:
        st_annual = round(init_assessed * state_rate / 1000)
        diff = init_annual - st_annual
        sign = "+" if diff >= 0 else "-"
        state_note = f"{sign}${abs(diff):,}/yr"
    tabs_html = (
        '<div class="taxcalc-tabs" role="tablist" aria-label="Tax calculator mode">'
        '<button type="button" role="tab" aria-selected="true" class="on" data-mode="home">Home tax</button>'
        '<button type="button" role="tab" aria-selected="false" data-mode="car">Car tax</button>'
        '</div>'
    ) if mv_rate is not None else ""
    mv_js = f"{mv_rate:.6f}" if mv_rate is not None else "0"
    if abs(assess_ratio - 0.70) > 1e-9:
        ratio_label = (f"{town}\u2019s residential {assess_ratio * 100:.2f}% "
                       f"assessment ratio")
    else:
        ratio_label = (f"Connecticut\u2019s statutory "
                       f"{assess_ratio * 100:.0f}% assessment ratio")
    ratio_js = json.dumps(ratio_label)
    return f"""<div class="taxcalc" id="tax-estimator" aria-label="Property and car tax estimator for {_ESC(town)}">
<div class="taxcalc-head">
<div class="taxcalc-k">Interactive calculator · FY{_ESC(fy)} rates</div>
{tabs_html}
</div>
<h3 id="tc-title">Estimate a home property tax bill in {_ESC(town)}</h3>
<p class="taxcalc-sub" id="tc-sub">Enter a home\u2019s market value to calculate estimated municipal tax using {_ESC(town)}\u2019s FY{_ESC(fy)} mill rate ({rate:.2f} mills) and {_ESC(ratio_label)}.</p>
<div class="taxcalc-in">
<label class="sr-only" for="tc-val" id="tc-lab">Home market value in dollars</label>
<div class="taxcalc-field"><span>$</span><input id="tc-val" type="number" min="1000" step="10000" value="{default_val}" inputmode="numeric"></div>
<div class="taxcalc-chips" id="tc-chips" role="group" aria-label="Preset values">
<button type="button" data-v="300000">$300k</button>
<button type="button" data-v="450000">$450k</button>
<button type="button" data-v="650000">$650k</button>
<button type="button" data-v="1000000">$1M</button>
</div></div>
<div class="taxcalc-out">
<div class="taxcalc-box"><div class="tk">Est. annual tax</div><div class="tv" id="tc-yr">${init_annual:,}</div><div class="ts" id="tc-mo">${init_monthly:,} / month</div></div>
<div class="taxcalc-box"><div class="tk">Assessed value ({assess_ratio * 100:.0f}%)</div><div class="tv" id="tc-as">${init_assessed:,}</div><div class="ts" id="tc-stat">Per CGS &sect;12-64</div></div>
<div class="taxcalc-box"><div class="tk" id="tc-dfk">Vs. statewide rate</div><div class="tv" id="tc-df">{_ESC(state_note or "—")}</div><div class="ts" id="tc-ct">Weighted CT avg: {f"{state_rate:.2f} mills" if state_rate else "—"}</div></div>
</div>
<p class="taxcalc-note" id="tc-note">Municipal real-property rate only; separate fire, water, or sewer district mill rates, phase-ins, and personal exemptions are not included.</p>
</div>
<script>(function(){{
  var inp=document.getElementById("tc-val"); if(!inp)return;
  var homeRate={rate:.6f}, mvRate={mv_js}, ratioLabel={ratio_js}, stRate={state_rate if state_rate else 0:.6f},
      ratio={assess_ratio:.4f}, mvCap=32.46, town={json.dumps(town)}, fy={json.dumps(fy)},
      defHome={default_val}, mode="home";
  var elYr=document.getElementById("tc-yr"), elMo=document.getElementById("tc-mo"),
      elAs=document.getElementById("tc-as"), elDf=document.getElementById("tc-df"),
      elDfk=document.getElementById("tc-dfk"), elCt=document.getElementById("tc-ct"),
      elTitle=document.getElementById("tc-title"), elSub=document.getElementById("tc-sub"),
      elNote=document.getElementById("tc-note"), elStat=document.getElementById("tc-stat"),
      elChips=document.getElementById("tc-chips");
  function fmt(n){{return "$"+Math.round(n).toLocaleString("en-US");}}
  function bindChips(){{
    elChips.querySelectorAll("button").forEach(function(b){{
      b.addEventListener("click",function(){{inp.value=b.dataset.v; calc();}});
    }});
  }}
  function setMode(next){{
    if(next==="car"&&mvRate<=0)return;
    mode=next;
    document.querySelectorAll("#tax-estimator .taxcalc-tabs button").forEach(function(b){{
      var on=b.dataset.mode===mode; b.classList.toggle("on",on);
      b.setAttribute("aria-selected",on?"true":"false");
    }});
    if(mode==="car"){{
      elTitle.textContent="Estimate a car (motor vehicle) tax bill in "+town;
      elSub.textContent="Enter a vehicle\u2019s value (MSRP/depreciated value) to estimate annual CT car tax using "+town+"\u2019s FY"+fy+" motor-vehicle rate ("+mvRate.toFixed(2)+" mills; CT statutory cap is 32.46 mills).";
      elDfk.textContent="Vs. 32.46-mill cap";
      elCt.textContent=mvRate>=32.45?"At CT statutory cap (32.46 mills)":"CT max car cap: 32.46 mills";
      elStat.textContent="Per CGS \u00a712-71e";
      elNote.textContent="Connecticut caps municipal motor-vehicle mill rates at 32.46 mills. Actual bills depend on the state\u2019s statutory depreciation schedule for your vehicle\u2019s model year.";
      inp.step="1000"; inp.value="25000";
      elChips.innerHTML='<button type="button" data-v="15000">$15k</button><button type="button" data-v="25000">$25k</button><button type="button" data-v="40000">$40k</button><button type="button" data-v="60000">$60k</button>';
    }}else{{
      elTitle.textContent="Estimate a home property tax bill in "+town;
      elSub.textContent="Enter a home\u2019s market value to calculate estimated municipal tax using "+town+"\u2019s FY"+fy+" mill rate ("+homeRate.toFixed(2)+" mills) and "+ratioLabel+".";
      elDfk.textContent="Vs. statewide rate";
      elCt.textContent=stRate>0?"Weighted CT avg: "+stRate.toFixed(2)+" mills":"\u2014";
      elStat.textContent="Per CGS \u00a712-64";
      elNote.textContent="Municipal real-property rate only; separate fire, water, or sewer district mill rates, phase-ins, and personal exemptions are not included.";
      inp.step="10000"; inp.value=String(defHome);
      elChips.innerHTML='<button type="button" data-v="300000">$300k</button><button type="button" data-v="450000">$450k</button><button type="button" data-v="650000">$650k</button><button type="button" data-v="1000000">$1M</button>';
    }}
    bindChips(); calc();
  }}
  function calc(){{
    var v=Number(String(inp.value||"").replace(/[^0-9.]/g,""));
    if(!v||v<500)return;
    var r=mode==="car"?mvRate:homeRate;
    var as=v*ratio, yr=as*r/1000, mo=yr/12;
    elYr.textContent=fmt(yr); elMo.textContent=fmt(mo)+" / month";
    elAs.textContent=fmt(as);
    if(mode==="car"){{
      var d=Math.round(yr-(as*mvCap/1000));
      elDf.textContent=Math.abs(d)<=1?"At state cap":((d>=0?"+":"-")+fmt(Math.abs(d))+"/yr");
    }}else if(stRate>0){{
      var d=Math.round(yr-(as*stRate/1000));
      elDf.textContent=(d>=0?"+":"-")+fmt(Math.abs(d))+"/yr";
    }}
  }}
  inp.addEventListener("input",calc);
  bindChips();
  document.querySelectorAll("#tax-estimator .taxcalc-tabs button").forEach(function(b){{
    b.addEventListener("click",function(){{setMode(b.dataset.mode);}});
  }});
}})();</script>"""


def _mill_history_html(town: str, history: dict | None) -> str:
    """Compact multi-year municipal mill rate history table (FY2022–FY2027)
    sourced directly from CT OPM emyx-j53e."""
    if not isinstance(history, dict) or len(history) < 2:
        return ""
    items = sorted(history.items())
    first_fy, first_val = items[0]
    last_fy, last_val = items[-1]
    diff = round(float(last_val) - float(first_val), 2)
    diff_str = f"{diff:+.2f} mills"
    ths = "".join(f'<th scope="col">{_ESC(fy)}</th>' for fy, _ in items)
    tds = "".join(f'<td>{float(v):.2f}</td>' for _, v in items)
    return (
        f'<div class="mh-wrap">'
        f'<h3>{_ESC(town)} mill rate history ({_ESC(first_fy)}&ndash;{_ESC(last_fy)})</h3>'
        '<div class="tscroll" role="region" tabindex="0" '
        f'aria-label="{_ESC(town)} mill rate history table">'
        f'<table class="mh-table"><thead><tr><th>Real property</th>{ths}'
        f'<th>Change</th></tr></thead>'
        f'<tbody><tr><td>Mills per $1,000</td>{tds}'
        f'<td class="mh-delta">{_ESC(diff_str)}</td></tr></tbody></table></div>'
        '<p class="meta">Official CT OPM municipal real-property mill rates '
        '(excluding separate service-district levies). Large single-year drops '
        'typically follow a townwide 5-year property revaluation.</p></div>'
    )


def town_html(town: str, pieces: dict) -> str:
    """A town file is assembled from every local card that measures it.

    Each section names its own dataset and links its own story, so the page
    can hold two numbers from two files without implying they came from one.
    """
    esc = html.escape
    from . import towns as _towns
    snap = _towns.snapshot()
    rec = _towns.lookup(snap, town) if snap else None
    acs = _towns.table_for(rec, snap, esc) if rec else ""
    acs_css = (_towns._PAGE_CSS if rec else "") + _TOWN_PRINT_CSS

    sections, facts = [], []
    gl = pieces.get("grand_list_growth") or pieces.get("equalized_grand_list")
    if gl:
        row, card = gl
        n = card.get("answer_values", {}).get("n") or len(card.get("towns") or [])
        med = sorted(r["pct"] for r in card.get("towns") or [])
        median = med[len(med) // 2] if med else 0.0
        sections.append(
            f'<h2>Property tax base</h2>'
            f'<p class="sub">Net grand list from the CT Open Data Portal, via '
            f'<a href="/story/{card["id"]}">this story</a>.</p>'
            f'<table class="towntab"><tbody>'
            f'<tr><td>Net grand list, {esc(str(card["answer_values"].get("date", "")))}</td>'
            f'<td>${row["latest"]:,.0f}</td></tr>'
            f'<tr><td>Net grand list, prior vintage</td><td>${row["prior"]:,.0f}</td></tr>'
            f'<tr><td>Change between the latest two assessment rolls</td>'
            f'<td>${row["added"]:,.0f} ({row["pct"]:+.1f}%)</td></tr>'
            f'<tr><td>Rank among {n} Connecticut places (1 = highest)</td>'
            f'<td>{_towns._ord(row["rank"])}-highest of {n}</td></tr>'
            f'<tr><td>Statewide median change (for context)</td>'
            f'<td>{median:+.1f}%</td></tr>'
            f'</tbody></table>')
        facts.append(f'grand list ${row["latest"]:,.0f} ({row["pct"]:+.1f}%)')
    mr = pieces.get("mill_rates")
    if mr:
        row, card = mr
        av = card.get("answer_values", {})
        n = av.get("n") or len(card.get("towns") or [])
        fy = str(av.get("date", "")).replace("FY", "")
        rows = [
            f'<tr><td>Mill rate, FY{esc(fy)} (real property)</td>'
            f'<td>{row["rate"]:.2f} mills per $1,000</td></tr>',
            f'<tr><td>Rank among {n} Connecticut places (1 = highest)</td>'
            f'<td>{_towns._ord(row["rank"])}-highest of {n}</td></tr>',
            f'<tr><td>Compared with the statewide rate</td>'
            f'<td>{row["vs_state"]:.2f}× the statewide average</td></tr>']
        if row.get("mv_rate") is not None:
            mv = float(row["mv_rate"])
            cap_note = " (CT statutory cap)" if mv >= 32.45 else ""
            rows.append(
                f'<tr><td>Motor vehicle (car) mill rate, FY{esc(fy)}</td>'
                f'<td>{mv:.2f} mills per $1,000{cap_note}</td></tr>')
        if av.get("state"):
            rows.append('<tr><td>Statewide rate, weighted by taxable value'
                        f'</td><td>{av["state"]:.2f} mills</td></tr>')
        # mill rates are levied on ASSESSMENT, not market value; the card's
        # assess_ratio (from ODP's ten-mill land share) converts ACS value
        # into an honest estimate, labeled as one.
        if av.get("state") and rec and rec.get("value"):
            ratio = _towns.assess_ratio_for(town)
            est = rec["value"] * ratio * row["rate"] / 1000
            rows.append('<tr><td>Estimated tax on a median-value home'
                        f' (assessment {ratio * 100:.2f}% of market'
                        f'{" — Hartford residential exception" if ratio < 0.5 else " per state law"})</td>'
                        f'<td>${est:,.0f} a year</td></tr>')
        default_home = int(
            (pieces.get("home_sales_price") or [{}])[0].get("value")
            or (rec or {}).get("value")
            or 400000
        )
        calc_html = _tax_estimator_html(
            town, row["rate"], av.get("state"),
            _towns.assess_ratio_for(town), default_home, fy,
            mv_rate=row.get("mv_rate"),
        )
        hist_html = _mill_history_html(town, row.get("history"))
        sections.append(
            '<h2>Property &amp; car tax rate</h2>'
            '<p class="sub">Municipal mill rates for real property and motor '
            f'vehicles, fiscal year {esc(fy)}, from the CT Open Data Portal via '
            '<a href="/story/' + card["id"] + '">this story</a>. '
            'Service-district rates are separate and not shown here.</p>'
            '<table class="towntab"><tbody>' + ''.join(rows) + '</tbody></table>'
            + calc_html + hist_html)
        facts.append(f'mill rate {row["rate"]:.2f} ({row["vs_state"]:.2f}× state)')
    hs = pieces.get("home_sales_price")
    if hs:
        row, card = hs
        av = card.get("answer_values") or {}
        yr = str(av.get("date") or "")
        n = av.get("n") or len(card.get("towns") or [])
        st = av.get("state")
        sections.append(
            f'<h2>Single-family home sales</h2>'
            f'<p class="sub">Recorded single-family home closings ({esc(yr)}) '
            f'from the CT Office of Policy and Management via '
            f'<a href="/story/{card["id"]}">this story</a>.</p>'
            f'<table class="towntab"><tbody>'
            f'<tr><td>Median single-family sale price, {esc(yr)}</td>'
            f'<td>${row["value"]:,.0f}</td></tr>'
            f'<tr><td>Recorded single-family sales (&ge;$50,000)</td>'
            f'<td>{row.get("sales", 0):,} sales</td></tr>'
            f'<tr><td>Rank among {n} towns with &ge;10 sales (1 = highest)</td>'
            f'<td>{_towns._ord(row["rank"])}-highest of {n}</td></tr>'
            + (f'<tr><td>Statewide median single-family sale</td>'
               f'<td>${st:,.0f}</td></tr>' if st else '')
            + '</tbody></table>')
        facts.append(f'median {yr} home sale ${row["value"]:,.0f}')
    hp = pieces.get("housing_permits")
    if hp:
        row, card = hp
        av = card.get("answer_values") or {}
        yr = str(av.get("date") or "")
        n = av.get("n") or len(card.get("towns") or [])
        st = av.get("state")
        sections.append(
            f'<h2>New housing permits</h2>'
            f'<p class="sub">Annual residential housing units permitted '
            f'({esc(yr)}) from CT DECD via '
            f'<a href="/story/{card["id"]}">this story</a>.</p>'
            f'<table class="towntab"><tbody>'
            f'<tr><td>Housing units permitted, {esc(yr)}</td>'
            f'<td>{row["value"]:,} units</td></tr>'
            f'<tr><td>Prior year permitted</td>'
            f'<td>{row.get("prior", 0):,} units</td></tr>'
            f'<tr><td>Rank among {n} Connecticut towns (1 = highest)</td>'
            f'<td>{_towns._ord(row["rank"])}-highest of {n}</td></tr>'
            + (f'<tr><td>Statewide total permitted ({esc(yr)})</td>'
               f'<td>{st:,} units</td></tr>' if st else '')
            + '</tbody></table>')
        facts.append(f'{row["value"]:,} housing units permitted in {yr}')
    sc = pieces.get("school_spending_per_pupil")
    if sc:
        row, card = sc
        av = card.get("answer_values") or {}
        yr = str(av.get("date") or "")
        n = av.get("n") or len(card.get("towns") or [])
        st = av.get("state")
        sections.append(
            f'<h2>Public school spending</h2>'
            f'<p class="sub">Net current education expenditures per pupil '
            f'(CSDE / OPM Municipal Fiscal Indicators, {esc(yr)}) via '
            f'<a href="/story/{card["id"]}">this story</a>.</p>'
            f'<table class="towntab"><tbody>'
            f'<tr><td>Spending per public school student, {esc(yr)}</td>'
            f'<td>${row["value"]:,.0f}</td></tr>'
            f'<tr><td>Rank among {n} Connecticut towns (1 = highest)</td>'
            f'<td>{_towns._ord(row["rank"])}-highest of {n}</td></tr>'
            + (f'<tr><td>Statewide town median ({esc(yr)})</td>'
               f'<td>${st:,.0f}</td></tr>' if st else '')
            + '</tbody></table>')
        facts.append(f'school spending ${row["value"]:,.0f}/pupil')
    te = pieces.get("tax_exempt_share")
    if te:
        row, card = te
        av = card.get("answer_values") or {}
        yr = str(av.get("date") or "")
        n = av.get("n") or len(card.get("towns") or [])
        st = av.get("state")
        sections.append(
            '<h2>Tax-exempt property</h2>'
            f'<p class="sub">Share of total property assessment listed as '
            f'tax-exempt (OPM Municipal Fiscal Indicators, grand list {esc(yr)}) '
            f'via <a href="/story/{card["id"]}">this story</a>.</p>'
            '<table class="towntab"><tbody>'
            f'<tr><td>Tax-exempt share of total assessment ({esc(yr)})</td>'
            f'<td>{row["value"]:.1f}%</td></tr>'
            f'<tr><td>Rank among {n} Connecticut towns (1 = highest)</td>'
            f'<td>{_towns._ord(row["rank"])}-highest of {n}</td></tr>'
            + (f'<tr><td>Statewide town median ({esc(yr)})</td>'
               f'<td>{st:.1f}%</td></tr>' if st is not None else '')
            + '</tbody></table>')
        facts.append(f'tax-exempt share {row["value"]:.1f}%')
    debt = pieces.get("municipal_debt_per_capita")
    if debt:
        row, card = debt
        av = card.get("answer_values") or {}
        yr = str(av.get("date") or "")
        n = av.get("n") or len(card.get("towns") or [])
        st = av.get("state")
        sections.append(
            '<h2>Municipal debt per resident</h2>'
            f'<p class="sub">Bonded long-term debt divided by the state '
            f'population estimate (OPM Municipal Fiscal Indicators, '
            f'fiscal year ending {esc(yr)}) via '
            f'<a href="/story/{card["id"]}">this story</a>.</p>'
            '<table class="towntab"><tbody>'
            f'<tr><td>Bonded long-term debt per resident (FY{esc(yr)})</td>'
            f'<td>${row["value"]:,.0f}</td></tr>'
            f'<tr><td>Rank among {n} Connecticut towns (1 = highest)</td>'
            f'<td>{_towns._ord(row["rank"])}-highest of {n}</td></tr>'
            + (f'<tr><td>Statewide town median (FY{esc(yr)})</td>'
               f'<td>${st:,.0f}</td></tr>' if st is not None else '')
            + '</tbody></table>')
        facts.append(f'bonded debt ${row["value"]:,.0f}/resident')
    if not sections:
        return ""
    tslug = _slug(town)
    body = f"""{acs_css}<article class="wrap col">
<div class="breadcrumb"><a href="/towns">← All 169 towns</a></div>
<p class="town-print-head">CT Signal · {esc(town)}, Connecticut · public-data town sheet · ctsignal.org/town/{tslug} · printed {esc(dt.datetime.now(dt.timezone.utc).date().isoformat())}</p>
<div class="label">Connecticut town file</div>
<h1 style="font:700 clamp(1.85rem,4vw,2.5rem)/1.12 var(--serif);margin:.35rem 0 .3rem">{esc(town)}</h1>
<p class="sub">Every local number the desk holds for this town, each naming its
own source. Know where you live.</p>
{_town_kpis_html(town, pieces, rec, snap)}
{_town_share_bar_html(town, tslug, pieces, rec, snap)}
{_town_lede(town, pieces, rec, snap)}
{''.join(sections)}
{acs}
{_town_nearby_html(town, pieces)}
{_town_related_html(pieces)}
<p class="meta">Dataset citations and the literal queries live on the linked
stories; errors are corrected publicly.</p>
</article>"""
    timg = f"{config.SITE_URL}/assets/town-{tslug}.png"
    if (config.ROOT / "assets" / f"town-{tslug}.png").exists():
        body = body.replace(
            '<p class="meta">Dataset citations',
            f'<p class="meta" style="margin:.5rem 0 0"><a href="{timg}">'
            'Share card for ' + esc(town) + ' (PNG, 1200×630)</a>'
            ' — generated from the numbers on this page. '
            f'<a href="/town/{tslug}/feed.xml">Subscribe</a>'
            ' to updates for this town (Atom).'
            + (_MY_TOWN_BTN % tslug) + '</p>'
            '<p class="meta">Dataset citations')
    mr = pieces.get("mill_rates")
    hs = pieces.get("home_sales_price")
    fy_lbl = str((mr[1].get("answer_values") or {}).get("date") or "FY2027") if mr else ""
    if mr and fy_lbl:
        title = (f"{town}, CT Mill Rate {fy_lbl} ({mr[0]['rate']:.2f} mills) "
                 "& Property Tax · CT Signal")
    else:
        title = f"{town}, CT: Property Tax, Home Sales & Census Data · CT Signal"
    seo_bits = []
    if mr:
        seo_bits.append(f"{fy_lbl} mill rate ({mr[0]['rate']:.2f})")
    seo_bits.append("property tax calculator")
    if hs and hs[0].get("value"):
        hs_yr = str((hs[1].get("answer_values") or {}).get("date") or "2024")
        seo_bits.append(f"{hs_yr} median home sale (${hs[0]['value']:,.0f})")
    seo_bits.append("school spending & Census income")
    seo_desc = f"{town}, CT: {', '.join(seo_bits)} — official CT public data."
    # The og:description stays synced to the share card's five Census numbers.
    from . import towns as _tw
    _b = _tw.briefs()
    _r = _b.get("towns", {}).get(_slug(town))
    if _r:
        _v = _r["v"]
        def _f(i, k):
            v = _v[i][0]
            if v is None:
                return "not published"
            if k == "poverty":
                return f"{v:.1f}%"
            if k == "age":
                return str(round(v))
            return (f"${v/1e6:.2f}M" if v >= 1_000_000
                    else f"${v:,.0f}")
        og_desc = (f"{town}, {_b['vintage']}: median household "
                   f"income {_f(2, 'income')}, {_f(3, 'poverty')} "
                   f"below poverty, median rent {_f(4, 'rent')}, "
                   f"median home value {_f(5, 'value')}, median age "
                   f"{_f(1, 'age')}.")
        og_desc = og_desc + " Ranks, sources and the town file: "
        og_desc += f"{config.SITE_URL}/town/{_slug(town)}"
    else:
        og_desc = seo_desc
    url = f"{config.SITE_URL}/town/{_slug(town)}"
    ld = theme.graph_json_ld(
        {"@type": "WebPage", "@id": f"{url}#webpage", "url": url,
         "name": title, "description": seo_desc,
         "isPartOf": {"@type": "WebSite",
                      "@id": f"{config.SITE_URL}/#website"},
         "inLanguage": "en-US"},
        {"@type": "Place", "@id": f"{url}#place", "name": town,
         "containedInPlace": {"@type": "AdministrativeArea",
                              "name": "Connecticut"}},
        theme.breadcrumb_json_ld([
            ("CT Signal", f"{config.SITE_URL}/"),
            ("Towns", f"{config.SITE_URL}/towns"),
            (town, url),
        ]))
    page = theme.page(title=title, desc=seo_desc, og_desc=og_desc,
                      path=f'/town/{_slug(town)}', body=body, compact=True,
                      image=(timg if (config.ROOT / 'assets' /
                               f'town-{tslug}.png').exists() else None),
                      json_ld=ld)
    # Feed readers should find the town feed without a human clicking first.
    alt = (f'<link rel="alternate" type="application/atom+xml" '
           f'title="CT Signal \u2014 {esc(town)} (Atom)" '
           f'href="/town/{tslug}/feed.xml">')
    return page.replace("</head>", alt + "</head>", 1)


def _archive_index() -> list[dict]:
    """Newest surviving vintage per card, from the raw JSON audit trail."""
    seen: dict[str, tuple[str, dict]] = {}
    for path in config.ARCHIVE_DIR.rglob("*.json"):
        try:
            c = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        prev = seen.get(c["id"])
        if prev is None or c.get("generated_at", "") > prev[0]:
            seen[c["id"]] = (c.get("generated_at", ""), c)
    return [c for _, c in sorted(seen.values(),
                                key=lambda pair: pair[0], reverse=True)]


def archive_html(cards: list[dict], history: list[dict] | None = None) -> str:
    """Publication index: every card ever published, newest first, with the
    finding visible before the click. Raw JSON stays the audit trail."""
    history = history if history is not None else _archive_index()
    topics = sorted({c.get("topic", "") for c in history if c.get("topic")})
    body = f"""<article class="wrap col">
<header class="bloghead">
<div class="label">Stories</div>
<h1>Every story we&rsquo;ve published</h1>
<p class="blogdek">{len(history)} findings, kept forever &mdash; each with the
data vintage it was built from, and every vintage that superseded it. Raw
JSON lives in the repository; this page is the readable index.</p>
{_topic_chips(topics)}
</header>
{_archive_blocks(history)}
</article>"""
    url = f"{config.SITE_URL}/archive"
    ld = theme.graph_json_ld(
        {"@type": "CollectionPage",
         "@id": f"{url}#webpage", "url": url,
         "name": "Every story CT Signal has published",
         "description": "Every story CT Signal has published, with its finding, "
                        "desk and data vintage kept forever.",
         "mainEntity": _item_list_json_ld(history),
         "isPartOf": {"@type": "WebSite", "@id": f"{config.SITE_URL}/#website"},
         "inLanguage": "en-US"},
        theme.breadcrumb_json_ld([
            ("CT Signal", f"{config.SITE_URL}/"),
            ("Stories", url),
        ]))
    return theme.page(title="Stories · CT Signal",
                      desc="Every story CT Signal has published, with its "
                           "finding, desk and data vintage kept forever.",
                      path="/archive", body=body, compact=True, json_ld=ld)


# --------------------------------------------------------- weekly briefs ---

def _parse_digest_issue(issue: str, ddir: pathlib.Path,
                        cards_by_id: dict[str, dict]) -> dict | None:
    """Load structured weekly issue metadata from JSON sidecar, or parse an
    older HTML-only digest issue cleanly so historical issues stay readable."""
    jpath = ddir / f"{issue}.json"
    if jpath.exists():
        try:
            return json.loads(jpath.read_text())
        except (OSError, ValueError):
            pass
    hpath = ddir / f"{issue}.html"
    if not hpath.exists():
        return None
    raw = hpath.read_text()
    m_sub = re.search(r"<h1[^>]*>(.*?)</h1>", raw, re.S)
    subject = html.unescape(re.sub(r"<[^>]+>", "", m_sub.group(1)).strip()) if m_sub else f"CT Signal: {issue}"
    seen_ids: list[str] = []
    for cid in re.findall(r"/story/([0-9a-f]{12})", raw):
        if cid not in seen_ids:
            seen_ids.append(cid)
    stories = []
    for cid in seen_ids:
        c = cards_by_id.get(cid)
        if c:
            stories.append({
                "id": cid, "topic": c.get("topic", ""), "stream": c.get("stream", ""),
                "question": c["question"], "answer_text": c["answer_text"],
                "date": str((c.get("answer_values") or {}).get("date") or ""),
            })
    return {"issue": issue, "subject": subject, "tiles": [], "stories": stories}


_DIGEST_PRIORITY = {
    "housing_permits": 0, "mill_rates": 1, "home_sales_price": 2,
    "unemployment": 3, "school_spending_per_pupil": 4,
    "grand_list_growth": 5, "northeast_electricity": 6,
}


def _digest_rank_key(c: dict):
    src = str((c.get("headline") or {}).get("source", "")).lower()
    is_demo = "fixture" in src
    is_ct = (c.get("stream") in ("local", "stackup")
             or c.get("indicator") in ("weather_anomaly", "ct_unemployment",
                                       "northeast_electricity"))
    prio = _DIGEST_PRIORITY.get(str(c.get("indicator") or ""), 20)
    try:
        fresh = dt.datetime.fromisoformat(_sort_time(c)).timestamp()
    except ValueError:
        fresh = 0.0
    return (1 if is_demo else 0, 0 if is_ct else 1, -fresh, prio)


def _current_week_issue(cards: list[dict]) -> dict | None:
    if not cards:
        return None
    week = dt.date.fromisoformat(
        max(c["generated_at"] for c in cards)[:10]).isocalendar()
    issue = f"{week.year}-W{week.week:02d}"
    board_path = config.ROOT / "board.json"
    tiles = []
    if board_path.exists():
        try:
            tiles = json.loads(board_path.read_text()).get("tiles") or []
        except (OSError, ValueError):
            tiles = []
    prev_lead = None
    for ddir in (config.ROOT / "data" / "digests",
                 config.OUTPUT_DIR / "digest"):
        if not ddir.exists():
            continue
        prevs = sorted(p for p in ddir.glob("*.json") if p.stem != issue)
        if prevs:
            try:
                prev_lead = ((json.loads(prevs[-1].read_text()).get("stories")
                              or [{}])[0].get("id"))
            except (OSError, ValueError):
                prev_lead = None
            break
    candidates = [c for c in cards if c["id"] != prev_lead] or cards
    ordered = sorted(candidates, key=_digest_rank_key)
    lead_card = ordered[0]
    if lead_card.get("indicator") == "housing_permits" and lead_card.get("towns"):
        top = lead_card["towns"][0]
        av = lead_card.get("answer_values") or {}
        total = int(av.get("state") or 0)
        if total > 0:
            lead = (f"{top['town']} permitted {top['value'] / total * 100:.1f}% of "
                    f"Connecticut's new housing in {av.get('date', '2025')}")
        else:
            lead = lead_card["answer_text"].split(" — ")[0].split(". ")[0]
    else:
        lead = lead_card["answer_text"].split(" — ")[0].split(". ")[0]
    lead = re.sub(r"\s+over the \d+ days ending \d{4}-\d{2}-\d{2}", "",
                  lead).strip()
    return {
        "issue": issue,
        "subject": f"CT Signal: {lead}",
        "generated_at": max(c["generated_at"] for c in cards),
        "preview": True,
        "tiles": [
            {"title": t["title"], "value": t["value"],
             "rank_label": t.get("rank_label", ""), "n": t["n"], "date": t["date"]}
            for t in tiles
        ],
        "stories": [
            {"id": c["id"], "topic": c.get("topic", ""), "stream": c.get("stream", ""),
             "question": c["question"], "answer_text": c["answer_text"],
             "date": str((c.get("answer_values") or {}).get("date") or "")}
            for c in ordered[:6]
        ],
    }


def week_issue_html(issue_data: dict, all_issues: list[str]) -> str:
    esc = html.escape
    iss = issue_data["issue"]
    tiles = issue_data.get("tiles") or []
    board_html = ""
    if tiles:
        trows = "".join(
            f'<tr><td>{esc(str(t["title"]))}</td>'
            f'<td class="num">{esc(str(t["value"]))}</td>'
            f'<td>{esc(str(t.get("rank_label") or ""))} of {esc(str(t.get("n") or ""))} peers</td>'
            f'<td>{esc(str(t.get("date") or ""))}</td></tr>'
            for t in tiles
        )
        board_html = (
            '<h2>Connecticut board snapshot</h2>'
            '<div class="tscroll" role="region" tabindex="0" '
            'aria-label="Connecticut board snapshot table">'
            '<table class="week-board"><thead><tr>'
            '<th scope="col">Measure</th><th scope="col">Connecticut</th><th scope="col">Rank</th><th scope="col">Data</th>'
            f'</tr></thead><tbody>{trows}</tbody></table></div>'
        )
    cards_html = "".join(
        f'<article class="card"><div class="label">{esc(str(s.get("topic") or "signal"))}'
        + (f' · data {esc(str(s["date"]))}' if s.get("date") else '')
        + f'</div><h2 style="font:700 1.25rem/1.25 var(--serif);margin:.3rem 0 .25rem">'
        f'<a href="/story/{esc(s["id"])}">{esc(s["question"])}</a></h2>'
        f'<p style="margin:.25rem 0 .45rem">{esc(s["answer_text"])}</p>'
        f'<p class="meta"><a href="/story/{esc(s["id"])}">See chart, dataset &amp; exact query &rarr;</a></p>'
        f'</article>'
        for s in (issue_data.get("stories") or [])
    )
    idx = all_issues.index(iss) if iss in all_issues else -1
    nav_bits = ['<a href="/week">&larr; All weekly briefs</a>']
    if idx >= 0 and idx + 1 < len(all_issues):
        nxt = all_issues[idx + 1]
        nav_bits.append(f'<a href="/week/{esc(nxt)}">Older: {esc(nxt)} &rarr;</a>')
    if idx > 0:
        prv = all_issues[idx - 1]
        nav_bits.append(f'<a href="/week/{esc(prv)}">&larr; Newer: {esc(prv)}</a>')
    headline = re.sub(r"^CT Signal:\s*", "", str(issue_data.get("subject") or f"CT Signal {iss}"))
    if issue_data.get("reconstructed"):
        status = ('<p class="meta">Reconstructed from the story archive; this is '
                  'not the exact email that was sent.</p>')
    elif issue_data.get("preview"):
        status = ('<p class="meta">Preview — this issue is scheduled for '
                  'Sunday’s draft and Monday’s email.</p>')
    else:
        status = ""
    body = f"""<article class="wrap col">
<div class="breadcrumb"><a href="/week">&larr; Weekly brief archive</a></div>
<header class="bloghead">
<div class="label">Weekly brief · Issue {esc(iss)}</div>
<h1>{esc(headline)}</h1>
<p class="blogdek">One weekly snapshot of what moved in Connecticut public data.</p>
{status}
</header>
{board_html}
<h2>Top findings this week</h2>
{cards_html or '<p class="meta">Story receipts for this issue live in <a href="/archive">the story archive</a>.</p>'}
<div class="card"><h2 class="label">Explore your town</h2>
<p>Check your town\u2019s property tax rate, 2024 home sales, and school spending on
<a href="/towns">the 169-town map</a>, or put two municipalities side by side on
<a href="/compare">Compare towns</a>.</p></div>
<p class="meta" style="display:flex;flex-wrap:wrap;gap:.5rem 1.2rem">{" ".join(nav_bits)}</p>
</article>"""
    url = f"{config.SITE_URL}/week/{iss}"
    ld = theme.graph_json_ld(
        {"@type": "WebPage", "@id": f"{url}#webpage", "url": url,
         "name": f"Weekly brief {iss} · CT Signal",
         "description": issue_data.get("subject") or f"CT Signal weekly brief {iss}",
         "isPartOf": {"@type": "WebSite", "@id": f"{config.SITE_URL}/#website"},
         "inLanguage": "en-US"},
        theme.breadcrumb_json_ld([
            ("CT Signal", f"{config.SITE_URL}/"),
            ("Weekly brief", f"{config.SITE_URL}/week"),
            (iss, url),
        ]))
    return theme.page(
        title=f"Weekly brief {iss} · CT Signal",
        desc=str(issue_data.get("subject") or f"CT Signal weekly brief {iss}"),
        path=f"/week/{iss}", body=body, compact=True, json_ld=ld,
    )


def week_index_html(issues: list[dict]) -> str:
    esc = html.escape
    def _badge(it: dict) -> str:
        if it.get("reconstructed"):
            return ' <span class="badge">reconstructed</span>'
        if it.get("preview"):
            return ' <span class="badge">preview</span>'
        return ""
    lis = "".join(
        f'<li><div><div class="week-meta">Issue {esc(it["issue"])}{_badge(it)}</div>'
        f'<a href="/week/{esc(it["issue"])}">{esc(it.get("subject") or it["issue"])}</a></div>'
        f'<a class="more" href="/week/{esc(it["issue"])}">Read brief &rarr;</a></li>'
        for it in issues
    )
    body = f"""<article class="wrap col">
<header class="bloghead">
<div class="label">Weekly brief</div>
<h1>What moved in Connecticut data</h1>
<p class="blogdek">Weekly briefs archived as permanent web pages —
Connecticut\u2019s board snapshot and top data-backed findings. Issues marked
reconstructed were rebuilt from the story archive, not from the sent email.</p>
</header>
<ul class="week-list">{lis}</ul>
<div class="card"><h2 class="label">Get the Monday email</h2>
<p>Want this brief in your inbox every Monday morning? Use the subscribe box in
the footer below — one email per week, one-click unsubscribe.</p></div>
</article>"""
    url = f"{config.SITE_URL}/week"
    ld = theme.graph_json_ld(
        {"@type": "CollectionPage", "@id": f"{url}#webpage", "url": url,
         "name": "Weekly brief archive · CT Signal",
         "description": "Every weekly CT Signal brief archived on the web.",
         "isPartOf": {"@type": "WebSite", "@id": f"{config.SITE_URL}/#website"},
         "inLanguage": "en-US"},
        theme.breadcrumb_json_ld([
            ("CT Signal", f"{config.SITE_URL}/"),
            ("Weekly brief", url),
        ]))
    return theme.page(
        title="Weekly brief · CT Signal",
        desc="Every Monday CT Signal data brief archived on the web.",
        path="/week", body=body, compact=True, json_ld=ld,
    )


def write_week_pages(cards: list[dict]) -> None:
    """Publish /week/ archive and /week/<YYYY-WNN>/ pages from output/digest."""
    ddirs = [config.ROOT / "data" / "digests", config.OUTPUT_DIR / "digest"]
    cards_by_id = {c["id"]: c for c in (cards or [])}
    found: dict[str, dict] = {}
    stems = sorted({
        p.stem for ddir in ddirs if ddir.exists()
        for p in ddir.iterdir()
        if re.fullmatch(r"\d{4}-W\d{2}", p.stem)
    }, reverse=True)
    for iss in stems:
        for ddir in ddirs:
            parsed = _parse_digest_issue(iss, ddir, cards_by_id)
            if parsed:
                found[iss] = parsed
                break
    cur = _current_week_issue(cards)
    if cur:
        # Respect a structured JSON digest sidecar if make_digest.py already
        # built this week's issue, refreshing only live board tiles when newer.
        if cur["issue"] not in found:
            found[cur["issue"]] = cur
        elif cur.get("tiles"):
            found[cur["issue"]]["tiles"] = cur["tiles"]
    if not found:
        return
    ordered_ids = sorted(found.keys(), reverse=True)
    ordered_issues = [found[k] for k in ordered_ids]
    wroot = config.ROOT / "week"
    wroot.mkdir(parents=True, exist_ok=True)
    util.atomic_write_text(wroot / "index.html", week_index_html(ordered_issues))
    for iss_data in ordered_issues:
        sub = wroot / iss_data["issue"]
        sub.mkdir(parents=True, exist_ok=True)
        util.atomic_write_text(
            sub / "index.html",
            week_issue_html(iss_data, ordered_ids),
        )
