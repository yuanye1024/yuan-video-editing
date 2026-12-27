"""Validate project state and retro records without external dependencies."""
import json
import sys
from pathlib import Path

PHASES = {"director", "edit", "revision", "review", "done"}
CAUSES = {"not_read", "not_executed", "overwritten", "wrong_version", "tool_gap", "rule_conflict", "unknown"}
DESTINATIONS = {"project_state", "stage_card", "orchestrator", "history", "discard"}

def validate_state(data):
    required = {"phase", "version", "approved", "protected", "authorization", "open_risks", "next_action"}
    missing = required - data.keys()
    if missing: raise ValueError(f"missing state fields: {sorted(missing)}")
    if data["phase"] not in PHASES or not isinstance(data["version"], str) or not data["version"]: raise ValueError("invalid phase or version")
    if not all(isinstance(data[k], list) for k in ("approved", "protected", "open_risks", "next_action")): raise ValueError("state lists required")
    auth = data["authorization"]
    if not isinstance(auth, dict) or not all(isinstance(auth.get(k), list) for k in ("editable", "forbidden")): raise ValueError("authorization lists required")

def validate_retro(data):
    required = {"issue", "cause", "scope", "evidence", "destination", "status"}
    missing = required - data.keys()
    if missing: raise ValueError(f"missing retro fields: {sorted(missing)}")
    if data["cause"] not in CAUSES or data["destination"] not in DESTINATIONS: raise ValueError("invalid retro enum")
    if data["scope"] not in {"project", "stage", "cross_project"} or data["status"] not in {"proposed", "verified", "rejected"}: raise ValueError("invalid retro scope/status")
    if not isinstance(data["evidence"], list) or not data["evidence"]: raise ValueError("retro evidence required")

def main():
    if len(sys.argv) != 3 or sys.argv[1] not in {"state", "retro"}: raise SystemExit("usage: validate_state.py state|retro FILE")
    data = json.loads(Path(sys.argv[2]).read_text())
    (validate_state if sys.argv[1] == "state" else validate_retro)(data)
    print("valid")

if __name__ == "__main__":
    try: main()
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"invalid: {exc}", file=sys.stderr); raise SystemExit(2)
