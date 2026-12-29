"""Probe one rendered video and its audio. Never declares editorial acceptance."""
import argparse
import hashlib
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path


def probe(path, *args):
    result = subprocess.run(["ffprobe", "-v", "error", *args, "-of", "json", str(path)],
                            capture_output=True, check=True)
    if result.stderr:
        raise ValueError(result.stderr.decode(errors="replace")[:500])
    return json.loads(result.stdout)


def inspect(path, fps, size, count):
    with path.open("rb") as source:
        version = hashlib.file_digest(source, "sha256").hexdigest()
    streams = probe(path, "-show_streams")["streams"]
    videos = [s for s in streams if s["codec_type"] == "video"]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    v, a = videos[0], audio[0] if audio else {}
    frames = probe(path, "-select_streams", "v:0", "-show_entries",
                   "frame=pts_time,key_frame,pict_type")["frames"]
    pts = [float(f["pts_time"]) for f in frames]
    keys = [i for i, f in enumerate(frames) if f["key_frame"]]
    duration = float(v["duration"])
    boundaries = [pts[i] for i in keys] + [pts[0] + duration]
    gaps = [end - start for start, end in zip(boundaries, boundaries[1:])]
    gop = max(gaps, default=None)
    b_frames = sum(f["pict_type"] == "B" for f in frames)
    delta = float(abs(Fraction(v["duration"]) - Fraction(a["duration"]))) if a else None
    offset = float(abs(Fraction(v["start_time"]) - Fraction(a["start_time"]))) if a else None
    decode = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i",
                             str(path), "-map", "0:v", "-map", "0:a?", "-f", "null", "-"],
                            capture_output=True)
    resolution = f"{v['width']}x{v['height']}"
    color = [v.get(k) for k in ("color_range", "color_space", "color_primaries", "color_transfer")]
    checks = dict(
        decode=decode.returncode == 0 and not decode.stderr,
        single_video=len(videos) == 1,
        profile=(v["codec_name"], v.get("profile")) == ("h264", "High"),
        resolution=resolution == size, frames=len(frames) == count,
        fps=Fraction(v["avg_frame_rate"]) == fps,
        cadence=all(abs(t - pts[0] - i / float(fps)) <= 0.000002 for i, t in enumerate(pts)),
        no_B=b_frames == 0, gop_1s=bool(keys) and keys[0] == 0 and gop <= 1.000001,
        bt709_tv=color == ["tv", "bt709", "bt709", "bt709"],
        audio=len(audio) == 1 and (a.get("codec_name"), a.get("sample_rate"),
                                   a.get("channels")) == ("aac", "48000", 2),
        duration_delta=delta is not None and delta < .02,
        start_delta=offset is not None and offset < .02)
    return dict(result="pass" if all(checks.values()) else "fail", sha256=version,
                video=v["codec_name"], profile=v.get("profile"), color=color,
                audio=[a.get(k) for k in ("codec_name", "sample_rate", "channels")],
                duration=duration, frames=len(pts), resolution=resolution, fps=v["avg_frame_rate"],
                B_frames=b_frames, key_frames=keys, max_gop_sec=gop, av_delta=delta,
                start_delta=offset, checks=checks, failed=[k for k, ok in checks.items() if not ok])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--fps", type=Fraction, required=True)
    parser.add_argument("--size", required=True)
    parser.add_argument("--frames", type=int, required=True)
    parser.add_argument("--render-source-sha256")
    args = parser.parse_args()
    if args.fps <= 0 or args.frames <= 0:
        parser.error("positive fps and frame count required")
    try:
        report = inspect(args.path.resolve(), args.fps, args.size, args.frames)
    except (OSError, subprocess.SubprocessError, KeyError, IndexError, ValueError,
            TypeError, ZeroDivisionError) as exc:
        report = dict(result="pending", error=str(exc))
    report.update(scope="media_subset_only", path=str(args.path),
                  target=dict(fps=str(args.fps), size=args.size, frames=args.frames),
                  unverified=["content_sync", "creative", "playback", "project"])
    if args.render_source_sha256:
        report["render_source_sha256"] = args.render_source_sha256
    print(json.dumps(report, indent=2, ensure_ascii=False))
    sys.exit({"pass": 0, "fail": 1, "pending": 2}[report["result"]])
