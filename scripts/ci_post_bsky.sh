#!/usr/bin/env bash
# Post newly published cards to Bluesky. Silent no-op until both secrets
# exist, so the integration can merge before the account does.
set -uo pipefail
[ -z "${BSKY_HANDLE:-}" ] || [ -z "${BSKY_APP_PASSWORD:-}" ] && exit 0
git rev-parse HEAD~1 >/dev/null 2>&1 || exit 0

SESS=$(curl -sS --fail -X POST https://bsky.social/xrpc/com.atproto.server.createSession \
  -H 'content-type: application/json' \
  -d "{\"identifier\":\"$BSKY_HANDLE\",\"password\":\"$BSKY_APP_PASSWORD\"}" 2>/dev/null || true)
if [ -z "$SESS" ]; then
  echo "bsky: session unavailable" >&2
  exit 0
fi
SID=$(printf '%s' "$SESS" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("accessJwt") or d.get("access_token",""))' 2>/dev/null || true)
DID=$(printf '%s' "$SESS" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("did",""))' 2>/dev/null || true)
[ -z "$SID" ] || [ -z "$DID" ] && { echo "bsky: session failed" >&2; exit 0; }

# Read our own author feed to enforce 24h per-card dedup, 48h weather cooldown,
# and cross-desk rotation without a separate state file to drift out of sync.
# Public AppView feed: no auth header needed, and it avoids the empty-body
# failures the authenticated bsky.social endpoint produced in CI.
FEED=$(curl -sS --fail \
  "https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?actor=$DID&limit=30" \
  2>/dev/null || true)
if [ -z "$FEED" ]; then
  echo "bsky: feed unavailable" >&2
  exit 0
fi

OUT=$(FEED="$FEED" python3 - <<'PY'
import datetime as dt, json, os, re, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path("scripts").resolve()))
import select_bsky_posts as sel

cur_cards = json.load(open("output/cards.json"))["cards"]
old = subprocess.run(["git", "show", "HEAD~1:output/cards.json"],
                     capture_output=True, text=True).stdout
try:
    prev_cards = json.loads(old)["cards"]
except Exception:
    prev_cards = cur_cards

by_id = {c["id"]: c for c in cur_cards}
feed = json.loads(os.environ["FEED"])
now = dt.datetime.now(dt.timezone.utc)
cut24 = now - dt.timedelta(hours=24)
cut48 = now - dt.timedelta(hours=48)
recent_ids = set()
recent_weather = False
last_topic = None
feed_texts = []
for item in feed.get("feed", []):
    rec = (item.get("post") or {}).get("record") or {}
    stamp = rec.get("createdAt") or ""
    try:
        when = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        continue
    text = rec.get("text") or ""
    feed_texts.append((text, when))
    ids = re.findall(r"/story/([0-9a-f]{12})", text)
    for cid in ids:
        topic = (by_id.get(cid) or {}).get("topic")
        if last_topic is None and topic:
            last_topic = topic
        if when >= cut24:
            recent_ids.add(cid)
        if when >= cut48 and topic == "weather":
            recent_weather = True

picked = sel.select_candidates(
    cur_cards, prev_cards,
    recent_ids=recent_ids, last_topic=last_topic,
    recent_weather=recent_weather, limit=2,
)
try:
    latest_issue = Path("output/digest/latest.txt").read_text().strip()
except Exception:
    latest_issue = ""
week_post = sel.weekly_post_issue(now, feed_texts, latest_issue) or "-"
print("CARDS " + " ".join(c["id"] for c in picked))
print("WEEK " + week_post)
PY
)
NEW=$(printf '%s\n' "$OUT" | sed -n 's/^CARDS //p')
WEEK=$(printf '%s\n' "$OUT" | sed -n 's/^WEEK //p')
if [ -z "$NEW" ] && { [ -z "$WEEK" ] || [ "$WEEK" = "-" ]; }; then exit 0; fi

if [ -n "$NEW" ]; then
for ID in $NEW; do
  BLOB_FILE=""
  IMG="assets/share-$ID.png"
  if [ -f "$IMG" ] && [ "$(wc -c < "$IMG")" -lt 1000000 ]; then
    curl -s -X POST https://bsky.social/xrpc/com.atproto.repo.uploadBlob \
      -H "authorization: Bearer $SID" -H 'content-type: image/png' \
      --data-binary @"$IMG" -o "/tmp/bsky_blob_$ID.json"
    if python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if (d.get("blob") or {}).get("ref") else 1)' "/tmp/bsky_blob_$ID.json"; then
      BLOB_FILE="/tmp/bsky_blob_$ID.json"
    fi
  fi
  git show "HEAD:output/cards.json" \
    | ID="$ID" BSKY_DID="$DID" OUT="/tmp/bsky_rec_$ID.json" \
      BSKY_BLOB_FILE="$BLOB_FILE" \
      python3 scripts/bsky_record.py \
  && curl -s -o /dev/null -w "bsky post $ID: %{http_code}\n" \
       -X POST https://bsky.social/xrpc/com.atproto.repo.createRecord \
       -H "authorization: Bearer $SID" -H 'content-type: application/json' \
       --data @"/tmp/bsky_rec_$ID.json"
done
elif [ "$WEEK" != "-" ]; then
  # Monday fallback: no card cleared the gate, so post the latest weekly brief.
  ISSUE="$WEEK" BSKY_DID="$DID" OUT="/tmp/bsky_week.json" \
    python3 scripts/bsky_week.py \
  && curl -s -o /dev/null -w "bsky week $WEEK: %{http_code}\n" \
       -X POST https://bsky.social/xrpc/com.atproto.repo.createRecord \
       -H "authorization: Bearer $SID" -H 'content-type: application/json' \
       --data @"/tmp/bsky_week.json"
fi
