"""Validate conditional motion evidence without requiring motion on every shot."""
import argparse
import hashlib
import json
from pathlib import Path

MOTION_MODES = {"real_action", "camera_motion", "focus_transition", "mixed"}


def check(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("shots"), list):
        raise ValueError("plan.shots must be an array")
    violations, pending, warnings, details = [], [], [], []
    previous_container = None
    for shot in plan["shots"]:
        if not isinstance(shot, dict) or not shot.get("id"):
            violations.append({"code": "missing_shot_id"})
            continue
        sid = shot["id"]
        if not isinstance(shot.get("intent"), str) or not shot["intent"].strip():
            violations.append({"code": "missing_shot_intent", "shot": sid})
        detail = {"shot": sid, "required": None, "visual_mode": shot.get("visual_mode")}

        implementation = shot.get("implementation")
        implementation = implementation if isinstance(implementation, dict) else {}
        ui_source_class = implementation.get("source_class") or shot.get("source_class")
        if ui_source_class == "crisp_ui":
            method = implementation.get("render_method")
            if method is None:
                pending.append({"code": "crisp_ui_render_method_missing", "shot": sid})
            elif method == "ffmpeg_zoompan" and not (
                implementation.get("supersampled") is True or implementation.get("subpixel") is True
            ):
                violations.append({"code": "crisp_ui_zoompan_unsafe", "shot": sid})
            detail["render_method"] = method

        container = shot.get("container_id")
        if container and container == previous_container and not shot.get("container_variation_note"):
            warnings.append({
                "code": "repetition_review",
                "shot": sid,
                "container_id": container,
                "reason": "连续镜头复用同一强调容器，需确认观看任务或情绪是否仍相同",
            })
        previous_container = container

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
        if not isinstance(motion.get("purpose"), str) or not motion["purpose"].strip():
            violations.append({"code": "motion_purpose_missing", "shot": sid})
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
    return {"result": result, "checks": details, "violations": violations, "pending": pending, "warnings": warnings}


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
