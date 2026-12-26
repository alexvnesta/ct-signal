"""Sourced release calendar: what the desk expects next and where that date
came from. Dates live in data/release_calendar.yaml, not in prose templates."""
from __future__ import annotations

import datetime as dt
import yaml

from . import config

CALENDAR_PATH = config.ROOT / "data" / "release_calendar.yaml"


def _load() -> dict:
    try:
        data = yaml.safe_load(CALENDAR_PATH.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data.get("releases") or {}


def all_releases() -> dict:
    return _load()


def entry(card: dict) -> dict:
    return _load().get(str(card.get("indicator") or "")) or {}


def watch(card: dict) -> str:
    return str(entry(card).get("text") or "").strip()


def source(card: dict) -> str:
    return str(entry(card).get("source") or "").strip()


def next_date(card: dict) -> str:
    return str(entry(card).get("next") or "").strip()


def stale(card: dict, today: dt.date | None = None) -> bool:
    """True when the calendar's next date has passed and needs a new probe."""
    raw = next_date(card)
    if not raw:
        return False
    today = today or dt.date.today()
    try:
        if len(raw) == 10:
            return dt.date.fromisoformat(raw) < today
        if len(raw) == 7:
            return dt.date.fromisoformat(raw + "-01") < today
        if len(raw) == 4:
            return dt.date(int(raw), 12, 31) < today
    except ValueError:
        return False
    return False
