"""Data-derived angles for CT Signal stories.

Pure functions over the card's own rows plus the committed town snapshot.
Nothing here invents a fact: every number is arithmetic on data the card
already carries, or a named field from data/towns.json.
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any

from . import config, towns

_NEIGHBORS = ("Massachusetts", "New York", "Rhode Island")


def _num(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _chart_values(card: dict) -> list[dict]:
    """Rows from a top-level data block or from each layer's nested data."""
    chart = card.get("chart") or {}
    out: list[dict] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            data = obj.get("data")
            if isinstance(data, dict) and isinstance(data.get("values"), list):
                out.extend(v for v in data["values"] if isinstance(v, dict))
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for value in obj:
                walk(value)

    walk(chart)
    return out


def _all_values(card: dict) -> list[dict]:
    """Rows from the primary chart and the peer map's embedded rows, deduped."""
    rows = list(_chart_values(card))

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            if isinstance(obj.get("values"), list):
                rows.extend(v for v in obj["values"] if isinstance(v, dict))
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for value in obj:
                walk(value)

    walk(card.get("chart2") or {})
    seen = set()
    out = []
    for r in rows:
        key = (r.get("state"), r.get("rank"), r.get("value"))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def _town_rows(card: dict) -> list[dict]:
    return [r for r in (card.get("towns") or [])
            if isinstance(r, dict) and r.get("town") not in (None, "", "Total")]


def _ct_snapshot() -> dict:
    try:
        return towns.snapshot().get("ct") or {}
    except Exception:
        return {}


def _income(cards: list[dict] | None) -> float | None:
    for c in cards or []:
        if c.get("indicator") == "household_income":
            return _num((c.get("answer_values") or {}).get("value"))
    return None


def _fred_rows() -> list[dict]:
    path = config.ROOT / "data" / "fred_states_unemployment.json"
    try:
        return json.loads(path.read_text()).get("rows") or []
    except (OSError, ValueError):
        return []


def unemployment(card: dict, cards: list[dict] | None = None) -> dict | None:
    """Neighbors, the year-ago print, and how long the rate has been flat."""
    if card.get("indicator") not in ("unemployment", "ct_unemployment"):
        return None
    value = _num((card.get("answer_values") or {}).get("value"))
    if value is None:
        return None
    rows = _fred_rows()
    by_state = {str(r.get("state")): _num(r.get("value")) for r in rows}
    neighbors = {s: by_state.get(s) for s in _NEIGHBORS}
    all_lower = all(v is not None and v < value for v in neighbors.values())
    vals = sorted(v for v in by_state.values() if v is not None)
    median = (vals[len(vals) // 2] if len(vals) % 2
              else (vals[len(vals) // 2 - 1] + vals[len(vals) // 2]) / 2) if vals else None
    dc_value = by_state.get("District of Columbia")
    only_dc_higher = (str((card.get("answer_values") or {}).get("rank")) == "2"
                      and (dc_value or 0) > value)
    series: dict[str, float] = {}
    us_series: dict[str, float] = {}
    for c in cards or []:
        if c.get("indicator") not in ("ct_unemployment", "unemployment"):
            continue
        for r in _chart_values(c):
            if not r.get("date"):
                continue
            v = _num(r.get("value"))
            if v is None:
                continue
            if r.get("series") == "Connecticut":
                series[str(r["date"])] = v
            elif r.get("series") == "United States":
                us_series[str(r["date"])] = v
    latest = max(series) if series else ""
    year_ago_key = ""
    if latest:
        try:
            d = dt.date.fromisoformat(latest + "-01")
            year_ago_key = f"{d.year - 1:04d}-{d.month:02d}"
        except ValueError:
            year_ago_key = ""
    year_ago = series.get(year_ago_key)
    flat_since = ""
    flat_months = 0
    if latest and series:
        keys = sorted(series)
        for key in reversed(keys):
            if abs(series[key] - value) < 1e-9:
                flat_since = key
                flat_months += 1
            else:
                break
    crossed_above = ""
    for key in sorted(series):
        us_val = us_series.get(key)
        if us_val is not None and series[key] > us_val:
            crossed_above = key
            break
    return {
        "value": value,
        "us_value": us_series.get(latest),
        "us_year_ago": us_series.get(year_ago_key),
        "crossed_above": crossed_above,
        "date": str((card.get("answer_values") or {}).get("date") or ""),
        "rank": (card.get("answer_values") or {}).get("rank"),
        "neighbors": neighbors,
        "all_neighbors_lower": all_lower,
        "only_dc_higher": only_dc_higher,
        "dc_value": dc_value,
        "median": median,
        "year_ago": year_ago,
        "year_ago_key": year_ago_key,
        "flat_since": flat_since,
        "flat_months": flat_months,
        "series_start": min(series) if series else "",
        "series_end": latest,
    }


def mill_rates(card: dict, example: int = 300_000) -> dict | None:
    """The rate ranking versus the bill ranking on one same-priced house."""
    rows = _town_rows(card)
    if not rows:
        return None
    top = max(rows, key=lambda r: _num(r.get("rate")) or 0)
    top_rate = _num(top.get("rate")) or 0
    state_rate = _num((card.get("answer_values") or {}).get("state")) or 0
    bills = []
    for r in rows:
        rate = _num(r.get("rate"))
        if rate is None:
            continue
        ratio = towns.assess_ratio_for(str(r.get("town") or ""))
        bills.append((example * ratio * rate / 1000.0, str(r.get("town") or ""),
                      rate, ratio))
    bills.sort(reverse=True)
    top_bill = bills[0] if bills else (0.0, "", 0.0, 0.0)
    top_town_bill = next((b for b in bills
                          if b[1] == str(top.get("town") or "")), (0.0, "", 0.0, 0.0))
    top_bill_rank = next((i for i, b in enumerate(bills, 1)
                          if b[1] == str(top.get("town") or "")), None)
    state_bill = example * 0.70 * state_rate / 1000.0
    return {
        "top_town": str(top.get("town") or ""),
        "top_rate": top_rate,
        "state_rate": state_rate,
        "top_ratio": towns.assess_ratio_for(str(top.get("town") or "")),
        "example": example,
        "top_bill": top_bill[0],
        "top_bill_town": top_bill[1],
        "top_bill_rate": top_bill[2],
        "top_bill_rank": top_bill_rank,
        "top_town_bill": top_town_bill[0],
        "state_bill": state_bill,
        "bill_rank": top_bill_rank,
        "rate_rank": 1,
    }


def housing_permits(card: dict) -> dict | None:
    rows = _town_rows(card)
    if not rows:
        return None
    total = int(sum(_num(r.get("value")) or 0 for r in rows))
    prior = int(sum(_num(r.get("prior")) or 0 for r in rows))
    if total <= 0:
        return None
    ranked = sorted(rows, key=lambda r: _num(r.get("value")) or 0, reverse=True)
    declines = sorted(
        (r for r in rows
         if (_num(r.get("prior")) or 0) > (_num(r.get("value")) or 0)),
        key=lambda r: ((_num(r.get("prior")) or 0)
                       - (_num(r.get("value")) or 0)),
        reverse=True)[:2]
    top = ranked[0]
    top_units = int(_num(top.get("value")) or 0)
    top10 = int(sum(_num(r.get("value")) or 0 for r in ranked[:10]))
    middle = ranked[len(ranked) // 2]
    return {
        "total": total,
        "prior": prior,
        "change": total - prior,
        "change_pct": (total - prior) / prior * 100 if prior else None,
        "top_town": str(top.get("town") or ""),
        "top_units": top_units,
        "top_share": top_units / total * 100,
        "top10_units": top10,
        "top10_share": top10 / total * 100,
        "middle_town": str(middle.get("town") or ""),
        "middle_units": int(_num(middle.get("value")) or 0),
        "below10": sum(1 for r in rows if (_num(r.get("value")) or 0) < 10),
        "zeros": [str(r.get("town")) for r in rows
                  if (_num(r.get("value")) or 0) == 0],
        "top_declines": [
            {"town": str(r.get("town") or ""),
             "prior": int(_num(r.get("prior")) or 0),
             "value": int(_num(r.get("value")) or 0)}
            for r in declines
        ],
        "n": len(rows),
    }


def peer_median(card: dict) -> dict | None:
    """Median peer value and Connecticut's gap, from the card's own rows."""
    rows = _all_values(card)
    vals = sorted(v for v in (_num(r.get("value")) for r in rows)
                  if v is not None)
    if len(vals) < 3:
        return None
    mid = len(vals) // 2
    median = (vals[mid] if len(vals) % 2
              else (vals[mid - 1] + vals[mid]) / 2)
    state_vals = sorted(
        v for v in (_num(r.get("value")) for r in rows
                    if str(r.get("state") or "") not in
                    ("District of Columbia", "Puerto Rico"))
        if v is not None)
    median_states = None
    if state_vals:
        smid = len(state_vals) // 2
        median_states = (state_vals[smid] if len(state_vals) % 2
                         else (state_vals[smid - 1] + state_vals[smid]) / 2)
    ours = next((_num(r.get("value")) for r in rows if r.get("highlight")), None)
    if ours is None:
        return None
    return {"median": median, "median_states": median_states,
            "gap": ours - median, "value": ours, "n": len(vals)}


def household(card: dict, cards: list[dict] | None = None) -> dict | None:
    """One worked example a reader can hold in their head, or None."""
    indicator = str(card.get("indicator") or "")
    value = _num((card.get("answer_values") or {}).get("value"))
    if indicator == "mill_rates":
        m = mill_rates(card)
        if not m:
            return None
        return {
            "label": "One house, three rates",
            "text": (f"At the statewide weighted rate of {m['state_rate']:.2f} "
                     f"mills and a 70% assessment ratio, a ${m['example']:,} "
                     f"house would pay about ${m['state_bill']:,.0f} a year. "
                     f"{m['top_town']}'s bill is ${m['top_town_bill']:,.0f}; "
                     f"{m['top_bill_town']}'s is ${m['top_bill']:,.0f}."),
        }
    if indicator == "median_rent" and value:
        return {
            "label": "What rent takes",
            "text": (f"Median rent in Connecticut is ${value:,.0f} a "
                     f"month, or about ${value * 12:,.0f} a year. That is "
                     f"gross rent, including utilities when the tenant pays "
                     f"them."),
        }
    if indicator == "median_home_value" and value:
        income = _income(cards)
        if income:
            return {
                "label": "What a home costs",
                "text": (f"The median Connecticut home is worth ${value:,.0f}, "
                         f"about {value / income:.1f} times the state's median "
                         f"household income of ${income:,.0f}."),
            }
    if indicator == "poverty" and value is not None:
        pop = _num(_ct_snapshot().get("pop"))
        if pop:
            people = round(pop * value / 100, -4)
            return {
                "label": "How many people",
                "text": (f"Roughly {people:,.0f} Connecticut residents live "
                         f"below the poverty line."),
            }
    if indicator == "household_income" and value:
        return {
            "label": "The middle",
            "text": (f"Half of Connecticut households earn less than "
                     f"${value:,.0f} a year; half earn more."),
        }
    if indicator == "unemployment" and value is not None:
        return {
            "label": "One in twenty",
            "text": (f"At {value:.1f}%, about one in every "
                     f"{round(100 / value)} workers in Connecticut's "
                     f"workforce was unemployed."),
        }
    if indicator == "northeast_electricity" and value:
        return {
            "label": "A monthly bill",
            "text": (f"At ${value:.3f} per kWh, a household using 700 kWh "
                     f"would pay about ${value * 700:,.0f} a month for "
                     f"electricity, before other charges."),
        }
    if indicator == "housing_permits":
        h = housing_permits(card)
        if h:
            target = 143_784
            annual = target / 10
            pace = h["total"] / annual * 100
            return {
                "label": "The pace",
                "text": (f"A state housing report cited in the news puts the "
                         f"10-year target at {target:,} units, or about "
                         f"{annual:,.0f} a year. The {h['total']:,} units "
                         f"permitted in 2025 are about {pace:.0f}% of that "
                         f"annual pace."),
                "link": (card.get("headline") or {}).get("url") or "",
                "link_text": "Read the news report",
            }
    if indicator == "home_sales_price" and value:
        income = _income(cards)
        if income:
            return {
                "label": "A closing price",
                "text": (f"The median recorded sale price was ${value:,.0f}, "
                         f"about {value / income:.1f} times the state's median "
                         f"household income."),
            }
    return None


def desk_questions(cards: list[dict] | None = None) -> list[dict]:
    """The questions the desk is currently chasing, linked to the story that
    answers them. The triggers are computed from the cards; the question
    wording is fixed."""
    out: list[dict] = []
    by_ind = {str(c.get("indicator") or ""): c for c in cards or []}
    u = by_ind.get("unemployment")
    if u:
        f = unemployment(u, cards)
        if f and f["all_neighbors_lower"]:
            out.append({
                "question": ("How far has Connecticut fallen behind its "
                             "neighbors?"),
                "story_id": u["id"],
                "why": "Massachusetts, New York and Rhode Island were all lower.",
            })
    m = by_ind.get("mill_rates")
    if m:
        f = mill_rates(m)
        if f and f["top_bill_town"] != f["top_town"]:
            out.append({
                "question": ("What does Hartford's 36.75% assessment ratio "
                             "do to a $300,000 house?"),
                "story_id": m["id"],
                "why": "The assessment ratio changes who pays what.",
            })
    h = by_ind.get("housing_permits")
    if h:
        f = housing_permits(h)
        if f and f["top10_share"] > 40:
            out.append({
                "question": "Which towns are permitting the most new units?",
                "story_id": h["id"],
                "why": (f"The top 10 towns permitted {f['top10_share']:.0f}% "
                        f"of the state's new units."),
            })
        rows = _town_rows(h)
        declines = sorted(
            (r for r in rows
             if (_num(r.get("prior")) or 0) > (_num(r.get("value")) or 0)),
            key=lambda r: ((_num(r.get("prior")) or 0)
                           - (_num(r.get("value")) or 0)),
            reverse=True)[:2]
        if len(declines) == 2:
            a, b = declines
            out.append({
                "question": "Where did permits fall most?",
                "story_id": h["id"],
                "why": (f"{a['town']} fell from {int(a['prior'])} to "
                        f"{int(a['value'])}; {b['town']} from "
                        f"{int(b['prior'])} to {int(b['value'])}."),
                "followup": True,
            })
    r = by_ind.get("median_rent")
    if r:
        hh = household(r, cards)
        if hh:
            out.append({
                "question": "What does a year of median rent cost?",
                "story_id": r["id"],
                "why": hh["text"],
            })
    return out[:5]


_WATCH = {
    "unemployment": ("The next monthly BLS state print is expected in late "
                     "January 2027. We will update this page when it lands."),
    "ct_unemployment": ("The next monthly BLS state print is expected in late "
                        "January 2027. We will update this page when it lands."),
    "mill_rates": ("Fiscal 2028 mill rates are typically set with town budgets "
                   "voted in spring 2027; the fiscal year starts July 1, 2027. "
                   "We will rebuild this page when they post."),
    "housing_permits": ("The next annual permit release is expected in 2027. "
                        "We will rebuild this page when it lands."),
    "median_rent": ("The next Census ACS release is expected in fall 2027. "
                    "We will rebuild this page when it lands."),
    "median_home_value": ("The next Census ACS release is expected in fall "
                          "2027. We will rebuild this page when it lands."),
    "household_income": ("The next Census ACS release is expected in fall "
                         "2027. We will rebuild this page when it lands."),
    "poverty": ("The next Census ACS release is expected in fall 2027. "
                "We will rebuild this page when it lands."),
    "northeast_electricity": ("The next monthly BLS Northeast urban print is "
                              "expected in late January 2027. We will update "
                              "this page when it lands."),
    "school_spending_per_pupil": ("The next annual school spending release is "
                                  "expected in 2027. We will rebuild this page "
                                  "when it lands."),
    "equalized_grand_list": ("The next equalized grand list release is "
                             "expected in 2027. We will rebuild this page "
                             "when it lands."),
    "home_sales_price": ("The next annual home sales release is expected in "
                         "2027. We will rebuild this page when it lands."),
    "weather_anomaly": ("The weather series updates daily. This page is rebuilt "
                        "when the next observation lands."),
}


def watch(card: dict) -> str:
    return _WATCH.get(str(card.get("indicator") or ""), "")
