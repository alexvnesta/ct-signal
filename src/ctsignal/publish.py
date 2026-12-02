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
    return (f'<span class="trig"><span class="srclabel">Source:</span> '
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
    opts = "".join(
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
    # Freshness is measured against the publish moment, never against the
    # lead's own stamp (an unreplaced lead must not claim 'just now' later).
    now = dt.datetime.now(dt.timezone.utc)
    if cards:
        now = max(now, _parse(cards[0]["generated_at"]))

    # Broadsheet front: lead story with its chart as the artwork, a column
    # of second stories, a dated rail of the rest. The grid is populated
    # top-down from the feed, so the layout can never disagree with it.
    lead = ""
    sec2 = ""
    rail = ""
    # The lead is the paper's opinion. A national headline alone does not
    # get to form one about Connecticut: the Connecticut stream must be in
    # on the trigger, or several independent CT newsrooms must be.
    def _ct_trigger(x):
        h = x.get("headline") or {}
        return (x.get("stream") == "ct" or h.get("stream") == "ct"
                or int(h.get("ct_hits") or 0) >= 2)
    # Prioritize Connecticut-specific stories (local town tables, CT stackups,
    # and CT-geo/CT-triggered series) for the lead and middle column so national
    # macro context never crowds out Connecticut on its own front page.
    def _is_ct_card(x):
        if x.get("stream") in ("local", "stackup"):
            return True
        if x.get("indicator") in ("weather_anomaly", "ct_unemployment", "northeast_electricity"):
            return True
        return _ct_trigger(x)

    if cards and not _ct_trigger(cards[0]):
        _i = next((i for i, x in enumerate(cards)
                   if _ct_trigger(x)
                   and (now - _parse(x["generated_at"])).total_seconds()
                   <= LEAD_CT_WINDOW_H * 3600), None)
        if _i:
            cards = [cards[_i]] + cards[:_i] + cards[_i + 1:]
    if cards:
        from . import newsroom
        c = cards[0]
        lead_head = ("Today\u2019s lead" if _ct_trigger(c)
                     else "From the data desk")
        heroviz = ""
        if c.get("chart"):
            vdesc, vlabel = newsroom.chart_intro(c, on_home=True)
            heroviz = theme.viz(
                newsroom._spec_json(c["chart"]), "heroviz",
                label=vlabel, caption=vdesc,
                preview_src=newsroom._chart_svg_src(c))
        # A story published today can legitimately rest on an older print
        # (FBI crime is annual) — the kicker says which, so "today" never
        # quietly borrows freshness the dataset does not have.
        _m = re.search(r"\d{4}", str((c.get("answer_values") or {})
                                     .get("date", "")))
        _vint = (f" · {_m.group()} annual · latest"
                 if _m and int(_m.group()) < dt.datetime.now().year else "")
        finding = newsroom._finding(c)
        lede_txt = newsroom._story_lede(c)
        lead = f"""<div class="lead-col">
<h2 class="lead-head">{lead_head}</h2>
<article class="lead">
<span class="kicker">{_ESC(c["topic"])} · {_ESC(c["stream"])} desk{_vint}</span>
<h2><a href="/story/{c["id"]}">{_ESC(finding)}</a></h2>
<p class="lead-q">{_ESC(c["question"])}</p>
<p class="lede">{_ESC(lede_txt)}</p>
{heroviz}
<div class="meta">{_trigger_line(c)}<span class="when">
{ago(c["generated_at"], now)}</span>
<a class="more" href="/story/{c["id"]}">Read the full story — with the chart
and the exact query \u2192</a></div></article>
{_front_town_box()}</div>"""

        # One jobs release must not become five of nine visible cards:
        # max two cards per triggering headline, max three per topic.
        # Keep the front page unmistakably Connecticut-first: whenever we hold
        # enough Connecticut/regional cards to fill the front page, keep US-only
        # FRED macro series in /archive and /indicators rather than diluting
        # the Connecticut board.
        def _trig(x):
            return (x.get("headline") or {}).get("url") or x["id"]
        trig = {_trig(cards[0]): 1}
        topic = {cards[0]["topic"]: 1}
        ct_rest = [x for x in cards[1:] if _is_ct_card(x)]
        us_rest = [x for x in cards[1:] if not _is_ct_card(x)]
        rest = ct_rest if len(ct_rest) >= 8 else ct_rest + us_rest
        sel = []
        for c in rest:
            if len(sel) >= 8:
                break
            if trig.get(_trig(c), 0) >= 2 or topic.get(c["topic"], 0) >= 3:
                continue
            trig[_trig(c)] = trig.get(_trig(c), 0) + 1
            topic[c["topic"]] = topic.get(c["topic"], 0) + 1
            sel.append(c)
        for c in sel[:3]:
            fig = ""
            tpath = newsroom._thumb_path(c)
            if tpath:
                v = hashlib.md5(tpath.read_bytes()).hexdigest()[:8]
                fig = (f'<a class="item-fig" href="/story/{c["id"]}" tabindex="-1" '
                       f'aria-hidden="true"><img class="item-thumb" '
                       f'src="/assets/story-{c["id"]}-thumb.png?v={v}" '
                       f'width="480" height="192" loading="lazy" '
                       f'decoding="async" alt=""></a>')
            demo = (' · <span class="badge">DEMO TRIGGER</span>'
                    if _cards.is_demo_trigger(c) else "")
            sec2 += f"""<div class="item">{fig}<div class="item-body">
<span class="kicker">{_ESC(c["topic"])}{demo}</span>
<h3><a href="/story/{c["id"]}">{_ESC(newsroom._finding(c))}</a></h3>
<p class="item-q">{_ESC(c["question"])}</p>
<div class="meta">{ago(c["generated_at"], now)}</div>
</div></div>"""

        for c in sel[3:8]:
            scope = ("US context" if c.get("stream") == "national"
                     and c.get("indicator") not in ("weather_anomaly", "ct_unemployment", "northeast_electricity")
                     else c["stream"])
            rail += f"""<div class="item"><div class="item-body">
<span class="kicker">{_ESC(c["topic"])} · {_ESC(scope)}{' · <span class="badge">DEMO TRIGGER</span>' if _cards.is_demo_trigger(c) else ""}</span>
<h3><a href="/story/{c["id"]}">{_ESC(newsroom._finding(c))}</a></h3>
<p class="item-q">{_ESC(c["question"])}</p>
<div class="meta">{ago(c["generated_at"], now)}</div>
</div></div>"""

    tiles = ""
    for i, t in enumerate(board.get("tiles", [])):
        pos = str(t.get("rank_label") or f'#{t["rank"]}')
        label = (f'{t["title"]}: Connecticut at {_ESC(str(t["value"]))} — '
                 f'{_ESC(pos)} of {t["n"]} peers')
        tiles += f"""<div class="tile">
<div class="tname">{_ESC(t["title"])}</div>
<div class="val">{_ESC(str(t["value"]))}</div>
{theme.viz(json.dumps(t["strip"], default=str), f"strip{i}", label=label)}
<span class="chip">{_ESC(pos)} of {_ESC(str(t["n"]))} peers · data {_ESC(str(t["date"]))}</span>
</div>"""

    # Trending only speaks when it has something to say: at least 3 votes
    # overall, a per-card score of its own. Until then, silence — a lone
    # badge on one card would advertise emptiness, not heat.
    _trend = board.get("trend") or []
    _votes = sum(t.get("votes", 0) for t in _trend)
    chip = '<span class="badge trend">trending</span> ' if _votes >= 3 else ""
    del chip  # trend badge stays available to story pages this cycle

    # The wire block: yesterday-and-today's vetted civic/CT headlines from
    # tracked newsrooms, filtered to keep signal over blotter/sports noise.
    from . import questions as _q2
    by_ind = {c.get("indicator"): c["id"] for c in cards if c.get("indicator")}
    _cat = _q2.load_catalog()
    _ind_kw = {i["id"]: i.get("keywords") or []
               for sec in ("stackup", "local", "national")
               for i in _cat.get(sec, [])}
    wire_rows: list[tuple] = []
    seen_titles: set[str] = set()
    for e in _q2.recent_wire(hours=30, limit=30):
        # Google News syndicates one story under five " - Outlet" titles;
        # exact-hash dedup catches none of them. Collapse on the first
        # clause with the publisher suffix stripped.
        key = re.split(r"\s+-\s+", e["title"])[0]
        key = re.sub(r"[^a-z0-9]+", " ", key.lower()).strip()[:60]
        if key in seen_titles:
            continue
        seen_titles.add(key)
        age = ("new to the desk" if e.get("undated") else
               "just now" if e["age_h"] < 1 else
               f"{int(e['age_h'])}h ago" if e["age_h"] < 48 else
               f"{int(e['age_h'] // 24)}d ago")
        ans = next((f' <a class="wireans" href="/story/{by_ind[i]}">'
                    f'related data</a>' for i in e.get("hits", [])
                    if i in by_ind
                    and _q2._strong_enough(_q2._keyword_hits(
                        e["title"], _ind_kw.get(i, [])))), "")
        if not _q2.wire_worthy(e, has_data=bool(ans)):
            continue
        wire_rows.append((bool(ans), e.get("stream") == "ct", age, e["title"],
                          f'<li><a href="{_ESC(e["url"])}" rel="noopener">'
                          f'{_ESC(e["title"])}</a>'
                          f'<span class="wiresrc">{_ESC(e["src"])} · {age}'
                          f'</span>{ans}</li>'))
    any_ans = any(r[0] for r in wire_rows)
    # The wire block earns its place by connecting news to our numbers.
    # An unmapped block is someone else's news ticker; suppressed whole.
    wire_items = ""
    if any_ans:
        rows = sorted(wire_rows, key=lambda r: (not r[0], not r[1]))[:8]
        # Keep an even count for the 2-column grid when we have 4+ items.
        if len(rows) >= 4 and len(rows) % 2 == 1:
            rows = rows[:-1]
        wire_items = "".join(r[4] for r in rows)
    wire_section = (f"""
<section class="wireblock"><div class="wrap">
<div class="sechead"><h2>On the wire</h2>
<p class="sechelp">Connecticut civic headlines the desk is watching today.</p>
</div>
<ul class="wirelist">{wire_items}</ul>
</div></section>""" if wire_items else "")

    _live = max((m.group(0) for c in cards
                 for m in re.finditer(r"\d{4}-\d{2}",
                                      str((c.get("answer_values") or {})
                                          .get("date", "")))), default="")
    _months = ("January", "February", "March", "April", "May", "June",
               "July", "August", "September", "October", "November",
               "December")
    _live_txt = (f"{_months[int(_live[5:7]) - 1]} {_live[:4]}"
                 if _live else "the latest release")
    latest = f"""<section class="latest" id="signals"><div class="wrap">
<h1 class="vh">Today\u2019s Connecticut data board</h1>
<div class="frontbar">
<p class="frontdek">Public data answers the questions Connecticut&rsquo;s news
cycle is already asking. Annual series show their latest year; live series run
through {_live_txt}.</p>
<p class="frontlinks"><a href="/towns">Find your town &rarr;</a> &middot;
<a href="/compare">Compare towns &rarr;</a> &middot;
<a href="/week">Weekly brief &rarr;</a></p>
</div>
<div class="latest-grid">
{lead}
<div class="sec2"><h2 class="sec2-head">More from Connecticut data</h2>{sec2}</div>
<aside class="rail"><h2 class="railhead">Latest from the desk</h2>{rail}<p class="allq"><a href="/archive">All published stories \u2192</a></p></aside>
</div></div></section>"""

    body = f"""{latest}
{wire_section}
<section><div class="wrap">
<div class="sechead"><h2>The Connecticut board</h2>
<p class="sechelp">Where we stand among our peers — refreshed with every data
vintage.</p></div>
<div class="tiles">{tiles}</div>
<p class="legend">Peer sets are the 50 states and Washington DC (plus Puerto
Rico where the source covers it); the count in each answer is that indicator's
own source. Charts plot every peer; rank 1 is the highest value, and chips say
“highest”, “lowest” or a plain-language superlative — never a bare number.
Each tile prints the vintage of its own dataset; older vintages are the honest
limit of annual surveys, not a lag in the pipeline.</p>
</div></section>

<div class="wrap"><img class="tailpiece" src="/assets/skyline-light.png"
width="2340" height="875" loading="lazy" alt="Hartford skyline: the Soldiers
and Sailors arch, the stone-arch bridge, the State Capitol with its gilded
dome, City Place and the downtown towers"></div>"""

    return theme.page(
        title="CT Signal — Connecticut Mill Rates, 169 Towns & Public Data Desk",
        desc="Connecticut's automated public data desk: FY2027 mill rates, "
             "property tax estimator, 2024 home sales, housing permits, and "
             "school spending across all 169 towns.",
        path="/", body=body,
        og_title="CT Signal — Connecticut's automated data desk",
        json_ld=theme.site_json_ld())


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
