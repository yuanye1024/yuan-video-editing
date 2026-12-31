#!/usr/bin/env python3
"""neon-geek-dark kit/pilot 离线试跑与换槽演示生成器。

用法（首参必须是 kit 路径，不写死任何私有路径）：
    ~/.agent-reach-venv/bin/python neon_pilot.py "<.../neon-geek-dark/kit>"

仅读取：
    kit.parent / "neon-geek-dark.json" 的 source_video
    kit / "shot_coverage_audit.json" 的 G01-G11 时码
    kit / "neon_geek_kit.py" 与 kit / "backgrounds/"
    pilot / "episode.json"（不存在时创建默认可换内容）

仅写入 kit / "pilot" 下由本脚本拥有的产物；无网络、无音乐生成、无 GUI 操作。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance

AUDIO_RATE = 16000
DIFF_W, DIFF_H = 160, 90
CUT_DIFF_THRESHOLD = 18.0
FPS = 30

# 固定 11 条切片规格：每组时码均取自 shot_coverage_audit.json 的 G01-G11
CLIP_SPECS = [
    ("G01", 0.50, 3.00, "开场巨字与放射弹幕"),
    ("G02", 4.50, 3.20, "左右倾斜双卡打分对照"),
    ("G03", 18.50, 3.20, "圆窗形变与编号步骤展开"),
    ("G04", 31.00, 2.00, "游戏化章节解锁"),
    ("G05", 138.20, 2.60, "毛玻璃导图与向心塌缩"),
    ("G06", 262.00, 3.60, "暖白提示词压灰扫光"),
    ("G07", 470.00, 3.50, "3D扇形帧展开与首帧锁死"),
    ("G08", 24.50, 3.50, "白底文档聚光挖孔"),
    ("G09", 202.50, 3.50, "双轨长度缺口补齐"),
    ("G10", 474.50, 3.50, "左黑栏要点与局部标错"),
    ("G11", 560.00, 3.50, "压暗留底与逐轨高亮扫描"),
]

# 8 个原声实测听点（时码来自原片章节点与 G 组时码附近）
LISTEN_SPECS = [
    (0.50, 1.20, "G01", "开场高能起音"),
    (32.20, 1.60, "G04", "章节空拍停顿"),
    (133.20, 1.80, "G05", "导图塌缩前空拍"),
    (202.50, 1.20, "G09", "双轨缺口讲解"),
    (262.00, 1.20, "G06", "提示词扫光口播"),
    (356.10, 1.60, "G08", "文档聚光前空拍"),
    (470.00, 1.20, "G07", "扇形帧展开起势"),
    (560.00, 1.20, "G11", "逐轨扫描收束"),
]

# 演示片 6 场景时间轴（总长 28.0s，4:3 1920x1440）
SCENES = [
    (0.0, 4.0, "开场巨字 + 倾斜气泡"),
    (4.0, 9.0, "章节解锁 + 进度条"),
    (9.0, 14.5, "暖白提示词扫光"),
    (14.5, 19.5, "毛玻璃体量对照 + 盖章"),
    (19.5, 24.0, "合成轨道逐轨扫描"),
    (24.0, 28.0, "收束 + 章节条终态"),
]
DEMO_TOTAL_S = 28.0

DEFAULT_EPISODE = {
    "episode_id": "pilot_ep01",
    "title": "离线素材整理三条规则",
    "accent": "cyan",
    "hook_line": "先定标准，再动时间线",
    "badge": "本期内容可替换",
    "chat_sender": "本期任务",
    "chat_text": "只交可重跑的产物",
    "chapters": ["定标准", "做切片", "验交付"],
    "prompt_badge": "本期要点",
    "points": [
        "先锁画幅与命名，再动时间线",
        "每个切片只保留原图原声",
        "交付前跑 ffprobe 与自查表",
    ],
    "cost_items": [
        ["手工", 42, "42分钟", False],
        ["规则", 6, "6分钟", True],
    ],
    "verdict": "可复用",
    "nle_tracks": ["视频轨", "原声轨", "核验轨"],
    "outro": "换期只改 episode.json 并重跑",
    "subtitles": [
        "先定标准，再动时间线",
        "章节骨架跨期保持不变",
        "每期只替换要点与强调色",
        "体量对照属于概念示意",
        "逐轨扫描核验切片与声音",
        "换期只改内容槽位",
    ],
}


def run(cmd: list[str], *, capture: bool = True, timeout: int = 900) -> str:
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        timeout=timeout,
    )
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace")[-2000:]
        out = (proc.stdout or b"").decode("utf-8", "replace")[-1000:]
        raise RuntimeError(
            f"command failed ({proc.returncode}): {' '.join(map(str, cmd[:6]))}\n{err}\n{out}"
        )
    if capture:
        return (proc.stderr or b"").decode("utf-8", "replace") + (proc.stdout or b"").decode(
            "utf-8", "replace"
        )
    return ""


def ffprobe_json(path: Path) -> dict:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        timeout=120,
    )
    return json.loads(out.decode("utf-8"))


def stream_summary(path: Path) -> dict:
    info = ffprobe_json(path)
    v = next((s for s in info["streams"] if s.get("codec_type") == "video"), {})
    a = next((s for s in info["streams"] if s.get("codec_type") == "audio"), {})
    rate = v.get("avg_frame_rate", "0/1")
    try:
        num, den = rate.split("/")
        fps = round(float(num) / float(den), 3) if float(den) else 0.0
    except Exception:
        fps = 0.0
    return {
        "width": v.get("width"),
        "height": v.get("height"),
        "fps": fps,
        "video_codec": v.get("codec_name"),
        "audio_codec": a.get("codec_name"),
        "audio_present": bool(a),
        "audio_sample_rate": a.get("sample_rate"),
        "audio_channels": a.get("channels"),
        "duration_s": round(float(info["format"].get("duration", 0.0)), 3),
    }


def volumedetect(path: Path, ss: float | None = None, dur: float | None = None) -> dict:
    cmd = ["ffmpeg", "-hide_banner", "-nostats"]
    if ss is not None:
        cmd += ["-ss", f"{ss:.3f}"]
    cmd += ["-i", str(path)]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-vn", "-af", "volumedetect", "-f", "null", "-"]
    text = run(cmd)
    mean = re.search(r"mean_volume:\s*(-?[\d.]+)\s*dB", text)
    peak = re.search(r"max_volume:\s*(-?[\d.]+)\s*dB", text)
    return {
        "mean_volume_db": float(mean.group(1)) if mean else None,
        "max_volume_db": float(peak.group(1)) if peak else None,
    }


def decode_audio_mono(source: Path) -> np.ndarray:
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(source),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(AUDIO_RATE),
            "-f",
            "s16le",
            "-",
        ],
        timeout=900,
    )
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


def rms_db(audio: np.ndarray, start: float, dur: float) -> float:
    a = max(0, int(round(start * AUDIO_RATE)))
    b = min(len(audio), int(round((start + dur) * AUDIO_RATE)))
    if b <= a:
        return -96.0
    seg = audio[a:b]
    return float(20.0 * np.log10(float(np.sqrt(np.mean(seg * seg))) + 1e-9))


def max_rms_jump(audio: np.ndarray, start: float, dur: float, win: float = 0.10) -> float:
    n = max(1, int(math.floor(dur / win)))
    vals = [rms_db(audio, start + i * win, win) for i in range(n)]
    return float(max((vals[i + 1] - vals[i] for i in range(len(vals) - 1)), default=0.0))


def decode_frame_rgb(source: Path, t: float, w: int = DIFF_W, h: int = DIFF_H) -> np.ndarray:
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{max(0.0, t):.3f}",
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-vf",
            f"scale={w}:{h}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        timeout=180,
    )
    return np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 3))


def frame_diff(source: Path, t1: float, t2: float) -> float:
    a = decode_frame_rgb(source, t1).astype(np.float32)
    b = decode_frame_rgb(source, t2).astype(np.float32)
    return round(float(np.mean(np.abs(a - b))), 3)


def extract_frame(source: Path, t: float, out: Path, size: tuple[int, int] | None = None) -> None:
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{max(0.0, t):.3f}",
        "-i",
        str(source),
        "-frames:v",
        "1",
    ]
    if size:
        cmd += ["-vf", f"scale={size[0]}:{size[1]}"]
    cmd += [str(out)]
    run(cmd)


def parse_tc(tc: str) -> tuple[float, float]:
    parts = tc.strip().split("-")
    if len(parts) != 2:
        a = float(parts[0].split(":")[0]) * 60 + float(parts[0].split(":")[1])
        return a, a + 0.5

    def one(s: str) -> float:
        bits = s.strip().split(":")
        return float(bits[0]) * 60 + float(bits[1])

    return one(parts[0]), one(parts[1])


def fmt_tc(sec: float) -> str:
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:02d}:{s:05.2f}"


def merge_ranges(ranges: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1] + 1e-6:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def safe_name(s: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff-]+", "_", s).strip("_")[:24]


def ensure_dirs(pilot: Path) -> dict[str, Path]:
    dirs = {
        "clips": pilot / "clips",
        "comparisons": pilot / "comparisons",
        "sfx_refs": pilot / "sfx_refs",
        "demo_frames": pilot / "demo_frames",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs


def load_episode(pilot: Path) -> dict:
    ep_path = pilot / "episode.json"
    if not ep_path.is_file():
        ep_path.write_text(
            json.dumps(DEFAULT_EPISODE, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return dict(DEFAULT_EPISODE)
    data = json.loads(ep_path.read_text(encoding="utf-8"))
    merged = dict(DEFAULT_EPISODE)
    merged.update(data)
    return merged


def build_clips(
    kit: Path, pilot: Path, source: Path, audit: dict, dirs: dict[str, Path]
) -> tuple[list[dict], dict]:
    groups = {a["id"]: a for a in audit["archetypes"]}
    records: list[dict] = []
    clips_json: list[dict] = []
    for idx, (gid, start, dur, name) in enumerate(CLIP_SPECS, 1):
        tcs = groups[gid]["timecodes"]
        ranges = [parse_tc(tc) for tc in tcs]
        if not any(a <= start + 1e-6 and start + dur <= b + 1e-6 for a, b in ranges):
            raise ValueError(f"{gid} 切片 {start}-{start + dur} 超出已拆解时码 {tcs}")
        clip_rel = f"clips/clip_{idx:02d}_{gid}.mp4"
        clip_path = pilot / clip_rel
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{start:.3f}",
            "-i",
            str(source),
            "-t",
            f"{dur:.3f}",
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-colorspace",
            "bt709",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            str(clip_path),
        ]
        run(cmd)
        meta = stream_summary(clip_path)
        vd = volumedetect(clip_path)
        rec = {
            "index": idx,
            "group": gid,
            "group_name": groups[gid]["name"],
            "source_timecode": tcs[0],
            "start_s": start,
            "duration_s": dur,
            "name": name,
            "path": clip_rel,
            "probe": meta,
            "volumedetect": vd,
        }
        records.append(rec)
        clips_json.append({"path": clip_rel, "start": start, "name": f"{gid} {name}"})
    (pilot / "clips.json").write_text(
        json.dumps(clips_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return records, clips_json


def build_contact_sheet(kit: Path, pilot: Path, source: Path, records: list[dict]) -> None:
    sys.path.insert(0, str(kit))
    from neon_geek_kit import draw_mixed_text

    fw, fh = 640, 360
    bar = 54
    gap = 12
    top = 78
    cw, ch = fw, fh + bar
    sheet = Image.new("RGB", (cw * 3 + gap * 4, top + ch * 3 + gap * 4), "#080909")
    d = ImageDraw.Draw(sheet)
    draw_mixed_text(
        d,
        (gap + 8, 36),
        "neon-geek-dark · 9 宫格实测切片总览（G01–G09）",
        size=38,
        fill="#FFFFFF",
        ascii_role="num",
        zh_role="heavy",
        anchor="lm",
    )
    d.line((gap, top - 8, sheet.width - gap, top - 8), fill="#CDFF32", width=3)
    for cell in range(9):
        rec = records[cell]
        t = rec["start_s"] + rec["duration_s"] * 0.5
        im = Image.fromarray(decode_frame_rgb(source, t, fw, fh), "RGB")
        col, row = cell % 3, cell // 3
        x = gap + col * (cw + gap)
        y = top + gap + row * (ch + gap)
        sheet.paste(im, (x, y))
        d.rectangle((x, y + fh, x + cw, y + ch), fill="#14171C")
        d.rectangle((x, y, x + cw - 1, y + ch - 1), outline="#2A2E35", width=2)
        label = f"{rec['group']} · {fmt_tc(rec['start_s'])}-{fmt_tc(rec['start_s'] + rec['duration_s'])} · {rec['name']}"
        draw_mixed_text(
            d,
            (x + 12, y + fh + bar // 2),
            label,
            size=22,
            fill="#FFFFFF",
            ascii_role="num",
            zh_role="bold",
            anchor="lm",
        )
    sheet.save(pilot / "contact_sheet_3x3.jpg", quality=92, subsampling=0)


def negative_variant(pos: Image.Image, mode: str, load_font) -> Image.Image:
    """在完全相同的源帧上仅施加『违反风格规则』的模拟改动，非原片实测。"""
    im = pos.copy()
    d = ImageDraw.Draw(im)
    w, h = im.size
    f_title = load_font("heavy", 30)
    f_note = load_font("bold", 24)
    if mode == "mix_accents":
        # 违反：单期锁一套主强调色、暗底统一
        im = ImageEnhance.Brightness(im).enhance(1.28)
        im = ImageEnhance.Color(im).enhance(0.65)
        d = ImageDraw.Draw(im)
        for i, col in enumerate(("#FF2BD6", "#00F0FF", "#FFB800", "#22C55E")):
            pad = 18 + i * 10
            d.rectangle((pad, pad, w - pad, h - pad), outline=col, width=8)
        d.rectangle((w - 440, 40, w - 40, 130), fill="#FF2BD6")
        d.text((w - 240, 85), "模拟多色混用", font=f_title, fill="#FFFFFF", anchor="mm")
    elif mode == "safe_area_break":
        # 违反：底部字幕安全带、非活跃行压灰 25%
        overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.rectangle((0, int(h * 0.74), w, h), fill=(255, 0, 128, 90))
        for i in range(4):
            od.rectangle(
                (40 + i * 300, int(h * 0.80), 320 + i * 300, int(h * 0.86)),
                fill=((255, 80 - i * 40, 180 - i * 30, 230)),
            )
        im = Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")
        d = ImageDraw.Draw(im)
        d.rectangle((60, int(h * 0.90), w - 60, h - 30), fill="#FF2BD6")
        d.text(
            (w // 2, h - 80),
            "模拟花字侵入字幕安全带 / 非活跃行不压灰",
            font=f_note,
            fill="#FFFFFF",
            anchor="mm",
        )
    elif mode == "surface_and_type_break":
        # 违反：暗底低对比拼砖、字阶与角标克制
        im = ImageEnhance.Contrast(im).enhance(0.62)
        im = ImageEnhance.Brightness(im).enhance(1.35)
        overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        for i in range(14):
            x = (i * 137) % (w - 120) + 40
            y = (i * 89) % (h - 160) + 60
            od.ellipse((x - 28, y - 28, x + 28, y + 28), outline=(255, 46, 214, 210), width=5)
        im = Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")
        d = ImageDraw.Draw(im)
        d.text(
            (60, h - 130),
            "模拟：暗底抬灰 + 字阶崩坏 + 荧光乱撒",
            font=f_note,
            fill="#FF2BD6",
            anchor="lm",
        )
    return im


def build_comparisons(kit: Path, pilot: Path, source: Path, records: list[dict]) -> list[dict]:
    sys.path.insert(0, str(kit))
    from neon_geek_kit import draw_mixed_text, load_font

    specs = [
        (1, "mix_accents", "主色锁定与不混色", "单期锁一套主强调色，整片不混色"),
        (
            5,
            "safe_area_break",
            "字幕安全带与非活跃压灰",
            "底部 y=1173..1257 单行蓝底字幕，非活跃行压灰 25%",
        ),
        (9, "surface_and_type_break", "暗底材质与字阶角标", "暗拼砖低对比 4–6%，重字阶 + 克制荧光角标"),
    ]
    out = []
    band = 64
    target = (1280, 720)
    for n, (rec_idx, mode, title, rule) in enumerate(specs, 1):
        rec = records[rec_idx]
        t = rec["start_s"] + rec["duration_s"] * 0.5
        pos = Image.fromarray(decode_frame_rgb(source, t, target[0], target[1]), "RGB")
        neg = negative_variant(pos, mode, load_font)
        for kind, img in (("positive", pos), ("negative_simulated", neg)):
            canvas = Image.new("RGB", (target[0], target[1] + band), "#080909")
            canvas.paste(img, (0, band))
            d = ImageDraw.Draw(canvas)
            if kind == "positive":
                d.rectangle((0, 0, target[0], band), fill="#12321A")
                label = f"实测正例 / 原片同帧 · {rec['group']} · {fmt_tc(t)} · {title}"
                fg = "#6EE7A0"
            else:
                d.rectangle((0, 0, target[0], band), fill="#3A0B0B")
                label = f"模拟反例 / 非原片实测 · {rec['group']} · 违反：{rule}"
                fg = "#FF7B7B"
            draw_mixed_text(
                d,
                (20, band // 2),
                label,
                size=24,
                fill=fg,
                ascii_role="num",
                zh_role="heavy",
                anchor="lm",
            )
            fname = f"cmp_{n:02d}_{rec['group']}_{kind}.png"
            canvas.save(pilot / "comparisons" / fname)
            out.append(
                {
                    "filename": fname,
                    "group": rec["group"],
                    "kind": kind,
                    "source_t": round(t, 3),
                    "title": title,
                    "rule": rule,
                    "is_simulated": kind == "negative_simulated",
                }
            )
    return out


def build_pacing_and_sfx(
    kit: Path,
    pilot: Path,
    source: Path,
    audit: dict,
    dirs: dict[str, Path],
    audio: np.ndarray,
    clips: list[dict],
) -> dict:
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(source),
        "-vf",
        f"fps=1,scale={DIFF_W}:{DIFF_H}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    raw = subprocess.check_output(cmd, timeout=900)
    frames = np.frombuffer(raw, dtype=np.uint8).reshape((-1, DIFF_H, DIFF_W, 3)).astype(np.float32)
    diffs = np.mean(np.abs(frames[1:] - frames[:-1]), axis=(1, 2, 3))
    hard_cuts = [int(i + 1) for i, v in enumerate(diffs) if v > CUT_DIFF_THRESHOLD]
    total_dur = float(audit["source_duration_s"])

    silence_cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-i",
        str(source),
        "-af",
        "silencedetect=noise=-38dB:d=0.35",
        "-f",
        "null",
        "-",
    ]
    stext = run(silence_cmd)
    starts = [float(x) for x in re.findall(r"silence_start:\s*([\d.]+)", stext)]
    ends = [
        (float(a), float(b))
        for a, b in re.findall(r"silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)", stext)
    ]
    silences = []
    for i, s in enumerate(starts):
        if i < len(ends):
            e, d = ends[i]
            silences.append({"start_s": round(s, 2), "end_s": round(e, 2), "duration_s": round(d, 2)})
    blank_beats = [x for x in silences if x["duration_s"] >= 0.80]

    # 段落占比：按审计 G01-G16 时码合并区间（允许交叠，非互斥）
    coverage = {}
    for arche in audit["archetypes"]:
        ranges = merge_ranges([parse_tc(tc) for tc in arche["timecodes"]])
        dur = sum(min(b, total_dur) - a for a, b in ranges)
        coverage[arche["id"]] = {
            "name": arche["name"],
            "covered_s": round(dur, 2),
            "pct_of_source": round(dur / total_dur * 100, 2),
        }

    acts = []
    for label, a, b in (
        ("开场 00:00-02:00", 0.0, 120.0),
        ("主体 02:00-08:00", 120.0, 480.0),
        ("收束 08:00-10:14", 480.0, total_dur),
    ):
        seg = [c for c in hard_cuts if a <= c < b]
        seg_sil = [s for s in silences if a <= s["start_s"] < b]
        acts.append(
            {
                "label": label,
                "range_s": [a, round(b, 2)],
                "share_pct": round((b - a) / total_dur * 100, 2),
                "hard_cuts_1fps": len(seg),
                "cut_density_per_min": round(len(seg) / ((b - a) / 60.0), 2),
                "silence_events": len(seg_sil),
                "blank_beats_ge_0p8s": len([s for s in seg_sil if s["duration_s"] >= 0.80]),
            }
        )

    listen_points = []
    for i, (t, dur, gid, label) in enumerate(LISTEN_SPECS, 1):
        vd = volumedetect(source, ss=t, dur=dur)
        rms = rms_db(audio, t, dur)
        jump = max_rms_jump(audio, t, dur)
        before = rms_db(audio, max(0.0, t - 0.25), 0.25)
        after = rms_db(audio, t + 0.02, 0.25)
        beat_overlap = max(
            (max(0.0, min(t + dur, b["end_s"]) - max(t, b["start_s"])) for b in blank_beats),
            default=0.0,
        )
        if beat_overlap >= 0.30 or rms < -40.0:
            category = "低声压空拍 / 停顿"
        elif jump > 8.0:
            category = "高瞬态跳变 / 强调起音"
        else:
            category = "连续口播 / 界面声"
        m4a_rel = f"sfx_refs/listen_{i:02d}_{gid}_{safe_name(label)}.m4a"
        run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-ss",
                f"{t:.3f}",
                "-i",
                str(source),
                "-t",
                f"{dur:.3f}",
                "-vn",
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                str(pilot / m4a_rel),
            ]
        )
        listen_points.append(
            {
                "index": i,
                "time_s": t,
                "duration_s": dur,
                "group": gid,
                "label": label,
                "category_by_measurement": category,
                "volumedetect": vd,
                "rms_dbfs_16k": round(rms, 2),
                "max_0p1s_rms_jump_db": round(jump, 2),
                "boundary_before_db": round(before, 2),
                "boundary_after_db": round(after, 2),
                "boundary_delta_db": round(after - before, 2),
                "visual_diff_around": frame_diff(source, max(0.0, t - 0.1), t + 0.1),
                "sfx_ref": m4a_rel,
            }
        )

    pacing = {
        "source_duration_s": round(total_dur, 3),
        "method": {
            "visual_diff": f"ffmpeg fps=1 scale={DIFF_W}x{DIFF_H} rgb24 相邻秒均值绝对帧差（0-255）；硬切阈值 {CUT_DIFF_THRESHOLD}",
            "silence": "ffmpeg silencedetect=noise=-38dB:d=0.35",
            "subtitle_hard_cut_note": "字幕硬切以画面秒级硬切密度与审计 G 组时码近似，非人工逐帧字幕标注",
        },
        "hard_cuts_1fps_total": len(hard_cuts),
        "hard_cut_density_per_min": round(len(hard_cuts) / (total_dur / 60.0), 2),
        "mean_1fps_diff": round(float(np.mean(diffs)), 3),
        "p90_1fps_diff": round(float(np.percentile(diffs, 90)), 3),
        "max_1fps_diff": round(float(np.max(diffs)), 3),
        "silence_events_total": len(silences),
        "blank_beats_ge_0p8s": blank_beats,
        "acts": acts,
        "archetype_coverage": coverage,
        "listen_points": listen_points,
    }
    return pacing


def build_cutpoint_measurements(source: Path, audio: np.ndarray, clips: list[dict]) -> list[dict]:
    out = []
    for rec in clips:
        t = rec["start_s"]
        before = rms_db(audio, max(0.0, t - 0.25), 0.25)
        after = rms_db(audio, t + 0.02, 0.25)
        out.append(
            {
                "index": rec["index"],
                "group": rec["group"],
                "start_s": t,
                "visual_diff_in_minus_out": frame_diff(
                    source, max(0.0, t - 0.10), min(614.0, t + 0.10)
                ),
                "sound_before_db": round(before, 2),
                "sound_after_db": round(after, 2),
                "sound_jump_db": round(after - before, 2),
                "clip_max_0p1s_rms_jump_db": round(max_rms_jump(audio, t, rec["duration_s"]), 2),
            }
        )
    return out


def write_measurements(
    pilot: Path, source: Path, clips: list[dict], cutpoints: list[dict], pacing: dict
) -> None:
    data = {
        "source_video_basename": source.name,
        "source_duration_s": pacing["source_duration_s"],
        "clip_count": len(clips),
        "clips": clips,
        "cutpoints": cutpoints,
        "pacing": pacing,
        "limitations": [
            "volumedetect 为整段统计（mean_volume / max_volume），不反映局部瞬态或主观听感评分。",
            "切点帧差取 160x90 缩略帧均值绝对差，受原片运动与 H.264 压缩影响，阈值 18 为经验阈值而非人工逐帧标定。",
            "声压跳变取 16kHz 单声道 0.25s 窗 RMS 与片内 0.10s 窗 RMS 最大差，非 ITU-R BS.1770 响度（LUFS）。",
            "章节空拍来自 silencedetect(-38dB, 0.35s)，不能区分静音与极轻声底噪。",
            "字幕硬切以秒级画面硬切密度近似，未逐帧人工标注字幕出现时刻。",
            "未进行主观听感评分；sfx_refs 仅为原声听点索引，不是新生成音效或音乐。",
        ],
    }
    (pilot / "measurements.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    lines = [
        "# 实测数据与方法限制（measurements.md）",
        "",
        "> 本文件由 `measurements.json` 同源生成，所有数字逐项一致。",
        "",
        f"- 参考视频：`{source.name}`（唯一外部参考，`source_duration_s = {pacing['source_duration_s']}`）",
        f"- 切片数量：`{len(clips)}` 条，全部按 `shot_coverage_audit.json` G01–G11 时码裁切",
        "",
        "## 1. 切片实测（ffprobe + volumedetect）",
        "",
        "| # | 组 | 实际时码 | 时长 | 分辨率/帧率 | 编码 | 音轨 | mean_volume | max_volume |",
        "| :-: | :-: | :--- | :-: | :--- | :--- | :--- | :-: | :-: |",
    ]
    for c in clips:
        p = c["probe"]
        v = c["volumedetect"]
        lines.append(
            f"| {c['index']} | {c['group']} | {fmt_tc(c['start_s'])}-{fmt_tc(c['start_s'] + c['duration_s'])} "
            f"| {c['duration_s']:.2f}s | {p['width']}x{p['height']} @ {p['fps']}fps "
            f"| {p['video_codec']} + {p['audio_codec']} | {'有' if p['audio_present'] else '无'} "
            f"| {v['mean_volume_db']} dB | {v['max_volume_db']} dB |"
        )
    lines += [
        "",
        "## 2. 切点测量（帧差与声压跳变）",
        "",
        "| # | 组 | 起点 | 切点帧差(0-255) | 切前 dB | 切后 dB | 声压跳变 dB | 片内最大 0.1s 跳变 dB |",
        "| :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |",
    ]
    for cp in cutpoints:
        lines.append(
            f"| {cp['index']} | {cp['group']} | {cp['start_s']:.2f}s | {cp['visual_diff_in_minus_out']} "
            f"| {cp['sound_before_db']} | {cp['sound_after_db']} | {cp['sound_jump_db']} "
            f"| {cp['clip_max_0p1s_rms_jump_db']} |"
        )
    lines += [
        "",
        "## 3. 整片节奏实测",
        "",
        f"- 秒级硬切数（帧差 > {CUT_DIFF_THRESHOLD}）：`{pacing['hard_cuts_1fps_total']}`，密度 `{pacing['hard_cut_density_per_min']}` 次/分钟",
        f"- 相邻秒均值绝对帧差：均值 `{pacing['mean_1fps_diff']}`，P90 `{pacing['p90_1fps_diff']}`，最大 `{pacing['max_1fps_diff']}`",
        f"- `silencedetect(-38dB:d=0.35)` 静音事件 `{pacing['silence_events_total']}` 个；≥0.8s 章节空拍 `{len(pacing['blank_beats_ge_0p8s'])}` 个：",
    ]
    for b in pacing["blank_beats_ge_0p8s"]:
        lines.append(f"  - {fmt_tc(b['start_s'])}–{fmt_tc(b['end_s'])}（{b['duration_s']:.2f}s）")
    lines += [
        "",
        "| 段落 | 占比 | 硬切数 | 密度/分 | 静音事件 | ≥0.8s 空拍 |",
        "| :--- | :-: | :-: | :-: | :-: | :-: |",
    ]
    for a in pacing["acts"]:
        lines.append(
            f"| {a['label']} | {a['share_pct']}% | {a['hard_cuts_1fps']} | {a['cut_density_per_min']} "
            f"| {a['silence_events']} | {a['blank_beats_ge_0p8s']} |"
        )
    lines += ["", "## 4. 测量方法与限制", ""]
    for k, v in pacing["method"].items():
        lines.append(f"- `{k}`：{v}")
    for lim in data["limitations"]:
        lines.append(f"- 限制：{lim}")
    (pilot / "measurements.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_pacing_palette(pilot: Path, pacing: dict) -> None:
    lines = [
        "# 整片节奏与声音色板（pacing_sound_palette.md）",
        "",
        "## 1. 整片节奏（实测）",
        "",
        f"- 源片总长 `{pacing['source_duration_s']}s`；秒级画面硬切 `{pacing['hard_cuts_1fps_total']}` 次"
        f"（`{pacing['hard_cut_density_per_min']}` 次/分钟，帧差阈值 `{CUT_DIFF_THRESHOLD}`）。",
        "- 段落占比与章节点密度：",
        "",
        "| 段落 | 时长占比 | 硬切数 | 密度(次/分) | 静音事件 | ≥0.8s 空拍 |",
        "| :--- | :-: | :-: | :-: | :-: | :-: |",
    ]
    for a in pacing["acts"]:
        lines.append(
            f"| {a['label']} | {a['share_pct']}% | {a['hard_cuts_1fps']} | {a['cut_density_per_min']} "
            f"| {a['silence_events']} | {a['blank_beats_ge_0p8s']} |"
        )
    lines += ["", "### 章节空拍（silencedetect 实测 ≥0.8s）", ""]
    for b in pacing["blank_beats_ge_0p8s"]:
        lines.append(f"- `{fmt_tc(b['start_s'])}–{fmt_tc(b['end_s'])}`（{b['duration_s']:.2f}s）")
    lines += [
        "",
        "### 字幕硬切口径",
        "",
        "- 审计显示底部单行蓝底字幕按语义硬切直出、章节卡清屏；本页以秒级画面硬切密度近似字幕节奏，**非逐帧人工字幕标注**。",
        "",
        "### G01–G16 语义段覆盖占比（按时码合并，允许交叠，非互斥）",
        "",
        "| 组 | 语义原型 | 覆盖秒数 | 占源片 % |",
        "| :-: | :--- | :-: | :-: |",
    ]
    for gid, c in pacing["archetype_coverage"].items():
        lines.append(f"| {gid} | {c['name']} | {c['covered_s']} | {c['pct_of_source']}% |")
    lines += [
        "",
        "## 2. 声音色板：8 个原片实测听点",
        "",
        "> 全部 `.m4a` 均为 `source_video` 原声窗口摘录，仅作听点索引；**不生成、不下载音乐或音效**。",
        "> 分类仅依据实测 dB / 瞬态跳变，不含主观听感评分。",
        "",
        "| # | 时码 | 组 | 听点 | 实测分类 | mean_volume | max_volume | RMS(16k) | 0.1s 最大跳变 | 本地听点 |",
        "| :-: | :--- | :-: | :--- | :--- | :-: | :-: | :-: | :-: | :--- |",
    ]
    for lp in pacing["listen_points"]:
        lines.append(
            f"| {lp['index']} | {fmt_tc(lp['time_s'])} ({lp['duration_s']:.1f}s) | {lp['group']} | {lp['label']} "
            f"| {lp['category_by_measurement']} | {lp['volumedetect']['mean_volume_db']} dB "
            f"| {lp['volumedetect']['max_volume_db']} dB | {lp['rms_dbfs_16k']} dBFS "
            f"| {lp['max_0p1s_rms_jump_db']} dB | `{lp['sfx_ref']}` |"
        )
    lines += [
        "",
        "## 3. 演示片声音口径",
        "",
        "- `demo_4x3.mp4` 无配乐、无原片音轨（`-an`），仅作为视觉节奏与换槽演示；声音自查需对照上述原声实测听点。",
        "- 换期制作时应按本章节空拍安排章节卡清屏，字幕按语义硬切、不叠化。",
        "",
        "## 4. 实测限制",
        "",
        "- `volumedetect` 为窗口整段统计；16kHz RMS 与 0.1s 跳变仅作相对比较，非 LUFS。",
        "- 未做主观听感评分；空拍检测不能区分完全静音与低电平底噪。",
    ]
    (pilot / "pacing_sound_palette.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def scene_index(t: float) -> int:
    for i, (a, b, _) in enumerate(SCENES):
        if a <= t < b:
            return i
    return len(SCENES) - 1


def render_demo_frame(t: float, kit, ep: dict, load_font, draw_mixed_text) -> Image.Image:
    s = scene_index(t)
    accent = kit.accent
    subs = ep["subtitles"]
    if s == 0:
        p = min(1.0, t / 0.55)
        e = 1.0 - (1.0 - p) ** 3
        im = kit.canvas("tiles")
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((180, 300, 180 + int(560 * e), 314), radius=7, fill=accent)
        draw_mixed_text(
            d,
            (960, 240 - int(28 * (1 - e))),
            ep["title"],
            size=104,
            fill="#FFFFFF",
            ascii_role="num",
            zh_role="heavy",
            anchor="mm",
        )
        draw_mixed_text(
            d,
            (960, 430),
            ep["hook_line"],
            size=62,
            fill=accent,
            ascii_role="num",
            zh_role="heavy",
            anchor="mm",
        )
        kit.sticker_badge(im, 150, 120, ep["badge"], size=36)
        if t >= 1.0:
            q = min(1.0, (t - 1.0) / 0.5)
            qe = 1.0 + 2.45 * ((q - 1.0) ** 3) + 1.45 * ((q - 1.0) ** 2)
            kit.chat_bubble(
                im,
                cx=int(960 + 420 * (1 - qe)),
                cy=790,
                text=ep["chat_text"],
                sender=ep["chat_sender"],
                w=740,
                angle=-3.0,
                bg_color="#95EC69",
                concept_tag=True,
            )
        kit.subtitle_bar(im, subs[0])
    elif s == 1:
        im = kit.canvas("dotgrid")
        kit.chapter_bar(im, active_idx=0, labels=ep["chapters"], avatar_path=None, show_hero=True)
        kit.sticker_badge(im, 1420, 120, ep["badge"], size=30)
        kit.subtitle_bar(im, subs[1])
    elif s == 2:
        im = kit.canvas("tiles")
        d = ImageDraw.Draw(im)
        draw_mixed_text(
            d,
            (960, 130),
            "本期要点 · 逐行扫光",
            size=54,
            fill="#FFFFFF",
            ascii_role="num",
            zh_role="heavy",
            anchor="mm",
        )
        dt = t - SCENES[2][0]
        idx = min(len(ep["points"]) - 1, int(dt / 1.8))
        phase = (dt % 1.8) / 1.8
        ratio = min(1.0, phase / 0.75)
        ratio = 1.0 - (1.0 - ratio) ** 3
        kit.prompt_card(
            im,
            320,
            250,
            1280,
            760,
            lines=ep["points"],
            active_idx=idx,
            badge_text=ep["prompt_badge"],
            highlight_ratio=ratio,
        )
        kit.subtitle_bar(im, subs[2])
    elif s == 3:
        im = kit.canvas("dotgrid")
        kit.glass_panel(im, 140, 190, 1640, 900)
        d = ImageDraw.Draw(im)
        draw_mixed_text(
            d,
            (960, 290),
            "体量对照 · 概念示意",
            size=58,
            fill="#FFFFFF",
            ascii_role="num",
            zh_role="heavy",
            anchor="mm",
        )
        items = [(str(x[0])[:3], float(x[1]), str(x[2]), bool(x[3])) for x in ep["cost_items"]]
        kit.cost_bars(im, 260, 520, 1380, items, bar_h=58, row_gap=110)
        if t >= 17.0:
            q = min(1.0, (t - 17.0) / 0.45)
            r = int(86 * (0.6 + 0.4 * (1.0 + 2.45 * ((q - 1) ** 3) + 1.45 * ((q - 1) ** 2))))
            kit.verdict_stamp(im, 1520, 860, ep["verdict"], kind="accent", radius=r)
        kit.concept_badge(im, 1760, 1070, "概念示意")
        kit.subtitle_bar(im, subs[3])
    elif s == 4:
        im = kit.canvas("tiles")
        d = ImageDraw.Draw(im)
        draw_mixed_text(
            d,
            (960, 150),
            "离线校验轨 · 逐轨扫描",
            size=60,
            fill="#FFFFFF",
            ascii_role="num",
            zh_role="heavy",
            anchor="mm",
        )
        tracks = ep["nle_tracks"]
        ys = [320, 510, 700]
        for ti, (name, y) in enumerate(zip(tracks, ys)):
            d.rounded_rectangle(
                (140, y, 1780, y + 130), radius=12, fill="#14171C", outline="#2A2E35", width=2
            )
            d.text((165, y + 65), name, font=load_font("bold", 34), fill="#9CA3AF", anchor="lm")
            for k in range(5):
                bx = 340 + k * 280
                bw = 190 + ((ti * 37 + k * 53) % 70)
                col = "#2E3740" if k % 2 == 0 else "#38434E"
                d.rounded_rectangle((bx, y + 34, bx + bw, y + 96), radius=8, fill=col)
        active = min(len(tracks) - 1, int((t - SCENES[4][0]) / 1.5))
        kit.track_scan_box(im, rect=(140, ys[active], 1640, 130), label=f"扫描：{tracks[active]}")
        kit.subtitle_bar(im, subs[4])
    else:
        im = kit.canvas("tiles")
        kit.chapter_bar(
            im,
            active_idx=len(ep["chapters"]) - 1,
            labels=ep["chapters"],
            avatar_path=None,
            show_hero=False,
        )
        d = ImageDraw.Draw(im)
        d.line((620, 860, 1300, 860), fill=accent, width=4)
        draw_mixed_text(
            d,
            (960, 950),
            ep["outro"],
            size=62,
            fill="#FFFFFF",
            ascii_role="num",
            zh_role="heavy",
            anchor="mm",
        )
        kit.subtitle_bar(im, subs[5])
    return im


def build_demo(kit: Path, pilot: Path, ep: dict, dirs: dict[str, Path]) -> dict:
    sys.path.insert(0, str(kit))
    from neon_geek_kit import NeonGeekKit, draw_mixed_text, load_font

    gkit = NeonGeekKit(accent=ep.get("accent", "cyan"))
    key_times = [2.2, 6.0, 11.9, 18.0, 21.6, 26.0]
    key_paths = [
        dirs["demo_frames"] / "01_hook.png",
        dirs["demo_frames"] / "02_chapter.png",
        dirs["demo_frames"] / "03_prompt.png",
        dirs["demo_frames"] / "04_cost_verdict.png",
        dirs["demo_frames"] / "05_track_scan.png",
        dirs["demo_frames"] / "06_outro.png",
    ]
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "1920x1440",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(pilot / "demo_4x3.mp4"),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    total = int(DEMO_TOTAL_S * FPS)
    saved = set()
    try:
        for i in range(total):
            t = i / FPS
            im = render_demo_frame(t, gkit, ep, load_font, draw_mixed_text)
            for kt, kp in zip(key_times, key_paths):
                if kt not in saved and t >= kt:
                    im.save(kp)
                    saved.add(kt)
            assert proc.stdin is not None
            proc.stdin.write(im.tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        rc = proc.wait(timeout=600)
        if rc != 0:
            raise RuntimeError(f"demo ffmpeg failed ({rc}): {err[-2000:]}")
    except Exception:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
        proc.kill()
        raise
    return {
        "total_frames": total,
        "fps": FPS,
        "duration_s": DEMO_TOTAL_S,
        "keyframes": [p.name for p in key_paths],
    }


def build_index(
    pilot: Path,
    source: Path,
    ep: dict,
    clips_json: list[dict],
    clips: list[dict],
    comparisons: list[dict],
    pacing: dict,
    demo_info: dict,
) -> None:
    demo_probe = stream_summary(pilot / "demo_4x3.mp4")
    clip_map = []
    clips_by_group = {c["group"]: c for c in clips}
    for i, cj in enumerate(clips_json):
        rec = clips_by_group[cj["name"].split()[0]]
        s, e, _ = SCENES[i % len(SCENES)]
        clip_map.append(
            {
                **cj,
                "duration": rec["duration_s"],
                "source_timecode": rec["source_timecode"],
                "probe": rec["probe"],
                "volumedetect": rec["volumedetect"],
                "demo_scene": [s, e],
            }
        )
    payload = {
        "episode": ep,
        "clips": clip_map,
        "scenes": [{"start": a, "end": b, "title": name} for a, b, name in SCENES],
        "comparisons": comparisons,
        "demo_probe": demo_probe,
        "source_basename": source.name,
        "listen_points": pacing["listen_points"],
        "blank_beats": pacing["blank_beats_ge_0p8s"],
        "hard_cuts": pacing["hard_cuts_1fps_total"],
        "cut_density": pacing["hard_cut_density_per_min"],
        "demo_info": demo_info,
    }
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    slot_rows = [
        ("episode_id", "期号标识", "仅标识，不参与画面"),
        ("title", "开场巨字标题", "≤12 汉字，避免溢出"),
        ("accent", "本期主强调色", "lime / cyan / amber / coral，整片锁一色"),
        ("hook_line", "开场荧光副标", "≤14 汉字"),
        ("badge", "倾斜贴纸签", "≤8 汉字"),
        ("chat_sender / chat_text", "概念气泡", "自动附『概念示意』角标"),
        ("chapters", "章节条 3 项", "每项 ≤6 汉字，跨期结构不变"),
        ("prompt_badge / points", "暖白卡 3 要点", "每项 ≤18 汉字，非活跃压灰 25%"),
        ("cost_items", "体量对照 2 行", "(标签≤3汉字, 数值, 展示文本, 是否高亮)，概念示意"),
        ("verdict", "盖章结论", "≤4 汉字"),
        ("nle_tracks", "合成轨道名 3 项", "原创矢量轨，非原片画面"),
        ("outro", "收束大字", "≤16 汉字"),
        ("subtitles", "6 段单行字幕", "底部 y=1173..1257 蓝底宋体，≤20 汉字"),
    ]
    slot_html = "\n".join(
        f"<tr><td><code>{k}</code></td><td>{label}</td><td>{esc(str(ep.get(k.split(' / ')[0], '')))}</td><td>{rule}</td></tr>"
        for k, label, rule in slot_rows
    )
    cmp_html = "\n".join(
        f'<figure><img src="comparisons/{c["filename"]}" alt="{esc(c["title"])}"><figcaption>'
        f"{esc(c['group'])} · {esc(c['title'])} · "
        f"{'模拟反例 / 非原片实测' if c['is_simulated'] else '实测正例 / 原片同帧'}</figcaption></figure>"
        for c in comparisons
    )
    listen_html = "\n".join(
        f"<tr><td>{lp['index']}</td><td>{fmt_tc(lp['time_s'])}</td><td>{lp['group']}</td>"
        f"<td>{esc(lp['label'])}</td><td>{esc(lp['category_by_measurement'])}</td>"
        f"<td>{lp['volumedetect']['mean_volume_db']} / {lp['volumedetect']['max_volume_db']} dB</td>"
        f'<td><audio controls preload="none" src="{lp["sfx_ref"]}"></audio></td></tr>'
        for lp in pacing["listen_points"]
    )
    blank_html = "、".join(
        f"{fmt_tc(b['start_s'])}（{b['duration_s']:.2f}s）" for b in pacing["blank_beats_ge_0p8s"]
    )
    html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>neon-geek-dark · kit/pilot 离线试跑看板</title>
<style>
:root{{--bg:#080909;--card:#14171C;--line:#2A2E35;--txt:#F3F4F6;--mut:#9CA3AF;--accent:#{ {"lime": "CDFF32", "cyan": "00F0FF", "amber": "FFB800", "coral": "FF5E3A"}.get(ep.get("accent", "cyan"), "00F0FF") };--red:#EF4444;--green:#22C55E;}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--txt);font:15px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}}
header{{padding:26px 32px;border-bottom:1px solid var(--line);background:linear-gradient(120deg,#0C0E10,#11161B)}}
h1{{margin:0 0 6px;font-size:26px}} h2{{margin:34px 0 14px;font-size:20px;border-left:4px solid var(--accent);padding-left:12px}} h3{{margin:18px 0 8px;font-size:16px;color:var(--accent)}}
main{{max-width:1480px;margin:0 auto;padding:10px 32px 60px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin:12px 0}}
.mut{{color:var(--mut)}} .mono{{font-family:ui-monospace,Menlo,monospace;font-size:13px}}
.tag{{display:inline-block;padding:2px 8px;border-radius:6px;font-size:12px;border:1px solid var(--line);color:var(--accent);margin-right:6px}}
.tag.real{{color:var(--green);border-color:#23533A}} .tag.sim{{color:var(--red);border-color:#5A2323}}
img{{max-width:100%;display:block;border-radius:8px}}
table{{width:100%;border-collapse:collapse;font-size:13px}} th,td{{border-bottom:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top}} th{{color:var(--mut);font-weight:600}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:16px}} @media(max-width:980px){{.grid2{{grid-template-columns:1fr}}}}
.sync{{display:grid;grid-template-columns:1fr 1fr;gap:16px}} .sync video{{width:100%;background:#000;border:1px solid var(--line);border-radius:10px}}
.controls{{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:12px 0}}
button,select{{background:#1E242B;color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px 12px;font-size:14px;cursor:pointer}}
button:hover{{border-color:var(--accent)}} button.primary{{background:var(--accent);color:#061317;border-color:var(--accent);font-weight:700}}
.clips{{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}}
.clip{{background:#101317;border:1px solid var(--line);border-radius:10px;padding:10px}} .clip b{{color:var(--accent)}}
.check li{{margin:7px 0}} .check code{{color:var(--accent)}}
figure{{margin:0}} figcaption{{font-size:12px;color:var(--mut);padding:6px 2px}}
.cmp-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}}
.warn{{border-left:4px solid var(--red);background:#221010;padding:10px 14px;border-radius:8px}}
</style>
</head>
<body>
<header>
<h1>neon-geek-dark · kit/pilot 离线试跑看板</h1>
<div class="mut">唯一外部参考：<span class="mono">{esc(source.name)}</span> ｜ 演示片 <span class="mono">{demo_probe["width"]}x{demo_probe["height"]} @ {demo_probe["fps"]}fps / {demo_probe["duration_s"]}s / {demo_probe["video_codec"]} / 音轨:{"有" if demo_probe["audio_present"] else "无"}</span></div>
<div style="margin-top:8px"><span class="tag real">实测</span> 11 条原图原声切片 · 8 个原声听点 · ffprobe / volumedetect / 帧差 <span class="tag sim">模拟反例 / 非原片实测</span> 3 组同帧对照（仅风格规则差异）</div>
</header>
<main>
<h2>1. 总览与 11 条实测切片</h2>
<div class="card">
<img src="contact_sheet_3x3.jpg" alt="9宫格切片总览">
<p class="mut" style="margin:10px 0 0">9 宫格取 G01–G09 代表帧；G10、G11 见下表与同步播放器。所有切片直接裁自 <code>source_video</code>，H.264 + AAC，不改色、不加字、不配乐。</p>
</div>
<div class="clips" id="clipGrid"></div>

<h2>2. 跨期不变量（不可照搬清单）</h2>
<div class="grid2">
<div class="card">
<h3>必须保持不变</h3>
<ul class="check">
<li><span class="tag real">实测口径</span> 4:3 <code>1920x1440</code>，左右 4.2% 安全边距，底部 <code>y=1173..1257</code> 单行蓝底 <code>#285873</code> 粗宋字幕硬切直出。</li>
<li>单期锁一套主强调色（lime/cyan/amber/coral），暗拼砖/微点阵/纯黑底 70/20/10 占比，整片不混色。</li>
<li>游戏化章节条 + 编号轨 + 四角瞄准线；左下 300px 正圆真人窗仅承载实拍 A-roll（本离线演示保留虚线占位，不放静态头像）。</li>
<li>提示词暖白卡非活跃行压灰 25% + 活跃行左→右荧光扫光；62% 暗幕聚光挖孔不侵入字幕带。</li>
<li>切片原图原声不改色、不加字、不配乐；演示片无配乐、无原片画面。</li>
</ul>
</div>
<div class="card">
<h3>严禁照搬 / 反例边界</h3>
<div class="warn">以下内容属于<strong>模拟反例 / 非原片实测</strong>，仅用于规则对照，绝不可当作实测素材：</div>
<ul class="check">
<li>不得把原片人物、口播、水印、私有字幕文案直接搬进新片；演示片使用 <code>episode.json</code> 原创内容与合成矢量轨道。</li>
<li>不得混用多套荧光强调色、不得让花字侵入底部字幕安全带、不得抬灰暗底或用伪粗体替代正版字阶。</li>
<li>不得生成或下载音乐；不得把 <code>sfx_refs/</code> 原声听点当作新音效库使用。</li>
</ul>
</div>
</div>

<h2>3. 每期必换槽（只改 episode.json 并重跑）</h2>
<div class="card">
<table><thead><tr><th>槽位</th><th>含义</th><th>当前值</th><th>约束</th></tr></thead><tbody>{slot_html}</tbody></table>
<p class="mut" style="margin-bottom:0">重跑命令：<code class="mono">~/.agent-reach-venv/bin/python neon_pilot.py "&lt;.../neon-geek-dark/kit&gt;"</code>；脚本仅覆盖自身产物，不删文件、不触及 kit 其他资产。</p>
</div>

<h2>4. 切片与原创演示同步并排</h2>
<div class="card">
<div class="controls">
<select id="clipSelect"></select>
<button id="playBoth" class="primary">▶ 同步播放</button>
<button id="pauseBoth">⏸ 同步暂停</button>
<button id="resetBoth">↺ 归位</button>
<label><input type="checkbox" id="syncToggle" checked> 时间同步（按选中切片 ↔ 对应演示场景映射）</label>
<span class="mono mut" id="syncStatus">待播</span>
</div>
<div class="sync">
<div><h3>原片实测切片（参考）</h3><video id="refVideo" controls preload="metadata" playsinline></video></div>
<div><h3>kit 原创换槽演示（无配乐 / 无原片画面）</h3><video id="demoVideo" controls preload="metadata" playsinline src="demo_4x3.mp4"></video></div>
</div>
<p class="mut">映射表：11 条切片按固定顺序循环对应 6 个演示场景（0–4 / 4–9 / 9–14.5 / 14.5–19.5 / 19.5–24 / 24–28s）。拖动任一progress 时另一路按场景归一化进度跟随（漂移 &gt; 0.30s 才校正，避免回环）。</p>
</div>

<h2>5. 同帧正例 / 模拟反例对照（3 组）</h2>
<div class="card">
<p class="mut">同帧同源，仅施加风格规则差异；绿色条为 <span class="tag real">实测正例 / 原片同帧</span>，红色条为 <span class="tag sim">模拟反例 / 非原片实测</span>，顶栏标注为对照标识而非风格规则本身。</p>
<div class="cmp-grid">{cmp_html}</div>
</div>

<h2>6. 三项自查：质感 / 动作节奏 / 声音</h2>
<div class="grid2">
<div class="card check">
<h3>① 质感自查</h3>
<ul>
<li><span class="tag real">实测</span> 切片保持原片暗拼砖/微点阵/暖白卡质感：见 <a href="contact_sheet_3x3.jpg">9 宫格</a> 与 <code>clips/</code>。</li>
<li><span class="tag real">实测</span> 演示由 <code>kit/neon_geek_kit.py</code> 渲染：暗拼砖 + 点阵底、毛玻璃虚线内框、暖白压灰卡、倾斜贴纸签、蓝底粗宋字幕，见 <code>demo_frames/</code>。</li>
<li><span class="tag sim">模拟反例</span> 三组对照逐项标出混色、安全带失守、暗底抬灰的禁止效果。</li>
<li>核对方式：并排播放第 4 节两路视频，对照 <code>demo_frames/04_cost_verdict.png</code> 与 <code>comparisons/</code>。</li>
</ul>
</div>
<div class="card check">
<h3>② 动作节奏自查</h3>
<ul>
<li><span class="tag real">实测</span> 整片秒级硬切 <code>{pacing["hard_cuts_1fps_total"]}</code> 次（<code>{pacing["hard_cut_density_per_min"]}</code> 次/分），≥0.8s 章节空拍：{blank_html}。</li>
<li><span class="tag real">实测</span> 11 条切点帧差与声压跳变见 <a href="measurements.md">measurements.md</a> 第 2 节。</li>
<li>演示 6 场景 28s：起势 → 章节解锁 → 逐行扫光 → 体量对照盖章 → 逐轨扫描 → 收束，字幕硬切、无叠化黑场。</li>
<li>核对方式：第 4 节同步播放时观察章节卡清屏与空拍位置是否与 <a href="pacing_sound_palette.md">pacing_sound_palette.md</a> 一致。</li>
</ul>
</div>
</div>
<div class="card check">
<h3>③ 声音自查</h3>
<ul>
<li><span class="tag real">实测</span> 全部切片含原声 AAC（44100Hz/2ch），<code>volumedetect</code> 均值/峰值逐条列于 <a href="measurements.md">measurements.md</a>。</li>
<li><span class="tag real">实测</span> 8 个原声听点（<code>sfx_refs/</code>）仅有窗口摘录，不生成/下载音乐；演示片 <code>-an</code> 无音轨。</li>
<li>核对方式：逐条听 <code>sfx_refs/</code> 并在切片中定位章节空拍与高瞬态起音；<strong>本页不含主观听感评分</strong>。</li>
</ul>
<table><thead><tr><th>#</th><th>时码</th><th>组</th><th>听点</th><th>实测分类</th><th>mean / max</th><th>本地原声听点</th></tr></thead><tbody>{listen_html}</tbody></table>
</div>

<h2>7. 实测限制</h2>
<div class="card check">
<ul>
<li><code>volumedetect</code> 为整段统计；切点帧差取 160x90 缩略帧均值绝对差，受运动与压缩影响；声压用 16kHz 单声道 RMS，非 LUFS。</li>
<li>空拍来自 <code>silencedetect(-38dB:d=0.35)</code>，不能区分静音与极低底噪；字幕硬切以秒级画面硬切密度近似，未逐帧人工标注。</li>
<li>三项自查均可在 <code>demo_4x3.mp4</code> 离线打开前提下逐项核对；所有反例均已明确标注 <strong>模拟反例 / 非原片实测</strong>。</li>
</ul>
</div>
</main>
<script>
const DATA = {data_json};
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"]/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}})[c]);
const clipGrid = $('clipGrid'), clipSelect = $('clipSelect');
DATA.clips.forEach((c, i) => {{
  const box = document.createElement('div'); box.className = 'clip';
  box.innerHTML = `<b>${{esc(c.path.split('/').pop())}}</b><div class="mut mono">${{c.start.toFixed(2)}}s · ${{c.duration.toFixed(2)}}s · 源时码 ${{esc(c.source_timecode)}}</div><div>${{esc(c.name)}}</div><div class="mono mut">${{c.probe.width}}x${{c.probe.height}} · ${{c.probe.audio_codec}} · ${{c.volumedetect.mean_volume_db}} dB</div>`;
  clipGrid.appendChild(box);
  const opt = document.createElement('option'); opt.value = String(i);
  opt.textContent = `${{c.name}}  (${{c.start.toFixed(2)}}s)`; clipSelect.appendChild(opt);
}});
const refV = $('refVideo'), demoV = $('demoVideo');
let current = 0, lastSync = 0;
function selectClip(i, seekDemo = true) {{
  current = Number(i); clipSelect.value = String(current);
  const c = DATA.clips[current];
  refV.pause(); demoV.pause();
  refV.src = c.path; refV.load();
  if (seekDemo) demoV.currentTime = c.demo_scene[0] + 0.001;
  $('syncStatus').textContent = `已选 ${{c.name}} → 演示场景 ${{c.demo_scene[0].toFixed(1)}}–${{c.demo_scene[1].toFixed(1)}}s`;
}}
function syncFromRef() {{
  if (!$('syncToggle').checked || refV.paused || !isFinite(refV.duration) || refV.duration <= 0) return;
  const c = DATA.clips[current], [a, b] = c.demo_scene;
  const target = a + Math.min(1, refV.currentTime / c.duration) * (b - a);
  const now = performance.now();
  if (now - lastSync > 120 && Math.abs(demoV.currentTime - target) > 0.30) {{
    demoV.currentTime = target; lastSync = now;
  }}
  $('syncStatus').textContent = `参考 ${{refV.currentTime.toFixed(2)}}s / ${{refV.duration.toFixed(2)}}s  ↔  演示 ${{demoV.currentTime.toFixed(2)}}s`;
}}
function syncFromDemo() {{
  if (!$('syncToggle').checked || demoV.paused) return;
  const c = DATA.clips[current], [a, b] = c.demo_scene;
  if (demoV.currentTime < a || demoV.currentTime > b) return;
  const target = c.duration * (demoV.currentTime - a) / Math.max(0.01, b - a);
  const now = performance.now();
  if (now - lastSync > 120 && Math.abs(refV.currentTime - target) > 0.30) {{
    refV.currentTime = Math.min(c.duration - 0.02, target); lastSync = now;
  }}
}}
refV.addEventListener('timeupdate', syncFromRef);
demoV.addEventListener('timeupdate', syncFromDemo);
clipSelect.addEventListener('change', e => selectClip(e.target.value));
$('playBoth').addEventListener('click', () => {{
  const c = DATA.clips[current];
  if (Math.abs(demoV.currentTime - c.demo_scene[0]) > 0.4) demoV.currentTime = c.demo_scene[0] + 0.001;
  const p1 = refV.play(), p2 = demoV.play();
  Promise.allSettled([p1, p2]).then(() => {{}});
}});
$('pauseBoth').addEventListener('click', () => {{ refV.pause(); demoV.pause(); }});
$('resetBoth').addEventListener('click', () => selectClip(current, true));
refV.addEventListener('ended', () => demoV.pause());
selectClip(0);
</script>
</body>
</html>
"""
    (pilot / "index.html").write_text(html, encoding="utf-8")


def esc(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def main() -> None:
    ap = argparse.ArgumentParser(description="neon-geek-dark kit/pilot offline pilot builder")
    ap.add_argument("kit", help="path to neon-geek-dark/kit")
    args = ap.parse_args()
    kit = Path(args.kit).expanduser().resolve()
    if not kit.is_dir():
        raise SystemExit(f"kit not found: {kit}")
    style_json = kit.parent / "neon-geek-dark.json"
    audit_json = kit / "shot_coverage_audit.json"
    for p in (style_json, audit_json, kit / "neon_geek_kit.py"):
        if not p.is_file():
            raise SystemExit(f"required kit input missing: {p}")
    source = Path(json.loads(style_json.read_text(encoding="utf-8"))["source_video"]).expanduser()
    if not source.is_file():
        raise SystemExit(f"source_video not found: {source}")
    audit = json.loads(audit_json.read_text(encoding="utf-8"))
    pilot = kit / "pilot"
    dirs = ensure_dirs(pilot)
    ep = load_episode(pilot)
    t0 = time.time()

    print("[1/7] cutting 11 original-audio clips ...", flush=True)
    clips, clips_json = build_clips(kit, pilot, source, audit, dirs)
    print("[2/7] audio decode + pace / silence / cutpoint measurements ...", flush=True)
    audio = decode_audio_mono(source)
    cutpoints = build_cutpoint_measurements(source, audio, clips)
    pacing = build_pacing_and_sfx(kit, pilot, source, audit, dirs, audio, clips)
    print("[3/7] measurements.json / measurements.md / pacing_sound_palette.md ...", flush=True)
    write_measurements(pilot, source, clips, cutpoints, pacing)
    write_pacing_palette(pilot, pacing)
    print("[4/7] 3x3 contact sheet ...", flush=True)
    build_contact_sheet(kit, pilot, source, clips)
    print("[5/7] 3 same-frame positive / simulated-negative comparisons ...", flush=True)
    comparisons = build_comparisons(kit, pilot, source, clips)
    print("[6/7] rendering 4:3 original demo via kit ...", flush=True)
    demo_info = build_demo(kit, pilot, ep, dirs)
    print("[7/7] index.html ...", flush=True)
    build_index(pilot, source, ep, clips_json, clips, comparisons, pacing, demo_info)
    print(f"done in {time.time() - t0:.1f}s -> {pilot}", flush=True)


if __name__ == "__main__":
    main()
