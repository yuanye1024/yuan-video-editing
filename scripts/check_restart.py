"""Validate a context restart handoff and prevent unsafe continuation."""
import hashlib
import json
import sys
from pathlib import Path

try:
    from .context_gate import TRIGGERS, canonical_trigger
except ImportError:
    from context_gate import TRIGGERS, canonical_trigger

def state_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def check(record, state_path):
    if not isinstance(record, dict):
        return {"result": "blocked", "error": "invalid restart record"}
    required = {"trigger", "reason", "source_session", "project_state_hash", "phase", "approved", "protected", "authorization", "open_risks", "next_action", "allowed_reads", "drop_context"}
    missing = sorted(required - record.keys())
    if missing: return {"result": "blocked", "error": f"missing fields: {missing}"}
    if record.get("restart_record") == 1 or record.get("next_phase") == "creative_review":
        state = json.loads(Path(state_path).read_text())
        if record.get("fresh_context_required") is not True or not record.get("next_phase"):
            return {"result": "blocked", "error": "missing fresh-context requirement or phase"}
        for key in ("version", "phase", "approved", "protected", "authorization", "open_risks"):
            if key not in state or state[key] != record.get(key):
                return {"result": "blocked", "error": f"handoff differs from state: {key}"}
        if record["next_phase"] == "creative_review" and not record.get("source_runtime_session"):
            return {"result": "blocked", "error": "source runtime session is unavailable"}
    if not isinstance(record["trigger"], str):
        return {"result": "blocked", "error": "invalid trigger"}
    trigger = canonical_trigger(record["trigger"])
    if trigger not in TRIGGERS: return {"result": "blocked", "error": "invalid trigger"}
    actual = state_hash(state_path)
    if actual != record["project_state_hash"]: return {"result": "blocked", "error": "project state hash mismatch", "actual_hash": actual}
    for key in ("next_action", "allowed_reads", "drop_context"):
        values = record[key]
        if not isinstance(values, list) or not values or not all(isinstance(v, str) and v.strip() for v in values):
            return {"result": "blocked", "error": f"invalid handoff list: {key}"}
    if not isinstance(record["authorization"], dict): return {"result": "blocked", "error": "authorization must be object"}
    return {"result": "ready", "trigger": trigger, "phase": record["phase"], "next_action": record["next_action"], "allowed_reads": record["allowed_reads"]}

if __name__ == "__main__":
    if len(sys.argv) != 3: raise SystemExit("usage: check_restart.py RESTART_RECORD PROJECT_STATE")
    try:
        result = check(json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        result = {"result": "blocked", "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["result"] == "ready" else 1)
