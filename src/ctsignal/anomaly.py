"""Outlier checks for refreshed cards.

A single surprising fetch is held in data/anomaly_pending.json until a
second probe returns the same kind of outlier. This keeps a flaky upstream
reading from publishing as a new record; a real jump clears on the next
probe. Rank moves of 3+ places and 5-year extremes are included because
they are the two ways a state comparison can look wrong without the value
itself moving much.
"""
from __future__ import annotations

import json
import statistics

from . import config

PENDING_PATH = config.ROOT / "data" / "anomaly_pending.json"


def _load() -> dict:
    try:
        return json.loads(PENDING_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(json.dumps(data, indent=2, sort_keys=True))


def pending() -> dict:
    return _load()


def hold(card_id: str, flag: dict) -> None:
    data = _load()
    data[card_id] = flag
    _save(data)


def clear(card_id: str) -> None:
    data = _load()
    if card_id in data:
        del data[card_id]
        _save(data)


def confirmed(card_id: str, flag: dict) -> bool:
    prev = _load().get(card_id)
    if not prev or prev.get("kind") != flag.get("kind"):
        return False
    try:
        return abs(float(prev.get("value", 0))
                   - float(flag.get("value", 0))) <= 0.01
    except (TypeError, ValueError):
        return False


def detect(card: dict, old_card: dict | None = None) -> dict | None:
    """Return an anomaly description, or None when the new card is ordinary."""
    indicator = str(card.get("indicator") or "")
    av = card.get("answer_values") or {}
    if indicator == "weather_anomaly":
        try:
            val = float(av.get("value"))
        except (TypeError, ValueError):
            val = None
        if val is not None and abs(val) >= 5:
            return {"kind": "weather", "value": val,
                    "detail": f"30-day anomaly {val:+.1f}°F"}
    if old_card:
        old_rank = (old_card.get("answer_values") or {}).get("rank")
        new_rank = av.get("rank")
        if old_rank is not None and new_rank is not None:
            try:
                if abs(int(new_rank) - int(old_rank)) >= 3:
                    return {"kind": "rank", "value": int(new_rank),
                            "detail": f"rank moved {old_rank} -> {new_rank}"}
            except (TypeError, ValueError):
                pass
    from .angles import _trend_values
    vals = _trend_values(card)
    if len(vals) >= 12:
        latest = vals[-1]
        window = vals[-60:]
        med = statistics.median(window)
        mad = statistics.median([abs(v - med) for v in window])
        if mad > 0 and abs(latest - med) > 2.5 * mad:
            return {"kind": "trend", "value": latest,
                    "detail": (f"latest {latest} vs median {med:.2f}, "
                               f"MAD {mad:.2f}")}
        prior = window[:-1]
        if prior and (latest > max(prior) or latest < min(prior)):
            return {"kind": "extreme", "value": latest,
                    "detail": f"new 5-year extreme {latest}"}
    return None
