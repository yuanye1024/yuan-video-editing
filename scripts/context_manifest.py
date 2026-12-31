"""Build a minimal, measurable rule-loading manifest for one editing phase."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).parents[1]
HEALTH = "cards/context_health.md"
PHASES = {
    "bootstrap": ["SKILL.md", "references/00-执行入口.md"],
    "rough": [HEALTH, "references/01-粗剪规则.md"],
    "director": [HEALTH, "cards/director.md", "cards/evidence_retrieval.md", "yuan-director/SKILL.md"],
    "motion_design": [HEALTH, "cards/motion_design.md"],
    "packaging": [HEALTH, "cards/packaging.md"],
    "engineering": [HEALTH, "cards/edit.md", "cards/engineering_gates.md"],
    "revision": [HEALTH, "cards/revision.md"],
    "creative_review": ["cards/creative_review.md"],
    "acceptance": [HEALTH, "cards/review.md"],
    "evolve": [HEALTH, "cards/evolve.md"],
}
for alias, phase in {"motion": "motion_design", "edit": "engineering", "review": "acceptance"}.items():
    PHASES[alias] = PHASES[phase]

def build(phase, project_state=None):
    if phase not in PHASES:
        raise ValueError(f"unknown phase {phase}")
    paths = [ROOT / p for p in PHASES[phase]]
    if project_state and phase == "creative_review":
        raise ValueError("creative review receives a blind sheet, not project state")
    if project_state:
        state = Path(project_state).resolve()
        if not state.is_file():
            raise ValueError(f"missing project state {state}")
        if json.loads(state.read_text()).get("workflow_version", 1) == 2:
            paths = [path for path in paths if path != ROOT / HEALTH]
        paths.append(state)
    entries = []
    for path in paths:
        if not path.is_file():
            raise ValueError(f"missing module {path}")
        text = path.read_text()
        entries.append(dict(path=str(path), lines=text.count("\n") + 1,
                            chars=len(text), bytes=len(text.encode())))
    return dict(phase=phase, project_state=bool(project_state), modules=entries,
                total_lines=sum(x["lines"] for x in entries),
                total_chars=sum(x["chars"] for x in entries),
                total_bytes=sum(x["bytes"] for x in entries),
                policy="phase_allowlist_only")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=sorted(PHASES))
    parser.add_argument("--project-state", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.phase, args.project_state), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
