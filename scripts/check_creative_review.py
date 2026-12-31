"""Issue and verify the engineering -> blind observation -> comparison handoff."""
import argparse
import hashlib
import json
import math
import shlex
import subprocess
from pathlib import Path

if __package__:
    from . import accept_restart, check_context, check_restart, context_manifest, prepare_restart
    from .check_revision import read, digest
    from .check_visual_review import validate_record
    from .prepare_visual_review import probe
    from .validate_state import check_gate, read_plan, validate_state
else:
    import accept_restart, check_context, check_restart, context_manifest, prepare_restart
    from check_revision import read, digest
    from check_visual_review import validate_record
    from prepare_visual_review import probe
    from validate_state import check_gate, read_plan, validate_state


CHECK_NAMES = ("narrative", "silent_visual", "source_evidence", "repetition", "playback")
write_new = accept_restart.write_new
file_hash = check_restart.state_hash


def text(value):
    return isinstance(value, str) and bool(value.strip())


def media_hash(path):
    with path.open("rb") as stream:
        result = hashlib.sha256()
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(part)
    return result.hexdigest()


def match(actual, expected, label):
    if digest(actual) != digest(expected):
        raise ValueError(f"{label} mismatch")


def validate(record, template, files):
    """Validate observations and exact frozen scope, never aesthetics."""
    if not isinstance(record, dict):
        raise ValueError("missing review record")
    for key in ("review_version", "project_version", "video_sha256", "resume_sha256", "blind_sha256"):
        match(record.get(key), template[key], key)
    for name in CHECK_NAMES:
        item = record["checks"][name]
        if item.get("status") != "pass" or not text(item.get("evidence")):
            raise ValueError(f"{name}: missing or unsuccessful check")
    playback = record["checks"]["playback"]
    speed = playback.get("speed")
    if playback.get("continuous") is not True or type(speed) not in (int, float) or speed != 1:
        raise ValueError("continuous playback at original speed required")
    rows = record.get("ranges")
    if not isinstance(rows, list) or len(rows) != len(template["ranges"]):
        raise ValueError("incomplete review scope")
    for row, target in zip(rows, template["ranges"]):
        for key in ("id", "start", "end", "expected", "observed"):
            match(row.get(key), target[key], f"{target['id']}:{key}")
        if row.get("status") != "pass" or not text(row.get("evidence")):
            raise ValueError(f"{target['id']}: missing or unsuccessful observation")
    if record.get("status") != "pass":
        raise ValueError("creative review not passed")
    context = check_context.check(files, record)
    if context["result"] != "pass":
        raise ValueError(f"review reads outside scope or missing: {context['extra']} / {context['missing']}")


class Review:
    def __init__(self, data, root):
        validate_state(data)
        config = data.get("creative_review")
        if not isinstance(config, dict) or config.get("kind") not in ("sample", "final"):
            raise ValueError("missing creative_review configuration")
        self.kind = config["kind"]
        self.root = root
        self.data = data
        self.intents = read_plan(data, root)
        if data.get("workflow_version")==2:
            if __package__:
                from .verify_build import expand
            else:
                from verify_build import expand
            self.intents=expand(read(root/data["director_plan"]),read(root/data["visual_execution_plan"]))
        for key in ("video", "manifest", "bundle"):
            if not text(config.get(key)):
                raise ValueError(f"missing creative_review.{key}")
        self.video = (root / config["video"]).resolve()
        self.manifest_path = (root / config["manifest"]).resolve()
        self.folder = (root / config["bundle"]).resolve()
        self.state = self.folder / "state.json"
        self.restart = self.folder / "restart.json"
        self.resume = self.folder / "resume.json"
        self.blind = self.folder / "blind.json"
        self.report = self.folder / "review.json"
        self.seal_path = self.folder / "seal.json"
        self.manifest = read(self.manifest_path)
        self.card = context_manifest.build("creative_review")["modules"][0]["path"]
        self.media_sha = media_hash(self.video)
        self.scope, pictures = self._scope()
        self.files = dict(modules=[self.card, str(self.blind), str(self.report), str(self.video),
                                   *(r["sheet"] for r in self.scope)], optional=pictures)
        # Bind the work, not later navigation or human approvals written after screening.
        self.binding = digest({
            "review": config, "plan": file_hash(root / data["director_plan"]),
            "basis": data["plan_basis"], "video": self.media_sha,
            **({"packaging": file_hash(root / data["visual_execution_plan"])}
               if "visual_execution_plan" in data else {}),
            "manifest": file_hash(self.manifest_path), "source_gaps": data.get("source_gaps", []),
            "replan": data.get("creative_replan_required", False),
            "card": file_hash(self.card),
        })

    def _scope(self):
        manifest = self.manifest
        match(manifest["project_version"], self.data["version"], "project version")
        match(manifest["video_sha256"], self.media_sha, "movie hash")
        try:
            fps, count, _, _ = probe(self.video)
        except (subprocess.CalledProcessError, ZeroDivisionError, IndexError) as exc:
            raise ValueError("cannot verify movie timing") from exc
        match(manifest["frame_count"], count, "frame count")
        match(manifest["scope"], [0, count], "whole export required")
        if not math.isclose(manifest["fps"], fps, rel_tol=1e-9):
            raise ValueError("frame rate mismatch")
        rows, optional, seen, cursor = [], [], set(), 0
        images = {}
        for i, item in enumerate(manifest["ranges"], 1):
            key = item["id"]
            if not text(key) or key in seen or key not in self.intents:
                raise ValueError("duplicate or unknown shot")
            seen.add(key)
            start, end = item["start_frame"], item["end_frame"]
            if type(start) is not int or type(end) is not int or start != cursor or not start < end <= count:
                raise ValueError("non-contiguous shot scope")
            cursor = end
            match([item["start"], item["end"]], [start / fps, end / fps], "shot times")
            if "intent" in item["target"]:
                match(item["target"]["intent"], self.intents[key], "shot intent")
            paths = {}
            for name, suffix in (("sheet", "overview.jpg"), ("detail", "detail.jpg"), ("crop", "crop.png")):
                if name != "sheet" and name not in item:
                    continue
                match(item[name], f"{i:03}_{suffix}", "evidence file")
                path = self.manifest_path.parent / item[name]
                if path.is_symlink() or not path.is_file():
                    raise ValueError("invalid visual evidence")
                images[item[name]] = file_hash(path)
                paths[name] = str(path)
                if name != "sheet":
                    optional.append(str(path))
            rows.append(dict(id=key, start=item["start"], end=item["end"], sheet=paths["sheet"]))
        if cursor != count or (self.kind == "final" and seen != set(self.intents)):
            raise ValueError("incomplete movie or director scope")
        match(manifest.get("image_sha256"), images, "evidence images, regenerate pack")
        return rows, optional

    def _snapshot(self):
        frozen = {k: self.data[k] for k in ("version", "protected", "authorization")}
        return dict(frozen, phase=self.data["phase"], approved=self.data["approved"],
                    open_risks=[], next_action=["blind review"], review_binding=self.binding)

    def prepare(self):
        if self.data["phase"] not in ("edit", "engineering", "revision"):
            raise ValueError("start from engineering or revision")
        if self.data.get("workflow_version") != 2 and ("phase_handoffs" in self.data or "visual_execution_plan" in self.data):
            if __package__:
                from .phase_handoff import verify
            else:
                from phase_handoff import verify
            verify(self.data, self.root, live=self.data["phase"] != "revision")
        if not prepare_restart.runtime_id():
            raise ValueError("source runtime session unavailable")
        self.folder.mkdir(parents=True, exist_ok=False)
        write_new(self.state, dict(self._snapshot(), source_runtime_session=prepare_restart.runtime_id()))
        handoff = prepare_restart.build(
            self.state, "phase_change", "isolated screening", "engineering",
            ["blind review"], self.files["modules"] + self.files["optional"], [],
            next_phase="creative_review")
        write_new(self.restart, handoff)
        self._check_handoff()
        return dict(action="restart", freshContext=True, card=self.card, next="accept")

    def _check_handoff(self):
        frozen = read(self.state)
        handoff = read(self.restart)
        current = self._snapshot()
        if frozen["phase"] not in ("edit", "engineering", "revision"):
            raise ValueError("invalid source phase")
        # Later approval may add an entry, but cannot revoke an earlier one.
        if any(item not in current["approved"] for item in frozen["approved"]):
            raise ValueError("approval removed")
        current.update(phase=frozen["phase"], approved=frozen["approved"],
                       source_runtime_session=handoff["source_runtime_session"])
        match(frozen, current, "review basis or evidence")
        checked = check_restart.check(handoff, self.state)
        if checked["result"] != "ready":
            raise ValueError(checked["error"])
        match(handoff["next_phase"], "creative_review", "review phase")
        match(handoff["trigger"], "phase_change", "handoff trigger")
        match(handoff["allowed_reads"], self.files["modules"] + self.files["optional"], "allowed reads")

    def accept(self):
        self._check_handoff()
        write_new(self.resume, accept_restart.build(self.restart, self.state))
        # Only neutral shot numbers and numbered sheets. Do not expose the plan or filename.
        write_new(self.blind, [dict(number=i, sheet=row["sheet"], observed="")
                               for i, row in enumerate(self.scope, 1)])
        return dict(blind=str(self.blind), next="reveal")

    def _template(self, live):
        self._check_handoff()
        accept_restart.verify(self.resume, self.state, self.restart, live=live)
        blind = read(self.blind)
        if not isinstance(blind, list) or len(blind) != len(self.scope):
            raise ValueError("incomplete blind observation")
        ranges = []
        for i, (entry, shot) in enumerate(zip(blind, self.scope), 1):
            if entry["number"] != i or entry["sheet"] != shot["sheet"] or not text(entry["observed"]):
                raise ValueError(f"incomplete blind observation {i}")
            ranges.append(dict(id=shot["id"], start=shot["start"], end=shot["end"],
                               observed=entry["observed"], expected=self.intents[shot["id"]],
                               status="pending", evidence=""))
        checks = {name: dict(status="pending", evidence="") for name in CHECK_NAMES}
        checks["playback"].update(continuous=False, speed=None)
        return dict(review_version="creative-v1", project_version=self.data["version"],
                    video_sha256=self.media_sha, resume_sha256=file_hash(self.resume),
                    blind_sha256=file_hash(self.blind), ranges=ranges, status="pending",
                    checks=checks, loaded_files=[])

    def reveal(self):
        template = self._template(live=True)
        write_new(self.folder / "observations.json", dict(blind=template["blind_sha256"],
                                                        resume=template["resume_sha256"]))
        write_new(self.report, template)
        return dict(report=str(self.report), movie=str(self.video),
                    optional_images=self.files["optional"], next="seal")

    def _seal_data(self, live):
        template = self._template(live)
        match(read(self.folder / "observations.json"),
              dict(blind=template["blind_sha256"], resume=template["resume_sha256"]), "blind lock")
        validate(read(self.report), template, self.files)
        return dict(report_sha256=file_hash(self.report), binding=self.binding,
                    resume_sha256=template["resume_sha256"], video_sha256=self.media_sha)

    def seal(self):
        write_new(self.seal_path, self._seal_data(live=True))
        return self.verify()

    def verify(self):
        for action, path in (("prepare", self.restart), ("accept", self.resume),
                             ("reveal", self.report), ("seal", self.seal_path)):
            if not path.is_file():
                raise ValueError(f"missing creative review step: {action}")
        match(read(self.seal_path), self._seal_data(live=False), "sealed review")
        return dict(result="pass", scope="creative_review_only", kind=self.kind,
                    shots=len(self.scope), video_sha256=self.media_sha)


def verify_release(data, root, final):
    review = Review(data, root)
    if review.kind != ("final" if final else "sample"):
        raise ValueError("wrong screening kind")
    review.verify()
    if final:
        record = read(review.manifest_path.parent / "review_record.json")
        result = validate_record(record, data["version"], review.manifest)
        if result["result"] != "pass":
            raise ValueError("visual/playback review: " + result["result"])


def run(action, state_path):
    state_path = Path(state_path).resolve()
    data = read(state_path)
    gate = check_gate(data, "sample", state_path)
    if gate["result"] != "pass":
        raise ValueError(f"preflight failed: {gate['missing_gates']}")
    review = Review(data, state_path.parent)
    result = getattr(review, action)()
    if action == "prepare":
        command = shlex.join(["python3", str(Path(__file__).resolve()), "accept", str(state_path)])
        result["handoff"] = dict(mode="queue", freshContext=True, message=(
            f"独立审片。只读 {review.card}，按卡执行。状态交给脚本核对，不展开。\n{command}"))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "accept", "reveal", "seal", "verify"))
    parser.add_argument("state", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.action, args.state), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({"result": "blocked", "error": str(exc)}, ensure_ascii=False))
        raise SystemExit(1)
