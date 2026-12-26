from __future__ import annotations

import datetime as dt
import json
import re
import time

import requests
import yaml

from . import config


def load_catalog() -> dict:
    return yaml.safe_load(config.CATALOG_PATH.read_text())


def load_seeds(today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    data = yaml.safe_load(config.SEEDS_PATH.read_text())
    out = []
    for seed in data.get("seeds", []):
        seed_date = dt.date.fromisoformat(str(seed["date"]))
        if abs((seed_date - today).days) <= int(seed.get("days_window", 14)):
            out.append(seed)
    return out


# Headlines that match a keyword but are not a Connecticut signal. Keep
# this short and explicit; the keyword lists are the general fix.
_HEADLINE_BLOCKLIST = {
    "eedc3cff9a70",  # NYT: Juneau, Alaska housing preservation
}
_HEADLINE_BLOCKLIST_TITLES = (
    "Juneau Shows How Hard Tackling Affordability",
)


LEDGER_PATH = config.ROOT / "data" / "ledger.json"
LEDGER_TTL_DAYS = 90


def update_ledger(headlines: list[dict], catalog: dict) -> dict:
    """The inverted model, made concrete: every headline we ingest is kept,
    tagged with the indicators that could answer it. The wire is the primary
    stream; our datasets are the answering layer; and the ledger of what the
    cycle actually talked about is the desk's popularity metric — news-cycle
    salience, measured, not vibes, and never confused with reader votes."""
    from . import util
    now = dt.datetime.now(dt.timezone.utc)
    data = {"entries": {}}
    if LEDGER_PATH.exists():
        try:
            data = json.loads(LEDGER_PATH.read_text())
        except (ValueError, OSError):
            pass
    ent = data.setdefault("entries", {})
    pool = [(it["id"], it.get("keywords") or [])
            for sec in ("stackup", "local", "national")
            for it in catalog.get(sec, [])]
    for h in headlines:
        if h["id"] in ent:
            continue
        hits = [iid for iid, kws in pool if _keyword_hits(h["title"], kws)]
        ent[h["id"]] = {"ts": now.isoformat(timespec="seconds"),
                        "src": h.get("source", ""),
                        "title": h.get("title", "")[:140],
                        "url": (h.get("url") or "")[:300],
                        "pub": int(h.get("published_sort") or 0),
                        "stream": h.get("stream", "national"),
                        "hits": hits}
    hit_cutoff = (now - dt.timedelta(days=LEDGER_TTL_DAYS)
                  ).isoformat(timespec="seconds")
    no_hit_cutoff = (now - dt.timedelta(days=14)
                     ).isoformat(timespec="seconds")
    ent = {
        k: v for k, v in ent.items()
        if (v.get("hits") and v.get("ts", "") >= hit_cutoff)
        or (not v.get("hits") and v.get("ts", "") >= no_hit_cutoff)
    }
    data["entries"] = ent
    LEDGER_PATH.parent.mkdir(exist_ok=True)
    util.atomic_write_text(LEDGER_PATH, json.dumps(data))
    return data


def attention(days: int = 7) -> dict:
    """Roll the ledger into heat: per-indicator headline counts over a
    window. Deterministic; a card earns its 'the cycle asked' note from
    these counts alone."""
    if not LEDGER_PATH.exists():
        return {}
    try:
        ent = json.loads(LEDGER_PATH.read_text()).get("entries", {})
    except (ValueError, OSError):
        return {}
    cutoff = (dt.datetime.now(dt.timezone.utc)
              - dt.timedelta(days=days)).isoformat(timespec="seconds")
    seen: dict[str, dict] = {}
    total = 0
    for v in ent.values():
        if v.get("ts", "") < cutoff:
            continue
        total += 1
        for iid in v.get("hits", []):
            cell = seen.setdefault(iid, {"hits": 0, "last": ""})
            cell["hits"] += 1
            cell["last"] = max(cell["last"], v["ts"])
    return {"window_days": days, "headlines": total, "indicators": seen}


def reader_attention() -> list[dict]:
    """Reader votes and views, decayed by age. Deterministic from the
    committed interactions file; used as a tiebreaker when the desk has
    more questions than slots."""
    import datetime as _dt
    import math
    try:
        data = json.loads((config.ROOT / "data" / "interactions.json")
                          .read_text())
    except (OSError, ValueError):
        return []
    today = _dt.date.today()
    out = []
    for cid, days in (data or {}).items():
        if not isinstance(days, dict):
            continue
        score = votes = sees = 0
        for dk, e in days.items():
            try:
                age = (today - _dt.date.fromisoformat(dk)).days
            except ValueError:
                continue
            u, dn, s = e.get("u", 0), e.get("d", 0), e.get("s", 0)
            votes += u + dn
            sees += s
            score += (u * 2 - dn * 1.5 + min(s, 50) * 0.1) * math.exp(-age / 7)
        if votes or sees:
            out.append({"id": cid, "score": round(score, 2),
                        "votes": votes, "sees": sees})
    out.sort(key=lambda t: -t["score"])
    return out


def recent_wire(hours: int = 24, limit: int = 12) -> list[dict]:
    """The desk's memory of the last day of news, freshest first, for the
    board's wire block. Entries without a URL predate the field and are
    skipped rather than shown as dead links."""
    if not LEDGER_PATH.exists():
        return []
    try:
        ent = json.loads(LEDGER_PATH.read_text()).get("entries", {})
    except (ValueError, OSError):
        return []
    now = dt.datetime.now(dt.timezone.utc)
    cutoff = (now - dt.timedelta(hours=hours)).isoformat(timespec="seconds")
    out = []
    for v in ent.values():
        if v.get("ts", "") < cutoff or not v.get("url", "").startswith(
                ("http://", "https://")):
            continue
        clock = (v.get("pub")
                 and dt.datetime.fromtimestamp(v["pub"], dt.timezone.utc)
                 or dt.datetime.fromisoformat(v["ts"]))
        if clock > now:          # newsroom clock skew never means negative age
            clock = dt.datetime.fromisoformat(v["ts"])
        age_h = max((now - clock).total_seconds() / 3600, 0.0)
        # without a published date we only know "seen this cycle", not
        # "published this minute" — park such items behind dated ones
        # and mark the age as seen-time
        undated = not v.get("pub")
        out.append({**v, "age_h": age_h, "undated": undated})
    # Connecticut newsrooms first — it is a Connecticut board; national
    # fills toward the list limit rather than leading it.
    out.sort(key=lambda e: (e["stream"] != "ct", e["age_h"]))
    ct = out[:limit]
    if len(ct) < 8:
        rest = [e for e in out if e["stream"] != "ct"]
        ct = (ct + rest)[:limit]
    return ct


def _keyword_hits(title: str, keywords: list[str]) -> list[str]:
    lowered = title.lower()
    return [
        kw for kw in keywords
        if re.search(rf"\b{re.escape(kw)}\b", lowered)
    ]


WEAK_KEYWORDS = {"workforce", "labor market", "labor force", "hiring",
                 "labor supply", "heat", "quits", "resignation",
                 "town council", "storm", "forecast", "shooting", "crime"}

_WIRE_NOISE_RE = re.compile(
    r"\b("
    r"soccer|football|basketball|baseball|hockey|softball|lacrosse|"
    r"senior bowl|varsity|playoffs|quarterback|touchdown|uconn women|"
    r"sneaking into|sexually assault|arrested for|charged with|"
    r"accused of|stabbed|sentenced to|mugshot|obituary|marry under|"
    r"huppah|bondi beach|recipes?|black friday deals?|horoscope|celebrity|"
    r"devastating injuries|gofundme|endowment"
    r")\b",
    re.I,
)

# Non-CT single-city, single-state, or foreign-location stories must never
# attach as triggers to Connecticut cards unless Connecticut is also named.
_OFF_GEO_RE = re.compile(
    r"\b("
    r"chicago|bondi|australia|california|texas|florida|los angeles|"
    r"san francisco|seattle|houston|miami|atlanta|detroit|philadelphia|"
    r"boston|manhattan|brooklyn|new york city|nyc|london|paris|tokyo|"
    r"gaza|ukraine|israel|canada|mexico|harvard|stanford"
    r")\b",
    re.I,
)


def trigger_worthy(headline: dict, stream: str = "") -> bool:
    """Reject noisy or non-Connecticut single-location headlines before they
    can attach as triggers to a CT Signal card (applies to both heuristic and
    LLM proposals)."""
    title = str(headline.get("title") or "").strip()
    if not title:
        return False
    if headline.get("id") in _HEADLINE_BLOCKLIST:
        return False
    if any(t in title for t in _HEADLINE_BLOCKLIST_TITLES):
        return False
    if _WIRE_NOISE_RE.search(title):
        return False
    if headline.get("stream") == "ct" or re.search(r"\bconnecticut\b", title, re.I):
        return True
    if _OFF_GEO_RE.search(title):
        return False
    return True


def wire_worthy(entry: dict, *, has_data: bool = False) -> bool:
    """Editorial gate for the front-page 'On the wire' block: keep civic,
    economic, housing, weather, and policy headlines; exclude sports,
    individual crime blotter, and unrelated non-CT national fluff."""
    title = str(entry.get("title") or "").strip()
    if not title:
        return False
    if _WIRE_NOISE_RE.search(title):
        return False
    if entry.get("stream") == "ct":
        return True
    # National wire stories earn a front-page slot only when they genuinely
    # connect to a live CT Signal data card.
    return bool(has_data)


def _strong_enough(hits: list[str]) -> bool:
    """One generic phrase is a false friend: 'workforce' matched a civil-
    rights story, a newsroom's own hiring matched the hiring-rate card.
    A headline earns a receipt only when a topic-specific phrase hits, or
    two distinct phrases do."""
    strong = [h for h in hits if h not in WEAK_KEYWORDS]
    return len(strong) >= 1 or len(hits) >= 2


def _answerable(item: dict) -> bool:
    """Only indicators with a question and an answer template may be asked.
    A catalog entry can otherwise be 'row-verified' as a dataset and still
    have no answerer wired, which turns every matching headline into a skip
    line in the log — a half-built card that keeps promising itself."""
    return bool(item.get("question") and item.get("answer"))


def propose_from_catalog(
    headline: dict, catalog: dict, stream: str
) -> list[dict]:
    if not trigger_worthy(headline, stream):
        return []
    if headline.get("id") in _HEADLINE_BLOCKLIST:
        return []
    if any(t in str(headline.get("title") or "")
           for t in _HEADLINE_BLOCKLIST_TITLES):
        return []
    pool = catalog.get("stackup" if stream == "stackup" else "local", [])
    # national-series cards answer headlines from either stream. Their
    # questions can be Connecticut-specific (CT unemployment, CT weather),
    # so a CT headline must be able to raise them — otherwise only a
    # national wire story could ever open a CT question.
    extra = catalog.get("national", [])
    proposals = []
    for pstream, items in ((stream, pool), ("national", extra)):
        for item in items:
            if not _answerable(item):
                continue
            hits = _keyword_hits(headline["title"], item.get("keywords", []))
            if not _strong_enough(hits):
                continue
            proposals.append(
                {
                    "indicator_id": item["id"],
                    "stream": pstream,
                    "headline": headline,
                    "matched_keywords": hits,
                }
            )
    return proposals


def propose(headlines: list[dict], catalog: dict) -> list[dict]:
    proposals = []
    for headline in headlines:
        stream = "local" if headline["stream"] == "ct" else "stackup"
        proposals.extend(propose_from_catalog(headline, catalog, stream))
    for seed in load_seeds():
        hl = seed.get("headline") or {}
        title = hl.get("title") or f"[civic calendar] {seed['reason']}"
        proposals.append(
            {
                "indicator_id": seed.get("indicator"),
                "stream": seed["stream"],
                "headline": {
                    "id": f"seed-{seed['date']}",
                    "title": title,
                    "url": hl.get("url", ""),
                    "source": hl.get("source", "civic calendar"),
                    "published": seed["date"],
                    "published_sort": 0,
                },
                "question_override": seed.get("question"),
                "matched_keywords": ["calendar"],
            }
        )
    return proposals


def _catalog_brief(catalog: dict) -> list[dict]:
    items = []
    for section in ("stackup", "local", "national"):
        for item in catalog.get(section, []):
            if not _answerable(item):
                continue
            items.append({
                "id": item["id"],
                "title": item.get("title") or item.get("question", item["id"]),
                "topic": item["topic"],
            })
    return items


def validate_proposals(proposals: list[dict], catalog: dict) -> list[dict]:
    known = {i["id"] for s in ("stackup", "local", "national")
             for i in catalog.get(s, []) if _answerable(i)}
    return [p for p in proposals if p.get("indicator_id") in known]


def _llm_json(prompt: str) -> list[dict]:
    errors = []
    for model in config.GEMINI_MODELS:
        body = None
        for _ in range(2):
            try:
                resp = requests.post(
                    config.gemini_endpoint(model),
                    headers={"x-goog-api-key": config.GEMINI_API_KEY,
                             "Content-Type": "application/json"},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0,
                                             "maxOutputTokens": 512,
                                             "responseMimeType": "application/json"},
                    },
                    timeout=45,
                )
            except requests.RequestException as exc:
                errors.append(f"{model}: {exc}")
                continue
            if resp.status_code in (429, 500, 502, 503):
                errors.append(f"{model}: HTTP {resp.status_code}")
                time.sleep(4)
                continue
            resp.raise_for_status()
            body = resp.json()
            break
        if body is None:
            continue
        parts = body.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts).strip()
        start, end = text.find("["), text.rfind("]")
        if start == -1 or end <= start:
            errors.append(f"{model}: empty response")
            continue
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            errors.append(f"{model}: bad json ({exc})")
    raise RuntimeError("Gemini unavailable: " + "; ".join(errors[:4]))


def _llm_headlines(headlines: list[dict], limit: int = 60) -> list[dict]:
    """Round-robin across feeds so one prolific wire does not crowd the
    model's window. The old first-24 slice was usually two or three feeds."""
    by_source: dict[str, list[dict]] = {}
    for h in headlines:
        by_source.setdefault(str(h.get("source") or "unknown"), []).append(h)
    out: list[dict] = []
    idx = 0
    while len(out) < limit:
        added = False
        for src in sorted(by_source):
            if idx < len(by_source[src]):
                out.append(by_source[src][idx])
                added = True
                if len(out) >= limit:
                    break
        if not added:
            break
        idx += 1
    return out


def propose_with_llm(headlines: list[dict], catalog: dict) -> list[dict]:
    if not config.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY not set")
    brief = _catalog_brief(catalog)
    payload_headlines = [
        {"hid": h["id"], "title": h["title"],
         "source": h.get("source", ""), "published": h.get("published", "")}
        for h in _llm_headlines(headlines)
    ]
    prompt = (
        "You generate questions for CT Signal: a system that answers "
        "news-triggered questions about Connecticut from official data. "
        "The CATALOG is a closed set of answerable indicators. "
        "Return ONLY a JSON array like [{\"indicator_id\":\"...\",\"headline_id\":\"...\"}]. "
        "Include a pair only if the headline is genuinely about that "
        "indicator as a population-level trend (not one house, person, or "
        "case study); skip stories centered on another single city, university, "
        "or foreign country (e.g., Chicago, Harvard, Australia) unless "
        "Connecticut or a US-wide trend is the actual subject; precision over "
        "recall; max 3 pairs per headline. "
        f"\nCATALOG: {json.dumps(brief)}\nHEADLINES: {json.dumps(payload_headlines)}"
    )
    pairs = _llm_json(prompt)
    stackup_ids = {i["id"] for i in catalog.get("stackup", [])}
    local_ids = {i["id"] for i in catalog.get("local", [])}
    national_ids = {i["id"] for i in catalog.get("national", [])}
    by_hid = {h["id"]: h for h in headlines}
    proposals = []
    for pair in pairs:
        iid, hid = pair.get("indicator_id"), pair.get("headline_id")
        headline = by_hid.get(hid)
        if not headline:
            continue
        if iid in stackup_ids:
            stream = "stackup"
        elif iid in local_ids:
            stream = "local"
        elif iid in national_ids:
            stream = "national"
        else:
            continue
        if not trigger_worthy(headline, stream):
            continue
        proposals.append({
            "indicator_id": iid,
            "stream": stream,
            "headline": headline,
            "matched_keywords": ["llm"],
        })
    return validate_proposals(proposals, catalog)
