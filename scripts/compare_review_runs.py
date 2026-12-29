"""Compare independent observations, including unsuccessful reviews, without releasing either."""
import argparse
import json
from pathlib import Path

if __package__:
    from .check_creative_review import CHECK_NAMES, Review, match
    from .check_context import check
    from .check_revision import read
else:
    from check_creative_review import CHECK_NAMES, Review, match
    from check_context import check
    from check_revision import read


def summarize(record):
    rows, checks = record["ranges"], record["checks"]
    result = dict(status=record["status"], shots=len(rows))
    for status in ("pass", "fail", "pending"):
        result["shot_" + status] = sum(row["status"] == status for row in rows)
        result["checks_" + status] = sum(checks.get(k, {}).get("status", "pending") == status
                                         for k in CHECK_NAMES)
    return result


def compare(before, after):
    a, b = summarize(before), summarize(after)
    delta = {key: b[key] - a[key] for key in a if isinstance(a[key], int)}
    return {"result": "measured", "before": a, "after": b, "delta": delta,
            "interpretation": "数据只描述审片记录变化，不证明创意质量因果"}


def _record(path):
    data = read(path)
    if not isinstance(data.get("project_id"), str) or not data["project_id"].strip():
        raise ValueError("missing project_id")
    review = Review(data, path.resolve().parent)
    template = review._template(live=False)
    match(read(review.folder / "observations.json"),
          dict(blind=template["blind_sha256"], resume=template["resume_sha256"]), "blind lock")
    record = read(review.report)
    for key in ("review_version", "project_version", "video_sha256", "resume_sha256", "blind_sha256"):
        match(record[key], template[key], key)
    for row, expected in zip(record["ranges"], template["ranges"], strict=True):
        for field in ("id", "start", "end", "observed", "expected"):
            match(row[field], expected[field], field)
    if record["status"] not in ("pass", "fail", "pending"):
        raise ValueError("invalid status")
    for item in [*record["ranges"], *(record["checks"][k] for k in CHECK_NAMES)]:
        if item["status"] not in ("pass", "fail", "pending"):
            raise ValueError("invalid observation status")
        if item["status"] != "pending" and not item["evidence"].strip():
            raise ValueError("missing observation evidence")
    if record["status"] == "pass":
        review.verify()
    elif record["status"] == "fail" and not any(
            row["status"] == "fail" for row in [*record["ranges"], *record["checks"].values()]):
        raise ValueError("missing finding")
    if record["checks"]["playback"]["status"] == "pass":
        playback = record["checks"]["playback"]
        if playback.get("continuous") is not True or playback.get("speed") != 1:
            raise ValueError("unverified playback")
    reads = check(review.files, record)
    if reads["extra"] or (reads["missing"] and record["status"] != "pending"):
        raise ValueError("review input scope mismatch")
    return data["project_id"], record


def _feedback(item):
    result = {k: item.get(k) for k in ("revision_count", "manual_minutes", "yuan_verdict")}
    result["miss_rate"] = None
    if "confirmed_issues" in item and "missed_issues" in item:
        known, missed = item["confirmed_issues"], item["missed_issues"]
        if not isinstance(known, list) or not isinstance(missed, list) or not set(missed) <= set(known):
            raise ValueError("misses must reference confirmed issues")
        result.update(confirmed=len(set(known)), missed=len(set(missed)),
                      miss_rate=len(set(missed)) / len(set(known)) if known else None)
    return result


def measure(before_path, after_path, outcomes=None):
    project, a = _record(before_path)
    other, b = _record(after_path)
    if project != other or any(a[k] == b[k] for k in ("resume_sha256", "blind_sha256", "project_version")):
        raise ValueError("different projects or reused review")
    left, right = ({r["id"]: r for r in rec["ranges"]} for rec in (a, b))
    common = [k for k in left if k in right]
    if not common:
        raise ValueError("no common shot IDs")
    result = compare(dict(a, ranges=[left[k] for k in common]), dict(b, ranges=[right[k] for k in common]))
    result.update(project=project, versions=[a["project_version"], b["project_version"]],
                  same_video=a["video_sha256"] == b["video_sha256"],
                  unmatched=sorted(set(left) ^ set(right)),
                  changed_intent=[k for k in common if left[k]["expected"] != right[k]["expected"]],
                  by_shot={k: [left[k]["status"], right[k]["status"]] for k in common},
                  by_check={k: [a["checks"][k]["status"], b["checks"][k]["status"]] for k in CHECK_NAMES},
                  feedback={k: _feedback((outcomes or {}).get(k, {})) for k in ("before", "after")})
    if any(row["status"] == "pending" for record in (a, b)
           for row in [record, *record["ranges"], *record["checks"].values()]):
        result["result"] = "pending"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--outcomes", type=Path)
    args = parser.parse_args()
    try:
        report = measure(args.before, args.after, read(args.outcomes) if args.outcomes else None)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        report = {"result": "pending", "error": str(exc)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["result"] == "measured" else 2)
