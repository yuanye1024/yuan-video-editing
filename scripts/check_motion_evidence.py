"""Validate conditional motion evidence without requiring motion on every shot."""
import argparse
import hashlib
import json
from pathlib import Path

MOTION_MODES = {"real_action", "camera_motion", "focus_transition", "mixed"}


def check(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("shots"), list):
        raise ValueError("plan.shots must be an array")
    violations, pending, details = [], [], []
    for shot in plan["shots"]:
        if not isinstance(shot, dict) or not shot.get("id"):
            violations.append({"code": "missing_shot_id"})
            continue
        sid = shot["id"]
        if not isinstance(shot.get("intent"), str) or not shot["intent"].strip():
            violations.append({"code": "missing_shot_intent", "shot": sid})
        detail = {"shot": sid, "required": None, "visual_mode": shot.get("visual_mode")}
        motion = shot.get("motion")
        if not isinstance(motion, dict) or not isinstance(motion.get("required"), bool):
            detail["status"] = "not_declared"
            details.append(detail)
            continue
        required = motion["required"]
        frames = motion.get("frames", [])
        detail["required"] = required
        if not required:
            if frames:
                pending.append({"code": "unexpected_motion_evidence", "shot": sid})
            detail["status"] = "not_required"
            details.append(detail)
            continue
        if shot.get("visual_mode") not in MOTION_MODES:
            violations.append({"code": "motion_mode_mismatch", "shot": sid})
        if not isinstance(frames, list) or len(frames) != 4:
            violations.append({"code": "motion_frames_must_be_four", "shot": sid})
            continue
        hashes = []
        for frame in frames:
            path = Path(frame).expanduser()
            if not path.is_file():
                pending.append({"code": "missing_motion_frame", "shot": sid, "file": frame})
                continue
            hashes.append(hashlib.sha256(path.read_bytes()).hexdigest())
        if len(hashes) == 4 and len(set(hashes)) < 2:
            violations.append({"code": "motion_frames_identical", "shot": sid})
        detail["frame_count"] = len(frames)
        detail["distinct_files"] = len(set(hashes))
        detail["status"] = "pass" if len(hashes) == 4 and len(set(hashes)) >= 2 else "pending"
        details.append(detail)
    result = "fail" if violations else ("pending" if pending else "pass")
    return {"result": result, "checks": details, "violations": violations, "pending": pending}


def main():
    parser = argparse.ArgumentParser(description="Check conditional four-frame motion evidence")
    parser.add_argument("plan", type=Path)
    args = parser.parse_args()
    try:
        report = check(json.loads(args.plan.read_text()))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"result": "pending", "error": str(exc)}, ensure_ascii=False, indent=2))
        raise SystemExit(2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["result"] == "pass" else (1 if report["result"] == "fail" else 2))


if __name__ == "__main__":
    main()
