"""Normalize existing validation reports into context_gate machine checks."""
import json
import sys
from pathlib import Path

def _result(report):
    if report is None:
        return None
    return report.get("result")

def collect(state=None, revision=None, review=None, extra=None):
    extra = extra or {}
    checks = dict(extra)
    if state is not None:
        result = _result(state)
        checks["state_valid"] = result in {"valid", "pass", "ready"}
        checks["state_present"] = result not in {"missing", "absent"}
    if revision is not None:
        checks["revision_result"] = _result(revision)
        if _result(revision) == "fail":
            checks["unauthorized_change"] = True
    if review is not None:
        checks["review_result"] = _result(review)
        if any(gate.get("gate") == "plan_basis" for gate in review.get("missing_gates", [])):
            checks["plan_basis_match"] = False
        if review.get("snapshot_match") is False or review.get("version_match") is False:
            checks["version_match"] = False
    return checks

def read_report(path):
    text = Path(path).read_text().strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"result": text}

if __name__ == "__main__":
    if len(sys.argv) not in (2, 4, 5):
        raise SystemExit("usage: context_checks.py EXTRA.json [STATE.json REVISION.json [REVIEW.json]]")
    try:
        extra = read_report(sys.argv[1])
        state = read_report(sys.argv[2]) if len(sys.argv) >= 4 else None
        revision = read_report(sys.argv[3]) if len(sys.argv) >= 4 else None
        review = read_report(sys.argv[4]) if len(sys.argv) == 5 else None
        print(json.dumps(collect(state, revision, review, extra), ensure_ascii=False, indent=2))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        raise SystemExit(1)
