"""Real FFmpeg test media, simulated runtime IDs and observations in temporary projects."""
import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

from scripts.check_creative_review import run
from scripts.check_audience_text import inspect
from scripts.prepare_visual_review import prepare


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False))


def session(name):
    return patch.dict(os.environ, {"CODEX_SESSION_ID": name})


def make_project(path, state, kind="sample"):
    root = path.parent
    state.update(
        plan_basis=dict(style=state["gates"]["style_confirmed"]["artifact"], rhythm="留气",
                        sources="capture-v2", narrative="先提问题"),
        director_plan="plan.json",
        creative_review=dict(kind=kind, video="clip.mp4", manifest="pack/manifest.json", bundle="qa"),
        audience_text=dict(source="visible_text.json", report="audience_text.report.json"),
        engineering_checks={
            name: {"applicable": False, "reason": "standalone test video"} for name in ("alpha", "timeline_assets", "jianying", "delivery_consistency")
        },
    )
    shots = [dict(id="S01", start=0, end=0.5, intent="隐藏的导演意图"),
             dict(id="S02", start=0.5, end=1, intent="核对结果")]
    plan = dict(version=state["version"], plan_basis=state["plan_basis"], shots=shots)
    save(root / "plan.json", plan)
    save(root / "visible_text.json", {"texts": ["真实页面与结果"]})
    save(root / "audience_text.report.json", inspect(root / "visible_text.json"))
    state["gates"]["audience_text_confirmed"] = {
        "confirmed": True, "evidence": "synthetic audience text scan",
        "artifact": "audience_text.report.json",
    }
    state["gates"]["engineering_confirmed"] = {
        "confirmed": True, "evidence": "synthetic engineering checks",
        "artifact": "engineering_checks",
    }
    save(path, state)
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=160x120:rate=10:duration=1", "-c:v", "libx264",
                    str(root / "clip.mp4")], check=True)
    prepare(root / "clip.mp4", plan, state["version"], root / "pack")


def folder(path):
    return path.parent / json.loads(path.read_text())["creative_review"]["bundle"]


def observe(path):
    blind = folder(path) / "blind.json"
    rows = json.loads(blind.read_text())
    for row in rows:
        row["observed"] = "测试图变化 " + str(row["number"])
    save(blind, rows)


def fill(path):
    report = folder(path) / "review.json"
    data = json.loads(report.read_text())
    data["status"] = "pass"
    data["checks"]["playback"].update(continuous=True, speed=1)
    for item in [*data["checks"].values(), *data["ranges"]]:
        item.update(status="pass", evidence="synthetic test observation")
    card = Path(__file__).resolve().parents[1] / "cards/creative_review.md"
    screening = json.loads(path.read_text())["creative_review"]
    pack = (path.parent / screening["manifest"]).parent
    data["loaded_files"] = [str(p.resolve()) for p in (
        card, folder(path) / "blind.json", report, path.parent / screening["video"],
        *sorted(pack.glob("*_overview.jpg")))]
    save(report, data)
    return data


def screen(path):
    with session("engineer"):
        run("prepare", path)
    with session("screening"):
        run("accept", path)
        observe(path)
        run("reveal", path)
        fill(path)
        run("seal", path)
