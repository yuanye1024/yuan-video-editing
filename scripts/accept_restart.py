"""Issue and verify a handoff receipt. Session identity comes only from the runtime."""
import argparse
import json
import re
from pathlib import Path

if __package__:
    from .check_restart import check, state_hash
    from .prepare_restart import runtime_id
    from .check_revision import read
else:
    from check_restart import check, state_hash
    from prepare_restart import runtime_id
    from check_revision import read


def write_new(path, data):
    with Path(path).open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2, allow_nan=False)
        out.write("\n")


def receipt(record_path, state_path, current):
    record = read(record_path)
    checked = check(record, state_path)
    if checked["result"] != "ready":
        raise ValueError(checked["error"])
    source = record.get("source_runtime_session")
    if record.get("restart_record") != 1 or not all(
        isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) for value in (source, current)
    ):
        raise ValueError("missing runtime session or unversioned restart")
    if source == current:
        raise ValueError("runtime session unchanged; start fresh context")
    return dict(resume_record=1, source_runtime_session=source, runtime_session_id=current,
                restart_record_hash=state_hash(record_path), project_state_hash=state_hash(state_path),
                version=record["version"], phase=record["phase"], next_phase=record["next_phase"])


def build(record_path, state_path):
    return receipt(record_path, state_path, runtime_id())


def verify(resume_path, state_path, restart_path, *, live=False):
    saved = read(resume_path)
    current = runtime_id() if live else saved.get("runtime_session_id")
    if not isinstance(current, str) or len(current) != 64:
        raise ValueError("runtime session unavailable")
    expected = receipt(restart_path, state_path, current)
    if saved != expected:
        raise ValueError("resume receipt, session or handoff mismatch")
    return saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("accept", "verify"))
    parser.add_argument("restart", type=Path)
    parser.add_argument("state", type=Path)
    parser.add_argument("resume", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "accept":
            write_new(args.resume, build(args.restart, args.state))
        record = verify(args.resume, args.state, args.restart)
        print(json.dumps({"result": "ready", "next_phase": record["next_phase"]}))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({"result": "blocked", "error": str(exc)}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
