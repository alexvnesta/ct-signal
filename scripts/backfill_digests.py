"""Backfill tracked weekly issue sidecars from the committed archive.

Used once to recover W49-W51, which were rendered to /week but never had a
tracked JSON sidecar, so /week's index omitted them. Selection mirrors
scripts/make_digest.py: latest card per indicator as of the week's Sunday,
Connecticut/local first, then freshness and digest priority.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ctsignal import cards as _cards, questions  # noqa: E402

PRIORITY = {
    "housing_permits": 0, "mill_rates": 1, "home_sales_price": 2,
    "unemployment": 3, "school_spending_per_pupil": 4,
    "grand_list_growth": 5, "northeast_electricity": 6,
}


def _load_archive() -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for p in (ROOT / "archive").glob("*/*.json"):
        try:
            c = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        cid = c.get("id")
        if not cid:
            continue
        prev = latest.get(cid)
        if prev is None or str(c.get("generated_at") or "") > str(prev.get("generated_at") or ""):
            latest[cid] = c
    return latest


def _week_end(issue: str) -> dt.date:
    year, week = issue.split("-W")
    return dt.date.fromisocalendar(int(year), int(week), 7)


def _fresh(c: dict) -> float:
    ts = max(c.get("revalidated_at") or "", c.get("generated_at") or "")
    try:
        return dt.datetime.fromisoformat(ts).timestamp()
    except ValueError:
        return 0.0


def _rank_key(c: dict):
    src = str((c.get("headline") or {}).get("source", "")).lower()
    is_demo = "fixture" in src
    is_ct = (c.get("stream") in ("local", "stackup")
             or c.get("indicator") in ("weather_anomaly", "ct_unemployment", "northeast_electricity"))
    prio = PRIORITY.get(str(c.get("indicator") or ""), 20)
    return (1 if is_demo else 0, 0 if is_ct else 1, -_fresh(c), prio)


def _lead(card: dict) -> str:
    if card.get("indicator") == "housing_permits" and card.get("towns"):
        top = card["towns"][0]
        av = card.get("answer_values") or {}
        total = int(av.get("state") or 0)
        if total > 0:
            return (f"{top['town']} permitted {top['value'] / total * 100:.1f}% of "
                    f"Connecticut's new housing in {av.get('date', '2025')}")
    return card["answer_text"].split(" — ")[0].split(". ")[0]


def _issue_for(issue: str, archive: dict[str, dict], catalog: dict,
               prev_lead: str | None) -> dict | None:
    end = _week_end(issue)
    start = end - dt.timedelta(days=6)
    # Latest card per indicator as of the week's Sunday, within the week
    # or the prior week (a data refresh can land a day or two late).
    by_ind: dict[str, dict] = {}
    for c in archive.values():
        g = str(c.get("generated_at") or "")[:10]
        if not g:
            continue
        gd = dt.date.fromisoformat(g)
        if gd > end or gd < start - dt.timedelta(days=7):
            continue
        ind = str(c.get("indicator") or "")
        if not ind:
            continue
        prev = by_ind.get(ind)
        if prev is None or _fresh(c) > _fresh(prev):
            by_ind[ind] = c
    candidates = [c for c in by_ind.values() if c["id"] != prev_lead]
    if not candidates:
        return None
    ordered = sorted(candidates, key=_rank_key)
    lead_card = ordered[0]
    lead = re.sub(r"\s+over the \d+ days ending \d{4}-\d{2}-\d{2}", "",
                  _lead(lead_card)).strip()
    titles = {i["id"]: (i.get("title") or i.get("question") or i["id"])
              for sec in ("stackup", "local", "national")
              for i in catalog.get(sec, [])}
    tiles = []
    for c in ordered:
        if c.get("stream") != "stackup":
            continue
        av = c.get("answer_values") or {}
        if "rank" not in av or "n" not in av:
            continue
        ind = next((i for sec in ("stackup", "local", "national")
                    for i in catalog.get(sec, []) if i["id"] == c.get("indicator")), None)
        if not ind:
            continue
        tiles.append({
            "title": titles.get(ind["id"], ind["id"]),
            "value": _cards.display(ind, av.get("value")),
            "rank_label": av.get("rank_word") or str(av.get("rank")),
            "n": av.get("n"),
            "date": av.get("date", ""),
        })
        if len(tiles) >= 6:
            break
    return {
        "issue": issue,
        "subject": f"CT Signal: {lead}",
        "generated_at": max(str(c.get("generated_at") or "") for c in ordered),
        "reconstructed": True,
        "tiles": tiles,
        "stories": [
            {"id": c["id"], "topic": c.get("topic", ""),
             "stream": c.get("stream", ""), "question": c["question"],
             "answer_text": c["answer_text"],
             "date": str((c.get("answer_values") or {}).get("date") or "")}
            for c in ordered[:6]
        ],
    }


def main() -> None:
    catalog = questions.load_catalog()
    archive = _load_archive()
    out = ROOT / "data" / "digests"
    out.mkdir(parents=True, exist_ok=True)
    prev_lead = None
    prev_path = ROOT / "output" / "digest" / "2026-W48.json"
    if prev_path.exists():
        prev_lead = (json.loads(prev_path.read_text()).get("stories") or [{}])[0].get("id")
    for issue in ("2026-W49", "2026-W50", "2026-W51"):
        data = _issue_for(issue, archive, catalog, prev_lead)
        if not data:
            print("no cards for", issue)
            continue
        (out / f"{issue}.json").write_text(json.dumps(data, indent=2))
        prev_lead = (data.get("stories") or [{}])[0].get("id")
        print(issue, "->", data["subject"], "|", len(data["stories"]), "stories")


if __name__ == "__main__":
    main()
