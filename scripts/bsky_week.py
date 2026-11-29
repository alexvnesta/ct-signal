"""Build one Bluesky createRecord payload for the weekly brief.

env: ISSUE (e.g. 2026-W48), BSKY_DID, OUT (path). Reads
output/digest/<ISSUE>.json for the subject. The post links the web brief,
not the email, so readers land on the site and can browse the archive.
"""
import datetime
import json
import os
import re


def _trim(text: str, limit: int = 300) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit - 3]
    cut = max(head.rfind(". "), head.rfind("! "), head.rfind("? "))
    if cut < 0:
        cut = head.rfind(" ")
    return (text[:cut + 1].rstrip() if cut > 0 else head) + "..."


def build(issue: str, subject: str, did: str | None = None) -> dict:
    did = did or os.environ.get("BSKY_DID", "")
    subject = re.sub(r"^CT Signal:\s*", "", str(subject or "").strip())
    if not subject:
        subject = "The week in Connecticut data."
    subject = _trim(subject, 200)
    url = f"https://ctsignal.org/week/{issue}"
    text = _trim(f"{subject}\n\n{url}\nKnow where you live — sources on the page.")
    return {
        "repo": did,
        "collection": "app.bsky.feed.post",
        "record": {
            "text": text,
            "createdAt": datetime.datetime.now(
                datetime.timezone.utc).isoformat(timespec="seconds")
            .replace("+00:00", "Z"),
            "embed": {
                "$type": "app.bsky.embed.external",
                "external": {
                    "uri": url,
                    "title": f"Weekly brief {issue}",
                    "description": subject[:200],
                },
            },
        },
    }


def main() -> None:
    issue = os.environ["ISSUE"]
    data = json.load(open(f"output/digest/{issue}.json"))
    rec = build(issue, data.get("subject") or "")
    json.dump(rec, open(os.environ["OUT"], "w"))


if __name__ == "__main__":
    main()
