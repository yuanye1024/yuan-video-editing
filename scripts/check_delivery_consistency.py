"""Check render provenance and compare actual frames or premultiplied previews."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def _hash(value, label):
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError(f"{label} must be a sha256")
    return value


def _image(path, mode):
    from PIL import Image
    with Image.open(path) as image:
        if mode == "RGBA" and "A" not in image.getbands():
            raise ValueError("overlay has no alpha channel")
        return image.convert(mode)


def _compare(pair):
    from PIL import Image, ImageChops, ImageStat
    expected = _image(pair["mp4"], "RGB")
    mode = pair.get("mode", "actual")
    if mode == "premultiplied":
        import numpy as np
        fg = np.asarray(_image(pair["overlay"], "RGBA"), dtype=np.float32)
        bg = np.asarray(_image(pair["background"], "RGB"), dtype=np.float32)
        if fg.shape[:2] != bg.shape[:2]:
            return None
        rgb = fg[:, :, :3] + bg * (1 - fg[:, :, 3:4] / 255)
        rendered = Image.fromarray(np.clip(rgb, 0, 255).round().astype("uint8"))
    elif mode == "actual":
        if Path(pair["mp4"]).samefile(pair["jianying"]):
            raise ValueError("same image used for both outputs")
        rendered = _image(pair["jianying"], "RGB")
    else:
        raise ValueError("unknown comparison mode")
    if expected.size != rendered.size:
        return None
    # Exclude opaque alpha. Counting it would dilute actual color error by 25%.
    return sum(ImageStat.Stat(ImageChops.difference(expected, rendered)).mean) / 3


def check(mp4_report, jianying_report, pairs=None, threshold=1.0):
    if not math.isfinite(threshold) or threshold < 0:
        raise ValueError("invalid frame threshold")
    mp4 = json.loads(Path(mp4_report).read_text())
    draft_bytes = Path(jianying_report).read_bytes()
    draft = json.loads(draft_bytes)
    findings, unverified, frames = [], [], []
    source = mp4.get("render_source_sha256")
    media_sha = mp4.get("sha256", mp4.get("video_sha256"))
    for kind, report in (("mp4", mp4), ("jianying", draft)):
        if report.get("result") == "fail":
            findings.append({"code": "upstream_failed", "report": kind})
        elif report.get("result") != "pass":
            unverified.append(f"{kind} report incomplete")
    for key, left, right in (("render_source", source, draft.get("render_source_sha256")),
                             ("mp4_hash", media_sha, draft.get("mp4_sha256"))):
        if not left or not right:
            unverified.append(f"missing {key} binding")
        elif _hash(left, key) != _hash(right, key):
            findings.append({"code": key + "_mismatch"})
    if not pairs:
        unverified.append("no same-frame comparison supplied")
    elif not isinstance(pairs, list):
        raise ValueError("pairs must be a list")
    for pair in pairs or []:
        try:
            if not isinstance(pair, dict) or type(pair.get("frame")) is not int or pair["frame"] < 0:
                raise ValueError("absolute frame index required")
            if mp4.get("frames") is not None and pair["frame"] >= mp4["frames"]:
                raise ValueError("frame index outside MP4")
            mae = _compare(pair)
        except (OSError, ImportError, ValueError, KeyError, TypeError) as exc:
            frames.append({"result": "pending", "error": str(exc), "pair": pair})
            unverified.append(str(exc))
            continue
        ok = mae is not None and mae <= threshold
        frames.append({"pair": pair, "mae": mae, "result": "pass" if ok else "fail"})
        if not ok:
            findings.append({"code": "same_frame_difference", "frame": pair["frame"], "mae": mae})
    return {"result": "fail" if findings else "pending" if unverified else "pass",
            "findings": findings, "frames": frames, "unverified": unverified,
            "threshold": threshold, "mp4_sha256": media_sha, "render_source_sha256": source,
            "snapshot_sha256": hashlib.sha256(draft_bytes).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mp4_report", type=Path)
    parser.add_argument("jianying_report", type=Path)
    parser.add_argument("--pairs", type=Path, help="JSON array of same-frame image pairs")
    parser.add_argument("--threshold", type=float, default=1.0)
    args = parser.parse_args()
    try:
        pairs = json.loads(args.pairs.read_text()) if args.pairs else []
        if isinstance(pairs, list):
            for pair in pairs:
                if isinstance(pair, dict):
                    for key in ("mp4", "jianying", "background", "overlay"):
                        if key in pair:
                            pair[key] = str((args.pairs.resolve().parent / pair[key]).resolve())
        report = check(args.mp4_report, args.jianying_report, pairs, args.threshold)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        report = {"result": "pending", "error": str(exc)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit({"pass": 0, "fail": 1, "pending": 2}[report["result"]])


if __name__ == "__main__":
    main()
