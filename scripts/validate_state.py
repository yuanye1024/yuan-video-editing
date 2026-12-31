"""Validate project state, retro/evolution routing records, and production gates."""
import argparse
import hashlib
import json
import sys
import subprocess
from pathlib import Path

if __package__:
    from .check_revision import read
else:
    from check_revision import read

PHASES = {"rough", "director", "motion", "motion_design", "packaging", "edit", "engineering", "revision",
          "creative_review", "review", "acceptance", "evolve", "done"}
CAUSES = {"not_read", "not_executed", "overwritten", "wrong_version", "tool_gap", "rule_conflict", "unknown"}
DESTINATIONS = {
    "project_state", "stage_card", "orchestrator", "history", "discard",
    "director_skill", "visual_library", "scriptwriting_skill", "machine_gate",
}
TRIGGERS = {"edit_dissatisfaction", "sample_breakdown", "delivery_retro"}
ROOT_CAUSES = {
    "execution_miss", "new_thinking_dimension", "concrete_pattern_asset",
    "engineering_guard_or_material", "one_off_or_scaffold",
}
FIX_LAYERS = {"structure_and_workflow", "script_control", "redline_or_principle"}
TARGET_ROLES = {
    "yuan-director", "yuan-video-editing", "yuan-visual-library",
    "yuan-scriptwriting", "harness_script", "project_state_or_07",
}
ABSORPTION_ACTIONS = {
    "redesign_workflow_or_architecture", "promote_to_machine_check", "add_card_slot", "fix_manifest_read_path",
    "merge_into_existing_clause", "store_as_library_asset",
    "update_material_pool", "update_learning_ledger", "retire_scaffold", "keep_in_case",
}
EXECUTION_MISS_ACTIONS = {
    "redesign_workflow_or_architecture", "promote_to_machine_check", "add_card_slot", "fix_manifest_read_path",
}


def validate_state(data):
    if not isinstance(data, dict):
        raise ValueError("state must be an object")
    if data.get("workflow_version", 1) not in (1, 2) or type(data.get("workflow_version",1)) is not int:
        raise ValueError("unsupported workflow_version")
    required = {"phase", "version", "approved", "protected", "authorization", "open_risks", "next_action"}
    missing = required - data.keys()
    if missing:
        raise ValueError(f"missing state fields: {sorted(missing)}")
    if data["phase"] not in PHASES or not isinstance(data["version"], str) or not data["version"]:
        raise ValueError("invalid phase or version")
    if not all(isinstance(data[k], list) for k in ("approved", "protected", "open_risks", "next_action")):
        raise ValueError("state lists required")
    auth = data["authorization"]
    if not isinstance(auth, dict) or not all(isinstance(auth.get(k), list) for k in ("editable", "forbidden")):
        raise ValueError("authorization lists required")
    if not data["next_action"]:
        raise ValueError("empty next_action")
    if "gates" in data and not isinstance(data["gates"], dict):
        raise ValueError("gates must be an object")
    if "creative_replan_required" in data and not isinstance(data["creative_replan_required"], bool):
        raise ValueError("creative_replan_required must be a boolean")
    if "source_gaps" in data and not isinstance(data["source_gaps"], list):
        raise ValueError("source_gaps must be an array")
    if "plan_basis" in data and not isinstance(data["plan_basis"], dict):
        raise ValueError("plan_basis must be an object")
    if "audience_text" in data and not isinstance(data["audience_text"], dict):
        raise ValueError("audience_text must be an object")


def validate_retro(data):
    required = {"issue", "cause", "scope", "evidence", "destination", "status"}
    missing = required - data.keys()
    if missing:
        raise ValueError(f"missing retro fields: {sorted(missing)}")
    if data["cause"] not in CAUSES or data["destination"] not in DESTINATIONS:
        raise ValueError("invalid retro enum")
    if data["scope"] not in {"project", "stage", "cross_project"} or data["status"] not in {"proposed", "verified", "rejected"}:
        raise ValueError("invalid retro scope/status")
    if not isinstance(data["evidence"], list) or not data["evidence"]:
        raise ValueError("retro evidence required")

    if "trigger" in data and data["trigger"] not in TRIGGERS:
        raise ValueError("invalid retro trigger")
    root_cause = data.get("root_cause")
    fix_layer = data.get("fix_layer")
    target_role = data.get("target_role")
    action = data.get("absorption_action")

    if action == "append_text_rule":
        raise ValueError("blind text rule append is forbidden; merge into existing clause or promote to machine check")
    if root_cause is not None and root_cause not in ROOT_CAUSES:
        raise ValueError("invalid root_cause")
    if fix_layer is not None and fix_layer not in FIX_LAYERS:
        raise ValueError("invalid fix_layer")
    if target_role is not None and target_role not in TARGET_ROLES:
        raise ValueError("invalid target_role")
    if action is not None and action not in ABSORPTION_ACTIONS:
        raise ValueError("invalid absorption_action")

    # Enforce anti-bloat, 3-layer root-cause governance, and role routing invariants.
    if root_cause == "execution_miss" or (data["cause"] in {"not_executed", "not_read", "overwritten"} and action is not None):
        if fix_layer == "redline_or_principle":
            raise ValueError(
                "execution_miss cannot be resolved with redline_or_principle; use structure_and_workflow or script_control"
            )
        if action not in EXECUTION_MISS_ACTIONS:
            raise ValueError(
                "execution_miss cannot be resolved by adding prose; use redesign_workflow_or_architecture, promote_to_machine_check, add_card_slot, or fix_manifest_read_path"
            )
    if fix_layer == "script_control" and action is not None and action not in {"promote_to_machine_check", "fix_manifest_read_path"}:
        raise ValueError("script_control fix_layer requires promote_to_machine_check or fix_manifest_read_path")
    if fix_layer == "structure_and_workflow" and action is not None and action not in {
        "redesign_workflow_or_architecture", "add_card_slot", "fix_manifest_read_path", "merge_into_existing_clause"
    }:
        raise ValueError("structure_and_workflow fix_layer must redesign workflow/architecture, add card slot, fix manifest, or refactor existing clause")
    if root_cause == "concrete_pattern_asset":
        if target_role is not None and target_role != "yuan-visual-library":
            raise ValueError("concrete_pattern_asset must route to yuan-visual-library, not director or editing rules")
        if action is not None and action != "store_as_library_asset":
            raise ValueError("concrete_pattern_asset must use store_as_library_asset")
    if root_cause == "new_thinking_dimension":
        if target_role is not None and target_role not in {"yuan-director", "yuan-scriptwriting"}:
            raise ValueError("new_thinking_dimension must route to yuan-director or yuan-scriptwriting")
        if action is not None and action not in {"redesign_workflow_or_architecture", "merge_into_existing_clause", "update_learning_ledger"}:
            raise ValueError("new_thinking_dimension must redesign workflow, merge into existing clause, or update learning ledger")


GATE_TARGETS = ("sample", "batch_production", "full_expansion", "delivery")


def read_plan(data, root):
    basis = data.get("plan_basis")
    if not isinstance(basis, dict) or any(
        not isinstance(basis.get(k), str) or not basis[k].strip()
        for k in ("style", "rhythm", "sources", "narrative")
    ):
        raise ValueError("missing plan_basis")
    style = data.get("gates", {}).get("style_confirmed", {})
    if not isinstance(style, dict) or style.get("artifact") != basis["style"]:
        raise ValueError("style changed since plan_basis")
    name = data.get("director_plan")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("missing director_plan")
    plan = read(root / name)
    if (not isinstance(plan, dict) or plan.get("version") != data["version"]
            or plan.get("plan_basis") != basis):
        raise ValueError("director plan out of date; return to director")
    if (plan.get("contract_version") == 2) != (data.get("workflow_version") == 2):
        raise ValueError("state and director workflow versions disagree")
    if plan.get("contract_version") == 2:
        try:
            if __package__:
                from .validate_director_plan import validate
            else:
                from validate_director_plan import validate
            validate(plan)
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError(f"invalid director v2 contract: {exc}") from exc
        shots = plan.get("segments")
    else:
        shots = plan.get("shots")
    if not isinstance(shots, list) or not shots:
        raise ValueError("empty director plan")
    intents = {}
    for shot in shots:
        key = shot.get("id", shot.get("shot")) if isinstance(shot, dict) else None
        if not isinstance(key, str) or not key.strip() or key in intents:
            raise ValueError("invalid director shot id")
        intent = shot.get("intent")
        if intent is None and plan.get("contract_version") == 2:
            intent = shot.get("audience_change")
        if not isinstance(intent, str) or not intent.strip():
            raise ValueError(f"missing director intent: {key}")
        intents[key] = intent
    return intents


def file_sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_engineering_checks(data, root):
    config = data.get("engineering_checks")
    if not isinstance(config, dict):
        raise ValueError("missing engineering_checks")
    reports = {}
    draft_path = data.get("jianying_draft")
    for name in ("alpha", "timeline_assets", "jianying", "delivery_consistency"):
        entry = config.get(name)
        if not isinstance(entry, dict) or type(entry.get("applicable")) is not bool:
            raise ValueError(f"missing engineering check: {name}")
        if not entry["applicable"]:
            if not isinstance(entry.get("reason"), str) or not entry["reason"].strip():
                raise ValueError(f"missing reason for unused check: {name}")
            if (draft_path and name in ("jianying", "delivery_consistency") and
                    not (name == "delivery_consistency" and data.get("workflow_version") == 2
                         and data.get("delivery_mode","draft") == "draft")):
                raise ValueError(f"draft requires {name}")
            continue
        if not isinstance(entry.get("report"), str) or not entry["report"].strip():
            raise ValueError(f"missing engineering report: {name}")
        report_file = root / entry["report"]
        if file_sha(report_file) != entry.get("report_sha256"):
            raise ValueError(f"engineering report hash mismatch: {name}")
        report = read(report_file)
        if not isinstance(report, dict) or report.get("result") != "pass":
            raise ValueError(f"engineering check not passed: {name}")
        reports[name] = report

    # A report digest alone cannot detect an overwritten movie or source asset.
    current = {}
    if "jianying" in reports:
        if not draft_path:
            raise ValueError("missing jianying_draft")
        if __package__:
            from .snapshot_jianying import snapshot
        else:
            from snapshot_jianying import snapshot
        draft = read(root / draft_path)
        snap = reports["jianying"]
        if data.get("workflow_version") == 2 and (
            not snap.get("render_source_sha256") or snap["render_source_sha256"] != file_sha(root / draft_path)
            or snap.get("mp4_sha256") != file_sha(root / data["creative_review"]["video"])):
            raise ValueError("snapshot does not bind this draft and screening export")
        if snapshot(draft, snap.get("render_source_sha256"), snap.get("mp4_sha256")) != snap:
            raise ValueError("Jianying draft or linked media changed")
        media = {m["id"]: Path(m["path"]).resolve() for m in draft["materials"]["videos"]}
        current = {path: snap["media_sha256"][key] for key, path in media.items()}
        for track in draft["tracks"]:
            label = (track.get("name") or "").strip().upper().split(" ", 1)[0]
            kind = {"V1": "timeline_assets", "V2": "alpha"}.get(label)
            if kind and track.get("type") == "video" and track["segments"]:
                slots = reports.get(kind, {}).get("assets" if kind == "alpha" else "clips", [])
                checked = {Path(item["path"]).resolve() for item in slots}
                if any(media[seg["material_id"]] not in checked for seg in track["segments"]):
                    raise ValueError(f"incomplete {kind} coverage")
    for name, key in (("alpha", "assets"), ("timeline_assets", "clips")):
        if name not in reports:
            continue
        report = reports[name]
        if not isinstance(report.get(key), list) or not report[key]:
            raise ValueError(f"empty {name} report")
        if name == "timeline_assets":
            if report.get("manifest_sha256") != file_sha(report["manifest"]):
                raise ValueError("timeline manifest changed")
            if draft_path and report.get("draft_sha256") != file_sha(root / draft_path):
                raise ValueError("timeline not checked against current draft")
        for item in report[key]:
            path = Path(item["path"]).resolve()
            actual = current.get(path) if draft_path else file_sha(path)
            if not actual or item.get("result") != "pass" or item.get("sha256") != actual:
                raise ValueError(f"stale {name} asset: {path.name}")
            if name == "alpha" and (item.get("violations") or item.get("unverified")
                                    or not item.get("low_alpha_pixels")):
                raise ValueError("incomplete alpha scan")
    if "delivery_consistency" in reports:
        pair = reports["delivery_consistency"]
        snap = reports.get("jianying", {})
        if (not pair.get("frames") or any(f.get("result") != "pass" for f in pair["frames"])
                or pair.get("snapshot_sha256") != config["jianying"].get("report_sha256")
                or not pair.get("render_source_sha256")
                or pair["render_source_sha256"] != snap.get("render_source_sha256")
                or pair.get("mp4_sha256") != snap.get("mp4_sha256")
                or pair.get("mp4_sha256") != file_sha(root / data["creative_review"]["video"])):
            raise ValueError("dual delivery evidence does not match screened movie and draft")
    return {name: "pass" if name in reports else "not_applicable" for name in config}


def check_gate(data, target, state_path=None):
    validate_state(data)
    if target not in GATE_TARGETS:
        raise ValueError(f"unknown gate target: {target}")
    root = Path(state_path).resolve().parent if state_path else Path.cwd()
    gates = data.get("gates", {})
    v2 = data.get("workflow_version")==2
    required = ["style_confirmed"]
    if target != "sample":
        required.extend(["storyboard_confirmed", "keyframe_sample_confirmed"])
    if target in ("full_expansion", "delivery"):
        required.append("opening_sample_confirmed")
    missing, passed = [], []
    known = {}
    try:
        known = read_plan(data, root)
        passed.append("plan_basis")
    except (ValueError, TypeError, OSError, KeyError, AttributeError) as exc:
        missing.append({"gate": "plan_basis", "reason": str(exc), "next_phase": "director"})

    bindings = {}
    if data.get("creative_replan_required"):
        bindings["creative_replan_confirmed"] = data.get("plan_basis")
    if data.get("source_gaps"):
        scope = data.get("sample_segments") if v2 and target=="sample" else None
        # Only an identified, unrelated segment may be skipped for a partial sample.
        gaps = list(data["source_gaps"])
        if scope:
            def relevant(gap):
                name = gap.get("segment_id") if isinstance(gap, dict) else gap
                return not isinstance(name, str) or name not in known or name in scope
            gaps = [gap for gap in gaps if relevant(gap)]
        if gaps:
            bindings["source_gap_resolved"] = gaps

    for name in [*required, *bindings]:
        entry = gates.get(name)
        fields = ("evidence", "range" if name == "opening_sample_confirmed" else "artifact")
        if not isinstance(entry, dict) or entry.get("confirmed") is not True:
            missing.append({"gate": name, "reason": "not_confirmed"})
        elif any(not isinstance(entry.get(f), str) or not entry[f].strip() for f in fields):
            missing.append({"gate": name, "reason": "missing_evidence_or_reference"})
        elif name in bindings and entry.get("basis") != bindings[name]:
            missing.append({"gate": name, "reason": "missing_or_stale_basis"})
        else:
            passed.append(name)

    if v2 and "plan_basis" in passed:
        if __package__:
            from .verify_build import verify as verify_build
        else:
            from verify_build import verify as verify_build
        try:
            verify_build(data,root,target)
            passed.append("build_v2")
        except (ValueError, TypeError, OSError, KeyError, AttributeError, IndexError,
                subprocess.SubprocessError, ArithmeticError) as exc:
            missing.append({"gate":"build_v2","reason":str(exc),"next_phase":
                            "engineering" if target=="delivery" else "director"})

    if target == "delivery" or (not v2 and target != "sample"):
        if not v2 and ("phase_handoffs" in data or "visual_execution_plan" in data):
            try:
                if __package__:
                    from .phase_handoff import verify
                else:
                    from phase_handoff import verify
                verify(data, root)
                passed.append("phase_handoffs")
            except (ValueError, TypeError, OSError, KeyError, AttributeError) as exc:
                missing.append({"gate": "phase_handoffs", "reason": str(exc), "next_phase": "packaging"})

        # A boolean or an arbitrary path is never proof of an independent review.
        if __package__:
            from .check_creative_review import verify_release
        else:
            from check_creative_review import verify_release
        try:
            creative = gates.get("creative_review_confirmed", {})
            if not isinstance(creative, dict) or creative.get("confirmed") is False:
                raise ValueError("not_confirmed")
            verify_release(data, root, final=target == "delivery")
            passed.append("creative_review_confirmed")
        except (ValueError, TypeError, OSError, KeyError, AttributeError) as exc:
            missing.append({"gate": "creative_review_confirmed", "reason": str(exc),
                            "next_phase": "creative_review"})

        entry = gates.get("engineering_confirmed")
        if not isinstance(entry, dict) or entry.get("confirmed") is not True:
            missing.append({"gate": "engineering_confirmed", "reason": "not_confirmed",
                            "next_phase": "engineering"})
        else:
            try:
                verify_engineering_checks(data, root)
                passed.append("engineering_confirmed")
            except (ValueError, TypeError, OSError, KeyError, AttributeError) as exc:
                missing.append({"gate": "engineering_confirmed", "reason": str(exc),
                                "next_phase": "engineering"})

        entry = gates.get("audience_text_confirmed")
        audience = data.get("audience_text", {})
        if not isinstance(entry, dict) or entry.get("confirmed") is not True:
            missing.append({"gate": "audience_text_confirmed", "reason": "not_confirmed",
                            "next_phase": "packaging"})
        elif not isinstance(audience, dict) or not isinstance(audience.get("source"), str) or not isinstance(audience.get("report"), str):
            missing.append({"gate": "audience_text_confirmed", "reason": "missing_source_or_report",
                            "next_phase": "packaging"})
        else:
            try:
                if __package__:
                    from .check_audience_text import verify_report
                else:
                    from check_audience_text import verify_report
                for item in [audience, *audience.get("additional", [])]:
                    verify_report(root / item["report"], root / item["source"])
                passed.append("audience_text_confirmed")
            except (ValueError, TypeError, OSError, KeyError, AttributeError) as exc:
                missing.append({"gate": "audience_text_confirmed", "reason": str(exc),
                                "next_phase": "packaging"})

    return dict(result="fail" if missing else "pass", target=target, version=data["version"],
                passed_gates=passed, missing_gates=missing)


def main():
    parser = argparse.ArgumentParser(description="Validate project_state, retro records, or production gates.")
    parser.add_argument("mode", choices=["state", "retro", "gate"])
    parser.add_argument("file", type=Path)
    parser.add_argument("--target", choices=GATE_TARGETS, default="batch_production")
    args = parser.parse_args()
    data = read(args.file)
    if args.mode == "state":
        validate_state(data)
        print("valid")
        return
    if args.mode == "retro":
        validate_retro(data)
        print("valid")
        return
    report = check_gate(data, args.target, args.file)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["result"] == "pass" else 1)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"invalid: {exc}", file=sys.stderr)
        raise SystemExit(2)
