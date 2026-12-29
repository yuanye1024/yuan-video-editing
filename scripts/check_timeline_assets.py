"""Check independently planned, pre-cut 1x video slots before and after assembly."""
import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path


def _measure(path):
    # Area averaging preserves clip brightness and avoids sending full HD via a pipe.
    command = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path),
               "-map", "0:v:0", "-vf", "format=gray,scale=32:32:flags=area",
               "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    raw = subprocess.check_output(command, stderr=subprocess.PIPE)
    size = 32 * 32
    if not raw or len(raw) % size:
        raise ValueError("missing or incomplete decoded frames")
    return [sum(raw[i:i+size]) / size for i in range(0, len(raw), size)]


def inspect_clip(item, default_min_luma=35, default_tolerance=2, base=Path.cwd(), segment=None, fps=None):
    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
        raise ValueError("each clip needs a string id")
    path = (base / Path(item.get("path", "")).expanduser()).resolve()
    if not path.is_file():
        return {"id": item["id"], "result": "fail", "code": "missing_file", "path": str(path)}
    target = item.get("target_frames")
    tolerance = item.get("frame_tolerance", default_tolerance)
    min_luma = item.get("min_mean_luma", default_min_luma)
    if type(target) is not int or target <= 0 or type(tolerance) is not int or tolerance < 0:
        raise ValueError(f"{item['id']}: positive target_frames and nonnegative frame tolerance required")
    if type(min_luma) not in (int, float) or not 0 < min_luma <= 255:
        raise ValueError("invalid min_mean_luma")
    reason = item.get("dark_reason", "") if item.get("allow_dark") is True else ""
    if item.get("allow_dark") is True and (not isinstance(reason, str) or not reason.strip()):
        raise ValueError(f"{item['id']}: missing dark_reason")
    try:
        with path.open("rb") as f:
            sha = hashlib.file_digest(f, "sha256").hexdigest()
        means = _measure(path)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"id": item["id"], "result": "pending", "error": str(exc)}
    actual, mean = len(means), sum(means) / len(means)
    findings = []
    if item.get("expected_sha256") is not None and item["expected_sha256"] != sha:
        findings.append({"code": "wrong_asset"})
    if abs(actual - target) > tolerance:
        findings.append({"code": "frame_count_mismatch", "actual": actual, "target": target,
                         "tolerance": tolerance})
    if not reason and mean < min_luma:
        findings.append({"code": "unexpected_dark_material", "mean_luma": mean, "threshold": min_luma})
    if segment is not None:
        if Path(segment["path"]).resolve() != path:
            findings.append({"code": "wrong_slot_asset"})
        for key in ("source_timerange", "target_timerange"):
            tr = segment[key]
            start = round(tr["start"] * fps / 1e6)
            count = round((tr["start"] + tr["duration"]) * fps / 1e6) - start
            expected_start = item.get("start_frame") if key == "target_timerange" else 0
            if count != target or (expected_start is not None and start != expected_start):
                findings.append({"code": "slot_range_mismatch", "range": key, "start": start,
                                 "frames": count, "target": target})
        if segment.get("speed", 1) != 1:
            findings.append({"code": "unexpected_retime"})
    return {"id": item["id"], "path": str(path), "sha256": sha,
            "result": "fail" if findings else "pass", "actual_frames": actual,
            "target_frames": target, "min_mean_luma": min(means), "dark_reason": reason,
            "mean_luma": round(mean, 3), "findings": findings}


def check(manifest, draft=None, base=Path.cwd()):
    clips = manifest.get("clips") if isinstance(manifest, dict) else None
    if not isinstance(clips, list) or not clips:
        raise ValueError("manifest.clips must be a non-empty array")
    if len({item["id"] for item in clips}) != len(clips):
        raise ValueError("duplicate clip id")
    slots, fps = [None] * len(clips), None
    if draft is not None:
        fps = float(draft["fps"])
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError("invalid project fps")
        videos = {m["id"]: m["path"] for m in draft["materials"]["videos"]}
        tracks = [t for t in draft["tracks"] if t.get("type") == "video"]
        if "track_id" in manifest:
            tracks = [t for t in tracks if t["id"] == manifest["track_id"]]
        if not tracks or len(tracks[0]["segments"]) != len(clips):
            raise ValueError("missing track or incomplete V1 coverage")
        slots = [dict(seg, path=videos[seg["material_id"]]) for seg in tracks[0]["segments"]]
    reports = [inspect_clip(item, manifest.get("default_min_mean_luma", 35),
                            manifest.get("default_frame_tolerance", 2), base, slot, fps)
               for item, slot in zip(clips, slots)]
    result = ("fail" if any(x["result"] == "fail" for x in reports) else
              "pending" if any(x["result"] == "pending" for x in reports) else "pass")
    return {"result": result, "clips": reports, "assembled": draft is not None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--draft", type=Path)
    args = parser.parse_args()
    try:
        draft = json.loads(args.draft.read_text()) if args.draft else None
        report = check(json.loads(args.manifest.read_text()), draft, args.manifest.resolve().parent)
        for name, path in (("manifest", args.manifest), ("draft", args.draft)):
            if path:
                report[name] = str(path.resolve())
                report[name + "_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        report = {"result": "pending", "error": str(exc)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit({"pass": 0, "fail": 1, "pending": 2}[report["result"]])


if __name__ == "__main__":
    main()
