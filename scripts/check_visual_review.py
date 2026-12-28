"""Validate evidence for the visual self-review pass.

This checker validates that a review record contains the required observations and
playback evidence. It does not infer whether the edit is creatively correct.
"""
import json
import math
import sys
from pathlib import Path


REQUIRED_PASSES = ("silent", "voice", "playback", "technical")
ISSUE_CODES = {
    "missing_object",
    "missing_action",
    "missing_result",
    "loading_as_result",
    "cropped_result",
    "too_fast_to_read",
    "voice_visual_mismatch",
    "wrong_style",
    "annotation_misaligned",
    "version_mismatch",
    "unverified",
    "generic_visual",
    "text_substitutes_evidence",
    "container_repetition",
    "ui_micro_jitter",
}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _interval(item, start, end):
    if not isinstance(item, dict):
        return False
    a, b = item.get("start"), item.get("end")
    return (type(a) in (int, float) and type(b) in (int, float)
            and start <= a < b <= end and b < math.inf)


def _check_evidence(items, start, end, missing, failed):
    if not isinstance(items, list) or not items:
        missing.append("continuous_evidence")
        return
    spans = []
    for item in items:
        if not _interval(item, start, end):
            failed.append("non_continuous_range")
            continue
        if not _text(item.get("source")):
            missing.append("evidence_source")
        if item.get("continuous") is True:
            spans.append((item["start"], item["end"]))
        elif item.get("continuous") is not False:
            missing.append("continuous_evidence")
    cursor = start
    for left, right in sorted(spans):
        if left > cursor:
            break
        cursor = max(cursor, right)
    if cursor < end:
        missing.append("continuous_evidence")


def _check_manifest(record, ranges, manifest, missing):
    if not isinstance(manifest, dict) or not isinstance(manifest.get("ranges"), list):
        missing.append("manifest")
        return
    for key in ("project_version", "video_sha256"):
        if manifest.get(key) != record.get(key):
            missing.append("manifest_" + key)
    expected = manifest["ranges"]
    if len(ranges) != len(expected):
        missing.append("manifest_scope")
    for row, target in zip(ranges, expected):
        if (not isinstance(row, dict) or not isinstance(target, dict)
                or target.get("tier") not in ("quick", "deep")
                or any(row.get(k) != target.get(k) for k in ("id", "start", "end"))
                or "required_state" in target and row.get("required_state") != target["required_state"]):
            missing.append("manifest_scope")
        elif target["tier"] == "deep" and not _text(row.get("detail_evidence")):
            missing.append(f"{row.get('id')}:detail_evidence")


def validate_record(record, expected_project_version=None, manifest=None):
    """Return a release-oriented validation report for one review record."""
    missing = []
    failed = []
    if not isinstance(record, dict):
        return {"result": "pending", "missing": ["record"], "failed": []}
    for field in ("review_version", "project_version", "video_sha256", "review_scope", "ranges", "passes"):
        if field not in record or (field not in ("review_scope", "ranges", "passes") and not _text(record[field])):
            missing.append(field)
    if expected_project_version and record.get("project_version") != expected_project_version:
        missing.append("version_mismatch")

    ranges = record.get("ranges")
    if not isinstance(ranges, list) or not ranges:
        missing.append("ranges")
        ranges = []
    if manifest is None and record.get('review_version') == 'visual-review-v2':
        missing.append('manifest')
    elif manifest is not None:
        _check_manifest(record, ranges, manifest, missing)
    counts = {"items_total": len(ranges), "pass": 0, "pending": 0, "fail": 0}
    seen = set()
    for row in ranges:
        if not isinstance(row, dict):
            missing.append("range_record")
            continue
        key = row.get("id")
        if not _text(key) or key.strip() in seen:
            missing.append("range_id")
        else:
            seen.add(key.strip())
        status = row.get("match")
        if status in ("pass", "fail", "pending"):
            counts[status] += 1
        if status == "fail":
            failed.append(f"{key}:match")
        elif status != "pass":
            missing.append(f"{key}:match")
        if not _text(row.get("expected")):
            missing.append("expected")
        if not _interval(row, 0, math.inf):
            failed.append("non_continuous_range")
            continue
        start, end = row["start"], row["end"]
        if not _text(row.get("silent_description")):
            missing.append("silent_description")
        observed = row.get("observed")
        if not isinstance(observed, dict):
            missing.append("observed")
            observed = {}
        for field in ("object", "action"):
            if not _text(observed.get(field)):
                missing.append(f"missing_{field}")
        result = observed.get("result")
        if not _text(result):
            target = missing if status == "pending" else failed
            target.append("missing_result")
        if "required_state" in row or "observed_state" in row:
            states = ("input", "processing", "output")
            required, actual = row.get("required_state"), row.get("observed_state")
            if required not in states or actual not in states:
                missing.append(f"{key}:state")
            elif states.index(actual) < states.index(required):
                target = missing if status == "pending" else failed
                target.append(f"{key}:insufficient_progress")
        elif _text(result) and result.strip().lower() in ("加载页面", "加载中", "loading", "loading..."):
            failed.append("loading_as_result")
        _check_evidence(row.get("evidence"), start, end, missing, failed)
        issues = row.get("issues")
        if not isinstance(issues, list):
            missing.append("issues")
            continue
        for issue in issues:
            if not isinstance(issue, dict):
                missing.append("issue_record")
                continue
            code, status = issue.get("code"), issue.get("status")
            if not _text(code) or code not in ISSUE_CODES:
                missing.append("issue_code")
                continue
            if not _text(issue.get("evidence")):
                missing.append("issue_evidence")
            elif status == "fail":
                failed.append(code)
            elif status == "pending":
                missing.append(code)
            elif status != "pass":
                missing.append("issue_status")

    scope = record.get("review_scope")
    if not isinstance(scope, dict) or any(
        type(scope.get(k)) is not int or scope[k] != v for k, v in counts.items()
    ):
        missing.append("scope_count_mismatch")
    summary = record.get("summary", {})
    if not isinstance(summary, dict) or summary.get("status", "pass") not in ("pass", "fail"):
        missing.append("summary")
    elif summary.get("status") == "fail":
        failed.append("summary")

    passes = record.get("passes")
    if not isinstance(passes, dict):
        missing.append("passes")
        passes = {}
    for name in REQUIRED_PASSES:
        item = passes.get(name)
        if not isinstance(item, dict):
            missing.append(f"{name}_pass")
            continue
        status = item.get("status", "pending")
        if status == "fail":
            failed.append(f"{name}_pass")
        elif status != "pass":
            missing.append(f"{name}_pass")
        elif not _text(item.get("evidence")):
            missing.append(f"{name}_evidence")
        elif name == "playback" and item.get("audio_verified") is not True:
            missing.append("playback_audio")

    calibration = record.get("calibration", [])
    if not isinstance(calibration, list):
        missing.append("calibration")
    else:
        for item in calibration:
            if not isinstance(item, dict) or item.get("outcome") not in ("FN", "FP", "TP") or not _text(item.get("tag")):
                missing.append("calibration_outcome")
            if not isinstance(item, dict) or not _text(item.get("evidence")):
                missing.append("calibration_evidence")

    # Preserve first occurrence so the report is stable and easy to diff.
    missing = list(dict.fromkeys(missing))
    failed = list(dict.fromkeys(failed))
    result = "fail" if failed else "pending" if missing else "pass"
    return {"result": result, "missing": missing, "failed": failed}


def main(argv):
    if len(argv) not in (2, 3, 4):
        raise SystemExit("usage: check_visual_review.py REVIEW_JSON [EXPECTED_PROJECT_VERSION [MANIFEST_JSON]]")
    record = json.loads(Path(argv[1]).read_text())
    manifest = json.loads(Path(argv[3]).read_text()) if len(argv) == 4 else None
    if len(argv) == 4 and manifest is None:
        raise ValueError("empty manifest")
    report = validate_record(record, argv[2] if len(argv) >= 3 else None, manifest)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return {"pass": 0, "fail": 1, "pending": 2}[report["result"]]


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(json.dumps({"result": "pending", "missing": [str(exc)], "failed": []}, ensure_ascii=False))
        raise SystemExit(2)
