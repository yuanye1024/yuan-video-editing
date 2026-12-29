"""Check low-alpha pixels in ProRes 4444 assets for premultiplied RGB."""
import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path


def _probe(path):
    raw = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,nb_frames", "-of", "json", str(path)
    ])
    stream = (json.loads(raw).get("streams") or [{}])[0]
    width, height = stream.get("width"), stream.get("height")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        raise ValueError("missing video dimensions")
    return width, height


def inspect(path, tolerance=25, alpha_min=10, alpha_max=50, max_frames=None):
    if not 0 <= alpha_min <= alpha_max <= 255 or not 0 <= tolerance <= 255:
        raise ValueError("invalid alpha or tolerance")
    if max_frames is not None and max_frames < 1:
        raise ValueError("max_frames must be positive")
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError(f"missing media: {path}")
    width, height = _probe(path)
    frame_bytes = width * height * 4
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path),
        "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgba", "-"
    ]
    if max_frames is not None:
        command[-1:-1] = ["-frames:v", str(max_frames)]
    errors = tempfile.TemporaryFile()
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors)
    pixels = 0
    violations = []
    frames = 0
    try:
        while True:
            chunk = proc.stdout.read(frame_bytes)
            if not chunk:
                break
            if len(chunk) != frame_bytes:
                raise ValueError("truncated RGBA frame")
            frames += 1
            try:
                import numpy as np
                rgba = np.frombuffer(chunk, dtype=np.uint8).reshape(-1, 4)
                selected = rgba[(rgba[:, 3] >= alpha_min) & (rgba[:, 3] <= alpha_max)]
                pixels += int(len(selected))
                bad = selected if len(selected) == 0 else selected[
                    np.max(selected[:, :3], axis=1) > selected[:, 3].astype(np.int16) + tolerance]
                for row in bad[:max(0, 12 - len(violations))]:
                    violations.append({"frame": frames - 1, "rgba": row.tolist(),
                                       "allowed_peak": int(row[3]) + tolerance})
            except ImportError:
                for i in range(0, len(chunk), 4):
                    r, g, b, alpha = chunk[i:i + 4]
                    if alpha_min <= alpha <= alpha_max:
                        pixels += 1
                        peak = max(r, g, b)
                        if peak > alpha + tolerance and len(violations) < 12:
                            violations.append({"frame": frames - 1, "rgba": [r, g, b, alpha],
                                               "allowed_peak": alpha + tolerance})
    finally:
        proc.stdout.close()
        code = proc.wait()
        errors.seek(0)
        stderr = errors.read(500).decode(errors="replace")
        errors.close()
    if code != 0:
        raise ValueError(stderr[:500] or "ffmpeg failed to decode RGBA")
    missing = [] if pixels else ["no pixels in requested low-alpha range"]
    if max_frames is not None:
        missing.append("limited frame scan")
    with path.open("rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    return {
        "path": str(path), "sha256": sha, "frames": frames, "low_alpha_pixels": pixels,
        "tolerance": tolerance, "alpha_range": [alpha_min, alpha_max],
        "violations": violations,
        "result": "fail" if violations else "pending" if missing else "pass",
        "unverified": missing,
    }


def check(paths, **kwargs):
    if not paths:
        raise ValueError("missing transparent assets")
    reports = [inspect(path, **kwargs) for path in paths]
    if any(item["result"] == "fail" for item in reports):
        result = "fail"
    elif any(item["result"] == "pending" for item in reports):
        result = "pending"
    else:
        result = "pass"
    return {"result": result, "assets": reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--tolerance", type=int, default=25)
    parser.add_argument("--alpha-min", type=int, default=10)
    parser.add_argument("--alpha-max", type=int, default=50)
    parser.add_argument("--max-frames", type=int)
    args = parser.parse_args()
    try:
        report = check(args.files, tolerance=args.tolerance,
                       alpha_min=args.alpha_min, alpha_max=args.alpha_max,
                       max_frames=args.max_frames)
    except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        report = {"result": "pending", "error": str(exc)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit({"pass": 0, "fail": 1, "pending": 2}[report["result"]])


if __name__ == "__main__":
    main()
