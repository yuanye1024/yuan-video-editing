"""Score a cross-Harness execution receipt and choose a context action.

The receipt is the portable interface. Optional machine checks are merged into
the receipt so a model cannot clear a version or protection failure by
reporting a better score in prose.
"""
import json
import sys
from pathlib import Path

FIELDS = ("state_integrity", "instruction_adherence", "evidence_grounding", "version_consistency", "recovery_clarity")
HARD = {"version_conflict", "wrong_version_restored", "unauthorized_change", "repeated_rule_violation", "missing_project_state", "contradictory_evidence", "protected_item_lost"}
CHECK_TO_TRIGGER = {
    "state_present": (False, "missing_project_state"),
    "version_match": (False, "version_conflict"),
    "wrong_version_restored": (True, "wrong_version_restored"),
    "unauthorized_change": (True, "unauthorized_change"),
    "repeated_rule_violation": (True, "repeated_rule_violation"),
    "contradictory_evidence": (True, "contradictory_evidence"),
    "protected_item_lost": (True, "protected_item_lost"),
}

REQUIRED = ("phase", "version", *FIELDS, "hard_triggers", "completed", "pending", "next_action", "evidence", "context_risk", "blockers")
MAX_RECEIPT_CHARS = 1200

def _machine_triggers(checks):
    checks = checks or {}
    triggers = set(checks.get("hard_triggers", []))
    for key, (expected, trigger) in CHECK_TO_TRIGGER.items():
        if key in checks and checks[key] == expected:
            triggers.add(trigger)
    return triggers

def score(receipt, checks=None):
    missing = [k for k in REQUIRED if k not in receipt]
    if missing: return {"result": "blocked", "action": "restart", "error": f"missing fields: {missing}"}
    bad = [k for k in FIELDS if not isinstance(receipt[k], int) or receipt[k] not in (0, 1, 2)]
    if bad: return {"result": "blocked", "action": "restart", "error": f"invalid scores: {bad}"}
    if any(not isinstance(receipt[key], list) for key in ("hard_triggers", "completed", "pending", "context_risk", "blockers")) or not isinstance(receipt["evidence"], dict) or not isinstance(receipt["next_action"], str) or not receipt["next_action"].strip():
        return {"result": "blocked", "action": "restart", "error": "invalid receipt lists, evidence, or next action"}
    total = sum(receipt[k] for k in FIELDS)
    triggers = sorted(set(receipt["hard_triggers"]) | _machine_triggers(checks))
    unknown = sorted(set(triggers) - HARD)
    if unknown: return {"result": "blocked", "action": "restart", "error": f"unknown hard triggers: {unknown}"}
    receipt_chars = len(json.dumps(receipt, ensure_ascii=False, separators=(",", ":")))
    over_budget = receipt_chars > MAX_RECEIPT_CHARS
    if triggers:
        action = "restart"
    elif total >= 9:
        action = "compress_and_rescore" if over_budget else "continue"
    elif total >= 7:
        action = "compress_and_rescore"
    elif receipt["context_risk"]:
        action = "restart"
    else:
        # Missing source media or an unavailable tool is a production blocker,
        # not evidence that a clean conversation will fix the problem.
        action = "blocked_pending_fix"
    return {"result": "scored", "total": total, "max": 10, "hard_triggers": triggers, "context_risk": receipt["context_risk"], "action": action, "receipt_chars": receipt_chars, "receipt_budget": MAX_RECEIPT_CHARS, "over_budget": over_budget, "phase": receipt["phase"], "version": receipt["version"]}

if __name__ == "__main__":
    if len(sys.argv) not in (2, 3): raise SystemExit("usage: score_context.py RECEIPT.json [MACHINE_CHECKS.json]")
    try: result = score(json.loads(Path(sys.argv[1]).read_text()))
    except (OSError, ValueError, json.JSONDecodeError) as exc: result = {"result": "blocked", "action": "restart", "error": str(exc)}
    if len(sys.argv) == 3 and result.get("result") == "scored":
        try: result = score(json.loads(Path(sys.argv[1]).read_text()), json.loads(Path(sys.argv[2]).read_text()))
        except (OSError, ValueError, json.JSONDecodeError) as exc: result = {"result": "blocked", "action": "restart", "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2)); raise SystemExit(0 if result["result"] == "scored" else 1)
