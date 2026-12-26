"""Due-job gates. Cron is best-effort; ask whether a job is due instead."""
from __future__ import annotations

import datetime as dt
import json

from . import config

PATH = config.ROOT / "data" / "cadence.json"

# Hours between probes. Feeds and page rebuilds run every cycle; these are
# the upstream fetches that cost quota or can flap.
INTERVAL_HOURS = {
    "fred": 6,
    "socrata": 24,
    "acs": 168,
    "weather": 24,
    "digest": 168,
    "monthly_review": 720,
}


def _load() -> dict:
    try:
        return json.loads(PATH.read_text())
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, indent=2, sort_keys=True))


def due(job: str, now: dt.datetime | None = None) -> bool:
    now = now or dt.datetime.now(dt.timezone.utc)
    hours = INTERVAL_HOURS.get(job)
    if hours is None:
        return True
    last = _load().get(job)
    if not last:
        return True
    try:
        last_dt = dt.datetime.fromisoformat(last)
    except ValueError:
        return True
    return (now - last_dt).total_seconds() >= hours * 3600


def mark(job: str, now: dt.datetime | None = None) -> None:
    now = now or dt.datetime.now(dt.timezone.utc)
    data = _load()
    data[job] = now.isoformat(timespec="seconds")
    _save(data)


def due_jobs(now: dt.datetime | None = None) -> list[str]:
    return [job for job in INTERVAL_HOURS if due(job, now)]
