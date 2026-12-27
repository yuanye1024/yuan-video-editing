"""Check completeness of a revision review for one rendered video."""
import json
import sys
from pathlib import Path

if __package__:
    from .check_revision import read
else:
    from check_revision import read


def summarize(revision, media, review):
    if revision["scope"] != "snapshot_only" or media["scope"] != "media_subset_only":
        raise ValueError("unexpected evidence type")
    if review["snapshot"] != revision["actual"] or review["video"] != media["sha256"]:
        raise ValueError("review version mismatch")
    rows = {"snapshot": revision["result"], "media": media["result"]}
    for key in ("project", "technical", "creative", "playback"):
        item = review.get(key, {})
        status = item.get("result", "pending")
        evidence = item.get("evidence")
        if status == "pass" and (not isinstance(evidence, str) or not evidence.strip()):
            status = "pending"
        rows[key] = status
    values = list(rows.values())
    result = "fail" if "fail" in values else "pass" if set(values) == {"pass"} else "pending"
    return dict(scope="review_records_only", result=result, rows=rows,
                video=media["sha256"], snapshot=revision["actual"])


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: check_review.py REVISION_REPORT MEDIA_REPORT REVIEW")
    try:
        report = summarize(*(read(p) for p in sys.argv[1:]))
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        report = dict(result="pending", error=str(exc))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    sys.exit({"pass": 0, "fail": 1, "pending": 2}[report["result"]])
