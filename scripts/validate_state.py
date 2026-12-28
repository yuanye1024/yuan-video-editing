"""Validate project state, retro/evolution routing records, and production gates."""
import argparse
import json
import sys
from pathlib import Path

if __package__:
    from .check_revision import read
else:
    from check_revision import read

PHASES = {"rough", "director", "motion", "motion_design", "edit", "engineering", "revision",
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
TARGET_ROLES = {
    "yuan-director", "yuan-video-editing", "yuan-visual-library",
    "yuan-scriptwriting", "harness_script", "project_state_or_07",
}
ABSORPTION_ACTIONS = {
    "promote_to_machine_check", "add_card_slot", "fix_manifest_read_path",
    "merge_into_existing_clause", "store_as_library_asset",
    "update_material_pool", "update_learning_ledger", "retire_scaffold", "keep_in_case",
}
EXECUTION_MISS_ACTIONS = {"promote_to_machine_check", "add_card_slot", "fix_manifest_read_path"}


def validate_state(data):
    if not isinstance(data, dict):
        raise ValueError("state must be an object")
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
    target_role = data.get("target_role")
    action = data.get("absorption_action")

    if action == "append_text_rule":
        raise ValueError("blind text rule append is forbidden; merge into existing clause or promote to machine check")
    if root_cause is not None and root_cause not in ROOT_CAUSES:
        raise ValueError("invalid root_cause")
    if target_role is not None and target_role not in TARGET_ROLES:
        raise ValueError("invalid target_role")
    if action is not None and action not in ABSORPTION_ACTIONS:
        raise ValueError("invalid absorption_action")

    # Enforce anti-bloat and role routing invariants when evolution fields are supplied.
    if root_cause == "execution_miss" or (data["cause"] in {"not_executed", "not_read", "overwritten"} and action is not None):
        if action not in EXECUTION_MISS_ACTIONS:
            raise ValueError(
                "execution_miss cannot be resolved by adding prose; use promote_to_machine_check, add_card_slot, or fix_manifest_read_path"
            )
    if root_cause == "concrete_pattern_asset":
        if target_role is not None and target_role != "yuan-visual-library":
            raise ValueError("concrete_pattern_asset must route to yuan-visual-library, not director or editing rules")
        if action is not None and action != "store_as_library_asset":
            raise ValueError("concrete_pattern_asset must use store_as_library_asset")
    if root_cause == "new_thinking_dimension":
        if target_role is not None and target_role not in {"yuan-director", "yuan-scriptwriting"}:
            raise ValueError("new_thinking_dimension must route to yuan-director or yuan-scriptwriting")
        if action is not None and action not in {"merge_into_existing_clause", "update_learning_ledger"}:
            raise ValueError("new_thinking_dimension must merge into existing clause or learning ledger")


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
    shots = plan.get("shots")
    if not isinstance(shots, list) or not shots:
        raise ValueError("empty director plan")
    intents = {}
    for shot in shots:
        key = shot.get("id", shot.get("shot")) if isinstance(shot, dict) else None
        if not isinstance(key, str) or not key.strip() or key in intents:
            raise ValueError("invalid director shot id")
        intent = shot.get("intent")
        if not isinstance(intent, str) or not intent.strip():
            raise ValueError(f"missing director intent: {key}")
        intents[key] = intent
    return intents


def check_gate(data, target, state_path=None):
    validate_state(data)
    if target not in GATE_TARGETS:
        raise ValueError(f"unknown gate target: {target}")
    root = Path(state_path).resolve().parent if state_path else Path.cwd()
    gates = data.get("gates", {})
    required = ["style_confirmed"]
    if target != "sample":
        required.extend(["storyboard_confirmed", "keyframe_sample_confirmed"])
    if target in ("full_expansion", "delivery"):
        required.append("opening_sample_confirmed")
    bindings = {}
    if data.get("creative_replan_required"):
        bindings["creative_replan_confirmed"] = data.get("plan_basis")
    if data.get("source_gaps"):
        bindings["source_gap_resolved"] = data["source_gaps"]

    missing, passed = [], []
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

    try:
        read_plan(data, root)
        passed.append("plan_basis")
    except (ValueError, TypeError, OSError) as exc:
        missing.append({"gate": "plan_basis", "reason": str(exc), "next_phase": "director"})

    if target != "sample":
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
