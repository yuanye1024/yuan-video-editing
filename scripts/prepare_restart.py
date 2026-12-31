"""Create a small, hash-bound handoff for an actual fresh-context restart."""
import argparse
import hashlib
import json
import os
from pathlib import Path

try:
    from .validate_state import validate_state
except ImportError:
    from validate_state import validate_state


def runtime_id():
    value = os.environ.get("CODEX_SESSION_ID", os.environ.get("CODEX_THREAD_ID", "")).strip()
    if not value:
        return None
    return hashlib.sha256(value.encode()).hexdigest()


def build(state_path, trigger, reason, source_session, next_actions, allowed_reads,
          drop_context, next_phase=None):
    state_path = Path(state_path)
    state = json.loads(state_path.read_text())
    validate_state(state)
    if not next_actions or not allowed_reads:
        raise ValueError("next_actions and allowed_reads are required")
    if next_phase == "creative_review" and not runtime_id():
        raise ValueError("source runtime session is unavailable")
    if not drop_context:
        drop_context = ["prior conversation history", "unneeded tool output"]
    record = {
        "restart_record": 1,
        "trigger": trigger,
        "reason": reason,
        "source_session": source_session,
        "source_runtime_session": runtime_id(),
        "project_state_hash": hashlib.sha256(state_path.read_bytes()).hexdigest(),
        "version": state["version"],
        "phase": state["phase"],
        "next_phase": next_phase or state["phase"],
        "approved": state["approved"],
        "protected": state["protected"],
        "authorization": state["authorization"],
        "open_risks": state["open_risks"],
        "next_action": next_actions,
        "allowed_reads": allowed_reads,
        "drop_context": drop_context,
        "fresh_context_required": True,
    }
    return record


def main():
    parser = argparse.ArgumentParser(description="Prepare a hash-bound fresh-context handoff")
    parser.add_argument("project_state", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--trigger", required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--source-session", required=True)
    parser.add_argument("--next-action", action="append", required=True)
    parser.add_argument("--allowed-read", action="append", required=True)
    parser.add_argument("--drop-context", action="append", default=[])
    parser.add_argument("--next-phase")
    args = parser.parse_args()
    try:
        record = build(args.project_state, args.trigger, args.reason, args.source_session,
                       args.next_action, args.allowed_read, args.drop_context, args.next_phase)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({"result": "ready", "output": str(args.output),
                          "project_state_hash": record["project_state_hash"]}, ensure_ascii=False, indent=2))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"result": "blocked", "error": str(exc)}, ensure_ascii=False, indent=2))
        raise SystemExit(2)


if __name__ == "__main__":
    main()
