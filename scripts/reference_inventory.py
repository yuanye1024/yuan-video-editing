"""Inventory only identified external works, their breakdowns and imported drafts."""

import hashlib
import json
import re
import subprocess
from pathlib import Path

if __package__:
    from .scan_reference_inputs import OWN_EPISODE_RE, scan
else:
    from scan_reference_inputs import OWN_EPISODE_RE, scan

PUBLIC = Path.home() / "YuanWork/自媒体工作夹/公共素材"
OUTPUT = PUBLIC / "视觉素材库/编排库"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def probe(path):
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height,avg_frame_rate",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        check=True,
    )
    info = json.loads(r.stdout)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    return dict(
        video,
        seconds=float(info["format"]["duration"]),
        audio=any(s["codec_type"] == "audio" for s in info["streams"]),
    )


def trusted(path, root):
    if path.absolute() != path.resolve() or not path.is_relative_to(root):
        return False
    return not any(
        OWN_EPISODE_RE.search(part) or re.search("小袁|本人成片|我的成片|发布版|纸条搭档", part)
        for part in path.relative_to(root).parts
    )


def sources(public, home):
    archive = public.parent / "参考视频"
    styles = public / "动画风格库"
    study = public / "风格研究"
    refs = styles / "剪辑参考"
    cap = home / "Movies/Captae"
    analysis = home / ".t3/projects/versional-build/style-analysis"
    for key, rel in [
        ("Muse", "TzFilm/2026-10-16-Muse"),
        ("GrokBot", "TzFilm/2026-10-17-GrokBot"),
        ("老洪", "废话老洪/GitHub工具-MG"),
    ]:
        base = study / rel
        yield key, base, "reference.mp4", [base / "source.json", *base.glob("*/transcription.srt")]
    for key, author, folder, pattern in [
        ("柱子哥横评", "柱子哥TzFilm", archive / "柱子哥TzFilm", "2034赞_锐评*.mp4"),
        ("大肥鱼", "WorkFisher", archive / "WorkFisher", "36930赞_DeepSeek*.mp4"),
        (
            "发发华选题",
            "发发华",
            refs / "light-editorial/source",
            "做自媒体请尽快搭建自己的爆款选题体系_发发华.mp4",
        ),
    ]:
        yield key, folder, pattern, list((archive / author).glob("*手册.md"))
    yield (
        "猫学长",
        styles / "yuan-edit/paper-reasoning/references",
        "Vibe知识大赏_没有LLM的时代怎么预测下一个词_ngram.mp4",
        [styles / "yuan-edit/paper-reasoning/references/纸面推演参考手册.md"],
    )
    yield "麦麦学AI", public / "低粉高赞对标作品拆解", "麦麦学AI-一句话*.mp4", []
    for key, slug, pattern in [
        ("大师", "neon-geek-dark", "AI剪辑真的行吗*opus5.5*.mp4"),
        ("发发华记忆", "light-editorial", "我给AI装上了现实世界的记忆*.mp4"),
        ("FredTalk", "fred-violet-proof", "AI一个月剪了90条视频*.mp4"),
    ]:
        yield (
            key,
            cap,
            pattern,
            [p for p in (refs / slug / "references").glob("*") if p.suffix in (".md", ".csv")],
        )
    yield (
        "柱子哥Flova",
        cap,
        "用Ai做视频的神*Flova Koda*.mp4",
        [analysis / "flova-koda/visual_editing_breakdown.md"],
    )
    vip = study / "高级感剪辑模版2/小鼎VIP剪映工程文件"
    for kind in ("成片展示", "成片演示"):
        for p in sorted(vip.glob("*/" + kind + "/*.mp4")):
            docs = []
            if p.name == "100位博主第4期.mp4":
                docs = list((home / ".t3/scratch").glob("2026-12-30-vip-*/Vikki04/剪辑技法库.md"))
            yield "小鼎·" + p.parent.parent.name, vip, str(p.relative_to(vip)), docs


def draft_roots(public, home):
    study = public / "风格研究"
    roots = [study / n for n in ("40条一创", "小鼎博主拆解", "高级感剪辑模版2", "工程1")]
    # This separately imported lesson lives inside another project's directory.
    nested = study / "40条一创/拆解工程10/拆解工程12"
    if nested.is_dir():
        roots.append(nested)
    roots.append(
        home / "Movies/JianyingPro/User Data/Projects/com.lveditor.draft/VIP拉片-30期-字幕大法"
    )
    return roots


def inventory(public=PUBLIC, home=None):
    home = home or Path.home()
    roots = draft_roots(public, home)
    drafts = scan([], [r for r in roots if trusted(r, home)])
    projects, templates, media, seen, skipped = [], [], [], {}, []
    for item in drafts["entries"]:
        path = Path(item["realpath"])
        if item["source_class"] == "jianying_project_root":
            projects.append(str(path))
        elif item["source_class"] == "jianying_metadata" and path.name in (
            "draft_content.json",
            "template.json",
            "draft_info.json",
        ):
            sha = digest(path)
            if sha in seen:
                continue
            seen[sha] = str(path)
            try:
                doc = json.loads(path.read_bytes())
                readable = (
                    isinstance(doc, dict)
                    and isinstance(doc.get("tracks"), list)
                    and isinstance(doc.get("materials"), dict)
                )
            except (UnicodeError, ValueError):
                readable = False
            templates.append(dict(path=str(path), sha256=sha, readable=readable))
    for key, base, glob, docs in sources(public, home):
        files = [p for p in base.glob(glob) if trusted(p, home) and p.is_file()]
        if len(files) != 1:
            skipped.append([key, "来源不唯一或缺失", len(files)])
            continue
        path = files[0]
        sha = digest(path)
        if sha in seen:
            skipped.append([key, "重复来源", seen[sha]])
            continue
        try:
            info = probe(path)
        except (ValueError, StopIteration, KeyError, subprocess.CalledProcessError):
            skipped.append([key, "媒体不可读"])
            continue
        seen[sha] = str(path)
        media.append(
            dict(
                key=key,
                path=str(path),
                sha256=sha,
                **info,
                docs=[str(p) for p in docs if trusted(p, home) and p.is_file()],
            )
        )
    return dict(
        projects=projects,
        templates=templates,
        sources=media,
        skipped=skipped,
        unavailable_roots=[str(r) for r in roots if not r.is_dir() or not trusted(r, home)],
        ambiguous=["9.15参考视频解析.mp4 未核实作者，未读"],
        scope="外部样本和引进工程；不回扫个人成片。视频核媒体信息，内容按已有拆解与模板文字找线索。",
    )


def main():
    data = inventory()
    (OUTPUT / "scan.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print({key: len(value) for key, value in data.items() if isinstance(value, list)})
    print("可读模板", sum(t["readable"] for t in data["templates"]))
    print("缺失或重复", data["skipped"])
    print(
        "拆解文档",
        [(s["key"], len(s["docs"])) for s in data["sources"] if not s["key"].startswith("小鼎")],
    )


if __name__ == "__main__":
    main()
