"""Machine gate for audio redlines: forbidden SFX, >4kHz centroid, density, and true peak."""
import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import wave
from collections import Counter
from pathlib import Path

FORBIDDEN_STEM_EXACT = {
    "click",
    "pk-camera-ui-zoom-in",
    "pk-scifi-hitech-bleep",
    "pk-scifi-scifi-click",
    "pk-transition-sweep-scifi-fast",
    "pk-text-marker-pen-line",
    "pk-impact-hit-fast-exciting",
}
DING_PATTERN = re.compile(r"(?:^|[_\-\s.])ding(?:$|[_\-\s.\d]|_?\d+ms)", re.IGNORECASE)
PEAK_RE = re.compile(r"^\s*Peak:\s*([-+]?\d+(?:\.\d+)?)\s*dBFS", re.MULTILINE)
LUFS_RE = re.compile(r"^\s*I:\s*([-+]?\d+(?:\.\d+)?)\s*LUFS", re.MULTILINE)


def is_forbidden_name(path_str):
    name = Path(path_str).name
    stem = Path(path_str).stem.lower()
    if stem in FORBIDDEN_STEM_EXACT:
        return f"forbidden_exact:{name}"
    if DING_PATTERN.search(stem):
        return f"forbidden_ding:{name}"
    return None


def _decode_pcm_mono_48k(audio_path):
    path = Path(audio_path)
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path), "rb") as wf:
                sr = wf.getframerate()
                sw = wf.getsampwidth()
                ch = wf.getnchannels()
                raw = wf.readframes(wf.getnframes())
            if sw == 2 and raw:
                import array
                samples = array.array("h")
                samples.frombytes(raw)
                if ch > 1:
                    mono = [sum(samples[i:i + ch]) / ch for i in range(0, len(samples), ch)]
                else:
                    mono = list(samples)
                return [s / 32768.0 for s in mono], sr
        except (wave.Error, EOFError):
            pass
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg required to decode non-PCM audio")
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(path), "-ac", "1", "-ar", "48000", "-f", "s16le", "-"],
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"ffmpeg decode failed for {path}: {proc.stderr.decode(errors='ignore').strip()}")
    import array
    samples = array.array("h")
    samples.frombytes(proc.stdout)
    return [s / 32768.0 for s in samples], 48000


def measure_spectral_centroid_hz(audio_path):
    samples, sr = _decode_pcm_mono_48k(audio_path)
    if not samples:
        raise ValueError(f"empty audio: {audio_path}")
    # Trim leading/trailing near-silence so active transient defines centroid.
    peak = max(abs(x) for x in samples)
    if peak < 1e-6:
        return 0.0, peak
    thresh = peak * 0.05
    start = next((i for i, x in enumerate(samples) if abs(x) >= thresh), 0)
    end = len(samples) - next((i for i, x in enumerate(reversed(samples)) if abs(x) >= thresh), 0)
    active = samples[start:max(start + 256, end)]
    # Cap window to 1.5s from onset for speed & transient relevance.
    max_n = min(len(active), int(sr * 1.5))
    active = active[:max_n]
    try:
        import numpy as np
        arr = np.asarray(active, dtype=np.float64)
        win = np.hanning(len(arr))
        spec = np.abs(np.fft.rfft(arr * win))
        freqs = np.fft.rfftfreq(len(arr), d=1.0 / sr)
        denom = float(spec.sum())
        centroid = float((freqs * spec).sum() / denom) if denom > 0 else 0.0
    except ImportError:
        # Pure-Python fallback via power-of-2 DFT on short window (max 2048 samples).
        n = 1
        while n * 2 <= min(len(active), 2048):
            n *= 2
        buf = active[:n]
        half = n // 2
        num = 0.0
        den = 0.0
        for k in range(1, half + 1):
            re_v = 0.0
            im_v = 0.0
            ang_step = -2.0 * math.pi * k / n
            for idx, val in enumerate(buf):
                ang = ang_step * idx
                re_v += val * math.cos(ang)
                im_v += val * math.sin(ang)
            mag = math.hypot(re_v, im_v)
            freq = k * sr / n
            num += freq * mag
            den += mag
        centroid = num / den if den > 0 else 0.0
    return round(centroid, 1), round(20.0 * math.log10(peak), 2)


def probe_media_audio(media_path):
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("ffmpeg and ffprobe required for --media check")
    probe = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type,duration", "-of", "json", str(media_path)],
        capture_output=True, text=True,
    )
    if probe.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {probe.stderr.strip()}")
    streams = json.loads(probe.stdout).get("streams", [])
    if not streams:
        return {"has_audio": False, "true_peak_dbtp": None, "integrated_lufs": None}
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-i", str(media_path), "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    stderr = proc.stderr
    peaks = PEAK_RE.findall(stderr)
    lufs = LUFS_RE.findall(stderr)
    return {
        "has_audio": True,
        "true_peak_dbtp": float(peaks[-1]) if peaks else None,
        "integrated_lufs": float(lufs[-1]) if lufs else None,
    }


def inspect_sfx_items(items, max_centroid_hz=4000.0, warn_centroid_hz=2600.0):
    violations = []
    warnings = []
    pending = []
    details = []
    cache = {}
    for idx, item in enumerate(items):
        file_ref = item["file"] if isinstance(item, dict) else str(item)
        shot = item.get("shot") if isinstance(item, dict) else None
        time_s = item.get("time") if isinstance(item, dict) else None
        entry = {"index": idx, "file": file_ref}
        if shot is not None:
            entry["shot"] = shot
        if time_s is not None:
            entry["time"] = time_s

        ban = is_forbidden_name(file_ref)
        if ban:
            violations.append({"code": "forbidden_sfx_name", "detail": ban, "file": file_ref, "shot": shot, "time": time_s})
            entry["forbidden"] = ban

        p = Path(file_ref).expanduser()
        if not p.is_file():
            pending.append({"code": "missing_sfx_file", "file": file_ref, "shot": shot, "time": time_s})
            entry["status"] = "missing"
            details.append(entry)
            continue

        resolved = str(p.resolve())
        if resolved not in cache:
            cache[resolved] = measure_spectral_centroid_hz(p)
        centroid_hz, peak_dbfs = cache[resolved]
        entry["centroid_hz"] = centroid_hz
        entry["peak_dbfs"] = peak_dbfs
        if centroid_hz > max_centroid_hz:
            violations.append({
                "code": "harsh_high_frequency_sfx",
                "centroid_hz": centroid_hz,
                "limit_hz": max_centroid_hz,
                "file": file_ref,
                "shot": shot,
                "time": time_s,
            })
            entry["status"] = "fail"
        elif centroid_hz > warn_centroid_hz:
            warnings.append({
                "code": "centroid_above_warm_target",
                "centroid_hz": centroid_hz,
                "warm_target_hz": warn_centroid_hz,
                "file": file_ref,
                "shot": shot,
            })
            entry["status"] = "warn"
        else:
            entry["status"] = "pass"
        details.append(entry)
    return details, violations, warnings, pending


def count_density_units(items, cluster_window_ms=250):
    """Count audible action groups instead of blindly counting every layer."""
    explicit = [x.get("event_group") for x in items if isinstance(x, dict)]
    if any(group for group in explicit):
        groups = {group for group in explicit if group}
        ungrouped = sum(1 for group in explicit if not group)
        return len(groups) + ungrouped
    timed = []
    untimed = 0
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("time"), (int, float)):
            untimed += 1
            continue
        timed.append((item.get("shot") or "__all__", float(item["time"]), item))
    timed.sort(key=lambda row: (row[0], row[1]))
    count = 0
    last_by_shot = {}
    for shot, time_s, _ in timed:
        previous = last_by_shot.get(shot)
        if previous is None or (time_s - previous) * 1000.0 > cluster_window_ms:
            count += 1
        last_by_shot[shot] = time_s
    return count + untimed


def evaluate(media=None, sfx_manifest=None, sfx_files=None, max_centroid_hz=4000.0,
             warn_centroid_hz=2600.0, max_true_peak=-1.0, max_density=14.0, max_per_shot=2,
             density_policy="warn", cluster_window_ms=250):
    if density_policy not in {"warn", "fail"}:
        raise ValueError("density_policy must be warn or fail")
    if not media and not sfx_manifest and not sfx_files:
        raise ValueError("at least one of --media, --sfx-manifest, or --sfx-files is required")
    violations = []
    warnings = []
    pending = []
    checks = {}

    if media:
        m_path = Path(media).expanduser()
        if not m_path.is_file():
            pending.append({"code": "missing_media", "file": str(media)})
        else:
            audio_info = probe_media_audio(m_path)
            checks["media_audio"] = audio_info
            if not audio_info["has_audio"]:
                violations.append({"code": "no_audio_stream", "file": str(media)})
            elif audio_info["true_peak_dbtp"] is None:
                pending.append({"code": "true_peak_unmeasured", "file": str(media)})
            elif audio_info["true_peak_dbtp"] > max_true_peak:
                violations.append({
                    "code": "true_peak_exceeded",
                    "true_peak_dbtp": audio_info["true_peak_dbtp"],
                    "limit_dbtp": max_true_peak,
                    "file": str(media),
                })

    sfx_items = []
    duration_sec = None
    if sfx_manifest:
        raw = json.loads(Path(sfx_manifest).read_text())
        if isinstance(raw, list):
            sfx_items.extend(raw)
        elif isinstance(raw, dict):
            duration_sec = raw.get("duration_sec")
            sfx_items.extend(raw.get("events", []))
        else:
            raise ValueError("sfx manifest must be JSON object or list")
    if sfx_files:
        sfx_items.extend({"file": f} for f in sfx_files)

    if sfx_items:
        details, s_viol, s_warn, s_pend = inspect_sfx_items(
            sfx_items, max_centroid_hz=max_centroid_hz, warn_centroid_hz=warn_centroid_hz
        )
        violations.extend(s_viol)
        warnings.extend(s_warn)
        pending.extend(s_pend)
        checks["sfx_files"] = details
        if duration_sec is not None:
            if not isinstance(duration_sec, (int, float)) or duration_sec <= 0:
                raise ValueError("duration_sec must be positive")
            density_units = count_density_units(sfx_items, cluster_window_ms=cluster_window_ms)
            density = round(density_units / (duration_sec / 60.0), 2)
            checks["sfx_density_per_min"] = density
            checks["sfx_density_units"] = density_units
            checks["sfx_density_policy"] = density_policy
            if density > max_density:
                finding = {
                    "code": "sfx_density_exceeded",
                    "events_per_min": density,
                    "limit_per_min": max_density,
                    "event_count": len(sfx_items),
                    "density_units": density_units,
                    "policy": density_policy,
                    "duration_sec": duration_sec,
                }
                if density_policy == "fail":
                    violations.append(finding)
                else:
                    warnings.append(finding)
        shot_counts = Counter(x["shot"] for x in sfx_items if isinstance(x, dict) and x.get("shot"))
        if shot_counts:
            over = {k: v for k, v in shot_counts.items() if v > max_per_shot}
            checks["sfx_per_shot_over_limit"] = over
            for shot, cnt in sorted(over.items()):
                warnings.append({"code": "sfx_shot_dense", "shot": shot, "count": cnt, "limit": max_per_shot})

    if violations:
        result = "fail"
    elif pending:
        result = "pending"
    else:
        result = "pass"
    return {
        "result": result,
        "checks": checks,
        "violations": violations,
        "warnings": warnings,
        "pending": pending,
    }


def main():
    parser = argparse.ArgumentParser(description="Check audio redlines (forbidden SFX, centroid <= 4kHz, density, true peak <= -1dBTP).")
    parser.add_argument("--media", help="Rendered media or mix file for true peak check")
    parser.add_argument("--sfx-manifest", help="JSON manifest with duration_sec and events[{file, shot?, time?}]")
    parser.add_argument("--sfx-files", nargs="*", help="Direct SFX file paths to check")
    parser.add_argument("--max-centroid-hz", type=float, default=4000.0)
    parser.add_argument("--warn-centroid-hz", type=float, default=2600.0)
    parser.add_argument("--max-true-peak", type=float, default=-1.0)
    parser.add_argument("--max-density", type=float, default=14.0)
    parser.add_argument("--max-per-shot", type=int, default=2)
    parser.add_argument("--density-policy", choices=("warn", "fail"), default="warn")
    parser.add_argument("--cluster-window-ms", type=int, default=250)
    args = parser.parse_args()
    try:
        report = evaluate(
            media=args.media,
            sfx_manifest=args.sfx_manifest,
            sfx_files=args.sfx_files,
            max_centroid_hz=args.max_centroid_hz,
            warn_centroid_hz=args.warn_centroid_hz,
            max_true_peak=args.max_true_peak,
            max_density=args.max_density,
            max_per_shot=args.max_per_shot,
            density_policy=args.density_policy,
            cluster_window_ms=args.cluster_window_ms,
        )
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(json.dumps({"result": "pending", "error": str(exc)}, ensure_ascii=False, indent=2))
        raise SystemExit(2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["result"] == "pass" else (1 if report["result"] == "fail" else 2))


if __name__ == "__main__":
    main()
