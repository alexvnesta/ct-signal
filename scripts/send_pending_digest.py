"""Send the Sunday-filed digest draft on Monday, idempotently.

This is the fallback for GitHub's unreliable schedule: the pulse workflow runs
this after publishing, so a missed 12:03 UTC digest trigger does not leave the
weekly email stranded. It only acts on Monday after 12:00 UTC, only for the
week that just ended, and only when the draft has zero deliveries.
"""
import datetime as dt
import json
import os
import time
import urllib.error
import urllib.request

BASE = "https://api.buttondown.com/v1"


def week_needle(now: dt.datetime) -> str | None:
    """The issue line for yesterday's ISO week, or None outside the send window."""
    if now.weekday() != 0 or now.hour < 12:
        return None
    week = (now.date() - dt.timedelta(days=1)).isocalendar()
    return f"Issue {week.year}-W{week.week:02d}"


def _get(path: str) -> dict:
    key = os.environ["BUTTONDOWN_KEY"]
    req = urllib.request.Request(
        BASE + path, headers={"Authorization": f"Token {key}"})
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.loads(r.read())


def _post(path: str, payload: dict) -> int:
    key = os.environ["BUTTONDOWN_KEY"]
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Authorization": f"Token {key}",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status


def _active_subscribers() -> list[str]:
    d = _get("/subscribers?status=active")
    rows = d.get("results") or d.get("data") or []
    return [e["id"] for e in rows if e.get("id")]


def _deliveries(did: str) -> int:
    try:
        return int(_get(f"/emails/{did}/analytics").get("deliveries") or 0)
    except urllib.error.HTTPError:
        return 0


def main() -> None:
    now = dt.datetime.now(dt.timezone.utc)
    needle = week_needle(now)
    if needle is None:
        print("digest fallback: outside Monday-after-noon window; skip")
        return
    d = _get("/emails?status=draft")
    rows = d.get("results") or d.get("data") or []
    mine = [e for e in rows
            if needle in str(e.get("body") or "") and e.get("id")]
    if not mine:
        print("digest fallback: no draft for", needle)
        return
    did = max(mine, key=lambda e: str(e["id"]))["id"]
    before = _deliveries(did)
    if before > 0:
        print("digest fallback: already sent", did, "deliveries", before)
        return
    subs = _active_subscribers()
    if not subs:
        print("digest fallback: no active subscribers")
        raise SystemExit(1)
    status = _post(f"/emails/{did}/send-draft", {"subscribers": subs})
    print("digest fallback: send requested", did, "HTTP", status,
          "subscribers", subs)
    after = before
    for _ in range(18):
        time.sleep(5)
        after = _deliveries(did)
        if after > before:
            break
    if after <= before:
        print("digest fallback: no delivery increase", did,
              "before", before, "after", after)
        raise SystemExit(1)
    print("digest fallback: delivered", did, "deliveries", after,
          "(+" + str(after - before) + ")")


if __name__ == "__main__":
    main()
