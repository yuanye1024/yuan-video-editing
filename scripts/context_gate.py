"""Deterministic runtime gate for the compact context checkpoint."""
import json
import sys
from pathlib import Path

TRIGGERS = {
    "version_conflict", "protected_item_lost", "unauthorized_change",
    "repeated_rule_violation", "missing_project_state", "readback_conflict",
    "phase_change", "goal_change", "unclear_resume",
}
ALIASES = {
    "wrong_version_restored": "version_conflict",
    "contradictory_evidence": "readback_conflict",
    "state_unrecoverable": "missing_project_state",
    "rule_violation": "repeated_rule_violation",
    "repeated_violation": "repeated_rule_violation",
}
REQUIRED = ("version", "phase", "action", "state_ref", "evidence_refs", "pending", "blockers", "hard_triggers", "next_action")

def canonical_trigger(value):
    return ALIASES.get(value, value)

def _list(value):
    return isinstance(value, list)

def decide(receipt, checks=None):
    checks = checks or {}
    missing = [key for key in REQUIRED if key not in receipt]
    if missing:
        return {"action": "blocked", "error": f"missing fields: {missing}", "hard_triggers": []}
    if receipt["action"] not in {"continue", "blocked", "restart"}:
        return {"action": "blocked", "error": "invalid action", "hard_triggers": []}
    if not receipt["state_ref"] or not _list(receipt["evidence_refs"]) or not _list(receipt["pending"]) or not _list(receipt["blockers"]) or not _list(receipt["hard_triggers"]) or not isinstance(receipt["next_action"], str) or not receipt["next_action"].strip():
        return {"action": "blocked", "error": "invalid checkpoint fields", "hard_triggers": []}
    triggers = {canonical_trigger(x) for x in receipt["hard_triggers"]}
    triggers.update(canonical_trigger(x) for x in checks.get("hard_triggers", []))
    if checks.get("state_valid") is False or checks.get("state_present") is False:
        triggers.add("missing_project_state")
    if checks.get("state_hash_match") is False or checks.get("version_match") is False:
        triggers.add("version_conflict")
    if checks.get("protected_item_lost") is True:
        triggers.add("protected_item_lost")
    if checks.get("unauthorized_change") is True or checks.get("revision_result") == "fail":
        triggers.add("unauthorized_change")
    if checks.get("readback_conflict") is True or checks.get("tool_conflict") is True:
        triggers.add("readback_conflict")
    if checks.get("repeated_rule_violation") is True:
        triggers.add("repeated_rule_violation")
    changing_phase = any(src.get("next_phase", receipt["phase"]) != receipt["phase"]
                         for src in (receipt, checks))
    if checks.get("plan_basis_match") is False:
        triggers.add("goal_change")
    unknown = sorted(triggers - TRIGGERS)
    if unknown:
        return {"action": "blocked", "error": f"unknown hard triggers: {unknown}", "hard_triggers": sorted(triggers)}
    if triggers:
        return {"action": "restart", "hard_triggers": sorted(triggers), "version": receipt["version"], "phase": receipt["phase"]}
    if receipt["action"] == "restart":
        return {"action": "restart", "hard_triggers": ["unclear_resume"]}
    if (receipt["action"] == "blocked" or receipt["blockers"]
            or checks.get("revision_result") in {"pending", "blocked"}
            or checks.get("review_result") in {"pending", "fail", "blocked", "context_violation"}):
        return {"action": "blocked", "hard_triggers": [], "version": receipt["version"], "phase": receipt["phase"]}
    if changing_phase:
        return {"action": "restart", "hard_triggers": ["phase_change"], "version": receipt["version"], "phase": receipt["phase"]}
    if not receipt["evidence_refs"] and not receipt["pending"]:
        return {"action": "blocked", "error": "continue requires evidence_refs or pending", "hard_triggers": []}
    return {"action": "continue", "hard_triggers": [], "version": receipt["version"], "phase": receipt["phase"]}

if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit("usage: context_gate.py CHECKPOINT.json [MACHINE_CHECKS.json]")
    try:
        receipt = json.loads(Path(sys.argv[1]).read_text())
        checks = json.loads(Path(sys.argv[2]).read_text()) if len(sys.argv) == 3 else {}
        result = decide(receipt, checks)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        result = {"action": "blocked", "error": str(exc), "hard_triggers": []}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit({"continue": 0, "blocked": 1, "restart": 2}[result["action"]])
