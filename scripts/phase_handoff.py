"""Prepare minimal packaging/engineering handoffs, then verify real runtime receipts."""
import argparse
import json
import shlex
from pathlib import Path

if __package__:
    from . import accept_restart, check_context, context_manifest, prepare_restart
    from .check_restart import state_hash
    from .check_revision import read
    from .validate_state import read_plan, validate_state
else:
    import accept_restart, check_context, context_manifest, prepare_restart
    from check_restart import state_hash
    from check_revision import read
    from validate_state import read_plan, validate_state


ARTIFACT = {"packaging": "director_plan", "engineering": "visual_execution_plan"}


def scope(state, root, phase):
    validate_state(state)
    intents = read_plan(state, root)
    config = state["phase_handoffs"][phase]
    if not config.get("bundle") or not isinstance(config.get("inputs", []), list):
        raise ValueError("missing phase bundle or invalid inputs")
    folder = (root / config["bundle"]).resolve()
    artifact = (root / state[ARTIFACT[phase]]).resolve()
    if phase == "engineering":
        plan = read(artifact)
        shots = plan["shots"]
        if (plan["version"] != state["version"] or not shots or
                len({shot["id"] for shot in shots}) != len(shots) or
                any(intents.get(shot["id"]) != shot["intent"] for shot in shots)):
            raise ValueError("packaging changed director intent, version or shot IDs")
    modules = [item["path"] for item in context_manifest.build(phase)["modules"]]
    paths = [artifact] + [(root / p).resolve() for p in config.get("inputs", [])]
    forbidden = set(context_manifest.PHASES["engineering" if phase == "packaging" else "packaging"])
    forbidden -= set(context_manifest.PHASES[phase])
    if phase == "engineering":
        forbidden.add(str((root / state["director_plan"]).resolve()))
    if set(paths) & {(context_manifest.ROOT / p).resolve() for p in forbidden}:
        raise ValueError("input outside phase")
    frozen = {k: state[k] for k in ("version", "authorization", "protected", "approved")}
    frozen.update(phase=state["phase"], open_risks=config.get("risks", []),
                  next_action=[f"execute {phase}"], target=phase,
                  files={str(p): state_hash(p) for p in modules + paths})
    return folder, frozen


def prepare(state_path, phase):
    state_path = Path(state_path).resolve()
    data = read(state_path)
    if not prepare_restart.runtime_id():
        raise ValueError("source runtime session unavailable")
    if phase == "engineering":
        verify(data, state_path.parent, "packaging", live=True)
    folder, frozen = scope(data, state_path.parent, phase)
    if str(state_path) in frozen["files"]:
        raise ValueError("do not forward full project state")
    if data["phase"] == phase:
        raise ValueError("use ordinary restart for the same phase")
    folder.mkdir(parents=True, exist_ok=False)
    state = folder / "state.json"
    accept_restart.write_new(state, dict(frozen, state_for_commands=str(state_path)))
    record = prepare_restart.build(state, "phase_change", "phase handoff", data["phase"],
                                   frozen["next_action"], list(frozen["files"]), [], phase)
    accept_restart.write_new(folder / "restart.json", record)
    command = shlex.join(["python3", str(Path(__file__).resolve()), "accept", str(folder)])
    return dict(action="restart", handoff=dict(mode="queue", freshContext=True,
                message=f"执行 {phase}。先运行下列命令，只读返回的材料。state_for_commands 仅交给脚本。完成后将实际读取清单写到指定路径。\n{command}"))


def check_files(folder):
    state = read(folder / "state.json")
    restart = read(folder / "restart.json")
    if (restart["next_phase"] != state["target"] or list(state["files"]) != restart["allowed_reads"]
            or any(state_hash(path) != sha for path, sha in state["files"].items())):
        raise ValueError("phase content or read scope changed")
    return state


def accept(folder):
    folder = Path(folder).resolve()
    state = check_files(folder)
    receipt = accept_restart.build(folder / "restart.json", folder / "state.json")
    project = Path(state["state_for_commands"])
    expected_folder, expected = scope(read(project), project.parent, state["target"])
    if expected_folder != folder or dict(expected, state_for_commands=str(project)) != state:
        raise ValueError("project changed before receipt")
    if state["target"] == "engineering":
        previous = verify(read(project), project.parent, "packaging")
        if previous["source_runtime_session"] == receipt["runtime_session_id"]:
            raise ValueError("director session cannot receive engineering")
    accept_restart.write_new(folder / "resume.json", receipt)
    return dict(result="ready", phase=state["target"], version=state["version"],
                state_for_commands=state["state_for_commands"],
                allowed_reads=list(state["files"]), approved=state["approved"],
                protected=state["protected"], authorization=state["authorization"],
                open_risks=state["open_risks"], loaded_record=str(folder / "loaded.json"),
                record_format={"loaded_files": ["absolute paths actually read"]})


def verify(data, root, phase="engineering", live=False):
    folder, expected = scope(data, root, phase)
    actual = check_files(folder)
    actual.pop("state_for_commands")
    expected["phase"] = actual["phase"]
    if any(x not in expected["approved"] for x in actual["approved"]):
        raise ValueError("approval removed")
    expected["approved"] = actual["approved"]
    if expected != actual:
        raise ValueError("stale phase handoff")
    receipt = accept_restart.verify(folder / "resume.json", folder / "state.json",
                                    folder / "restart.json", live=live)
    reads = check_context.check({"modules": list(actual["files"])}, read(folder / "loaded.json"))
    if reads["result"] != "pass":
        raise ValueError(f"phase reads invalid: {reads['missing']} / {reads['extra']}")
    if phase == "engineering":
        previous = verify(data, root, "packaging")
        if (previous["runtime_session_id"] != receipt["source_runtime_session"] or
                previous["source_runtime_session"] == receipt["runtime_session_id"]):
            raise ValueError("phase sessions not isolated")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "accept", "verify"))
    parser.add_argument("path", type=Path)
    parser.add_argument("phase", choices=tuple(ARTIFACT), nargs="?")
    args = parser.parse_args()
    try:
        if args.action == "accept":
            result = accept(args.path)
        elif args.action == "prepare":
            result = prepare(args.path, args.phase)
        else:
            verify(read(args.path), args.path.resolve().parent, args.phase or "engineering")
            result = dict(result="pass")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, AttributeError, TypeError) as exc:
        print(json.dumps({"result": "blocked", "error": str(exc)}, ensure_ascii=False))
        raise SystemExit(1)
