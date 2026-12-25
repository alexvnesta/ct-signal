"""Homepage export: the Connecticut board + the rolling feed of answered
questions, server-rendered so crawlers, RSS readers, and link previews all see
real content. Charts embed as JSON islands; the vega loader in theme upgrades
them to SVG progressively.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import html
import json

from . import cards as _cards
from . import config, theme, util

_ESC = html.escape

# A Connecticut trigger is worth the lead only while it is still this week's
# news. Without a horizon the CT-first rule can promote a month-old card ahead
# of today's data; the fallback is the freshest card overall.
LEAD_CT_WINDOW_H = 72


def _parse(ts: str) -> dt.datetime:
    return util.parse_ts(ts)


def ago(iso: str, now: dt.datetime) -> str:
    """Honest freshness as machine-readable <time>: relative while fresh,
    absolute date past a day, always the publish wall clock in ET. 'now' is
    the publish moment, never the card's own stamp — a lead that has not
    been replaced can never claim 'just now' hours later."""
    d = _parse(iso)
    s = max(0.0, (now - d).total_seconds())
    when = util.clock(util.et(d))
    if s < 90:
        label = when
    elif s < 5400:
        label = f"{round(s / 60)} min ago · {when}"
    elif s < 86400:
        label = f"{round(s / 3600)} h ago · {when}"
    else:
        label = f"{util.et(d):%b %-d} · {when}"
    return f'<time datetime="{iso}">{label}</time>'


def _trigger_line(card: dict) -> str:
    prefix, title = theme.trigger_parts(card)
    return (f'<span class="trig"><span class="srclabel">In the news:</span> '
            f'{prefix}{title}</span>')


def _kicker(card: dict, when: str) -> str:
    cache = ' <span class="badge">cache</span>' if card.get("cache") else ""
    return (f'{_ESC(card["topic"])} · {_ESC(card["stream"])} desk'
            f'{cache} · {when}')


def _front_town_box() -> str:
    """Compact town jump widget under the lead card: gives readers an
    immediate local door right on the front page and balances column height."""
    from . import towns as _tw
    snap = _tw.snapshot()
    if not snap or not snap.get("towns"):
        return ""
    opts = '<option value="" selected>Choose a town…</option>' + "".join(
        f'<option value="{_ESC(t["slug"])}">{_ESC(t["name"])}</option>'
        for t in sorted(snap["towns"], key=lambda r: r["name"])
    )
    return f"""<aside class="front-town" aria-label="Look up your Connecticut town">
<div class="front-town-h">Know where you live</div>
<p>Jump to any of Connecticut\u2019s {len(snap["towns"])} town files — mill rate,
property tax estimator, 2024 home sales, school spending, and Census figures.</p>
<form class="front-town-form" onsubmit="var s=document.getElementById('ft-sel').value;if(s)location.href='/town/'+s;return false;">
<label class="sr-only" for="ft-sel">Choose a Connecticut town</label>
<select id="ft-sel">{opts}</select>
<button type="submit">Open town file \u2192</button>
</form>
<p style="margin:.55rem 0 0;font-size:.82rem"><a href="/compare">Compare two Connecticut towns side by side \u2192</a></p></aside>"""


def home_html(cards: list[dict], board: dict) -> str:
    """The Upshot front page: one lead, three supporting stories, a town
    door, six numbers, and a short latest list. No wire, no duplicate
    cards, no US-only macro context."""
    now = dt.datetime.now(dt.timezone.utc)
    if cards:
        now = max(now, _parse(cards[0]["generated_at"]))
    if not cards:
        return theme.page(
            title="CT Signal — Connecticut’s data desk",
            desc="Connecticut’s data desk.",
            path="/",
            body='<section class="latest"><div class="frontbar"><p class="frontdek">No stories published yet.</p></div><h2 class="vh">The desk is quiet.</h2></section>',
            og_title="CT Signal — Connecticut’s data desk",
            json_ld=theme.site_json_ld())

    def _ct_trigger(x):
        h = x.get("headline") or {}
        return (x.get("stream") == "ct" or h.get("stream") == "ct"
                or int(h.get("ct_hits") or 0) >= 2)

    def _is_ct_card(x):
        if x.get("stream") in ("local", "stackup", "ct"):
            return True
        if x.get("indicator") in ("weather_anomaly", "ct_unemployment",
                                  "northeast_electricity"):
            return True
        if x.get("stream") == "national":
            return False
        return _ct_trigger(x)

    ct = [c for c in cards if _is_ct_card(c)] or list(cards)
    # The Upshot lead is an explanatory Connecticut story, not the daily
    # weather refresh. Prefer local/stackup cards; fall back to other CT
    # series; use weather only when it is the only CT story.
    preferred = [c for c in ct
                 if c.get("stream") in ("local", "stackup")
                 and c.get("indicator") != "weather_anomaly"]
    nonweather = [c for c in ct if c.get("indicator") != "weather_anomaly"]
    lead = (preferred or nonweather or ct)[0]
    support: list[dict] = []
    seen = {lead["id"]}
    for c in ct[1:]:
        if c["id"] in seen:
            continue
        if c["topic"] == lead["topic"]:
            continue
        if any(s["topic"] == c["topic"] for s in support):
            continue
        support.append(c)
        seen.add(c["id"])
        if len(support) == 3:
            break
    if len(support) < 3:
        for c in ct[1:]:
            if c["id"] in seen:
                continue
            support.append(c)
            seen.add(c["id"])
            if len(support) == 3:
                break
    lead_val = (lead.get("answer_values") or {}).get("value")
    latest = [c for c in ct[1:] if c["id"] not in seen
              and not (c.get("topic") == lead.get("topic")
                       and (c.get("answer_values") or {}).get("value") == lead_val)][:5]

    from . import newsroom
    c = lead
    finding = _lead_headline(c)
    lede_txt = newsroom._story_lede(c)
    vdesc, vlabel = newsroom.chart_intro(c, on_home=True)
    heroviz = ""
    if c.get("chart"):
        heroviz = theme.viz(
            newsroom._spec_json(c["chart"]), "heroviz",
            label=vlabel, caption=vdesc,
            preview_src=newsroom._chart_svg_src(c))
    data_date = str((c.get("answer_values") or {}).get("date") or "")
    lead_html = f"""<article class="lead">
<span class="kicker"><a href="/topic/{_ESC(c["topic"])}">{_ESC(newsroom.topic_label(c["topic"]))}</a>{(" · " + _ESC(newsroom._headline_date(data_date))) if data_date else ""}</span>
<h2 class="lead-h"><a href="/story/{c["id"]}">{_ESC(finding)}</a></h2>
<p class="lead-dek">{_ESC(c["question"])}</p>
{heroviz}
<p class="meta">{_trigger_line(c)} <span class="when">{ago(c["generated_at"], now)}</span></p>
<p class="meta"><a href="/story/{c["id"]}">Read the story →</a></p>
</article>"""

    support_html = ""
    for sc in support:
        sc_finding = _lead_headline(sc)
        sc_lede = newsroom._story_lede(sc)
        if sc_lede.strip().lower().rstrip(".") == sc_finding.strip().lower().rstrip("."):
            sc_lede = ""
        elif sc_lede.startswith("That ranks "):
            sc_lede = ""
        elif sc_lede and any(tok in sc_finding for tok in re.findall(r"\$[\d.]+[BMK]?", sc_lede)):
            sc_lede = ""
        support_html += f"""<article class="support-card">
<span class="kicker"><a href="/topic/{_ESC(sc["topic"])}">{_ESC(newsroom.topic_label(sc["topic"]))}</a></span>
<h3><a href="/story/{sc["id"]}">{_ESC(sc_finding)}</a></h3>
{f'<p>{_ESC(sc_lede)}</p>' if sc_lede else ''}
</article>"""

    tiles_html = ""
    for t in board.get("tiles", [])[:6]:
        tiles_html += f"""<a class="number" href="/indicator/{_ESC(str(t["id"]))}">
<span class="number-label">{_ESC(t["title"])}</span>
<span class="number-value">{_ESC(str(t["value"]))}</span>
<span class="number-note">{_ESC(str(t.get("rank_label") or ""))} of {_ESC(_peer_label(t["n"]))} · {_ESC(newsroom._headline_date(str(t["date"])))}</span>
</a>"""

    latest_html = ""
    for lc in latest:
        latest_html += f"""<li><a href="/story/{lc["id"]}">{_ESC(newsroom._finding(lc))}</a><span class="when">{ago(lc["generated_at"], now)}</span></li>"""

    town_box = _front_town_box()
    body = f"""<section class="latest" id="signals">
<h1 class="vh">Today’s Connecticut data desk</h1>
<div class="frontbar">
<p class="frontdek">Connecticut’s data desk: what the numbers say about the state, with the receipts. Annual series show their latest year; live series run through {_ESC(_live_month(cards))}.</p>
<p class="frontlinks"><a href="/archive">All stories →</a> · <a href="/week">Weekly brief →</a></p>
</div>
</section>
<div class="home-lead">{lead_html}</div>
<div class="home-support">{support_html}</div>
<div class="home-band">{town_box}</div>
<section class="home-numbers"><h2>Connecticut in six numbers</h2>
<p class="sechelp">Where the state stands among its peers. Each number links to the file behind it.</p>
<div class="number-grid">{tiles_html}</div></section>
<section class="home-latest"><h2>Latest from the desk</h2>
<ul class="latest-list">{latest_html}</ul>
<p class="meta"><a href="/archive">All published stories →</a></p></section>"""

    return theme.page(
        title="CT Signal — Connecticut’s data desk",
        desc="Connecticut’s data desk: explanatory stories and public data on housing, taxes, towns, and the economy.",
        path="/", body=body,
        og_title="CT Signal — Connecticut’s data desk",
        json_ld=theme.site_json_ld())


def _lead_headline(card: dict) -> str:
    """The front-page headline keeps the peer rank: it is the finding.
    Story H1s still use newsroom._finding (rank in the lede), so the two
    surfaces can differ without inventing a number."""
    from . import newsroom
    raw = str(card.get("answer_text") or card.get("question") or "").strip()
    raw = raw.split(" — ")[0]
    raw = re.split(r"(?<=[.!?])\s+", raw)[0]
    raw = re.sub(r" for a series that.*$", "", raw)
    raw = re.sub(r"\b\d{4}-\d{2}(?:-\d{2})?\b",
                 lambda m: newsroom._headline_date(m.group(0)), raw)
    raw = re.sub(r"of (\d+) peers", lambda m: f"of {_peer_label(m.group(1))}", raw)
    return raw.rstrip(" .")


def _peer_label(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return f"{n} peers"
    if n == 51:
        return "51 states and D.C."
    if n == 52:
        return "52 states, D.C. and Puerto Rico"
    return f"{n} peers"


def _live_month(cards: list[dict]) -> str:
    _live = max((m.group(0) for c in cards
                 for m in re.finditer(r"\d{4}-\d{2}",
                                      str((c.get("answer_values") or {})
                                          .get("date", "")))), default="")
    _months = ("January", "February", "March", "April", "May", "June",
               "July", "August", "September", "October", "November",
               "December")
    return (f"{_months[int(_live[5:7]) - 1]} {_live[:4]}"
            if _live else "the latest release")


def publish(cards: list[dict], board: dict | None = None) -> None:
    config.OUTPUT_DIR.mkdir(exist_ok=True)
    feed = {
        "generated_at": cards[0]["generated_at"] if cards else None,
        "cards": cards,
    }
    util.write_json(config.OUTPUT_DIR / "cards.json", feed)
    if board is not None:
        util.write_json(config.OUTPUT_DIR / "board.json", board)
    from . import newsroom, share
    assets = config.ROOT / "assets"
    assets.mkdir(exist_ok=True)
    for card in cards:
        share.export_svg(card, assets)
    util.atomic_write_text(config.OUTPUT_DIR / "index.html",
                           home_html(cards, board or {}))
    newsroom.write_all(cards)
