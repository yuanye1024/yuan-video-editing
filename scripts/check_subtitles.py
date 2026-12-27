"""Machine gate for subtitle redlines: verbatim match, single-line width, timing, clear zones, and safe band."""
import argparse
import difflib
import json
import re
import unicodedata
from pathlib import Path

SRT_TIME_RE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)
PUNCT_SPACE_RE = re.compile(r"[\s\u3000.,!?;:'\"()\[\]{}<>《》「」『』【】（）—…·、，。！？；：～~\-_/\\]+")


def _to_sec(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def parse_srt(path):
    text = Path(path).read_text(encoding="utf-8-sig")
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    items = []
    for block in blocks:
        lines = [line.rstrip("\r") for line in block.splitlines() if line.strip() != ""]
        if not lines:
            continue
        m_idx = next((i for i, l in enumerate(lines) if SRT_TIME_RE.search(l)), None)
        if m_idx is None:
            continue
        m = SRT_TIME_RE.search(lines[m_idx])
        start = _to_sec(*m.groups()[:4])
        end = _to_sec(*m.groups()[4:])
        body = "\n".join(lines[m_idx + 1:])
        items.append({"index": len(items) + 1, "start": round(start, 4), "end": round(end, 4), "text": body})
    return items


def load_render_subtitles(path):
    p = Path(path)
    if p.suffix.lower() == ".srt":
        return {"canvas": [1920, 1440], "items": parse_srt(p)}
    raw = json.loads(p.read_text(encoding="utf-8-sig"))
    if isinstance(raw, list):
        return {"canvas": [1920, 1440], "items": raw}
    if isinstance(raw, dict) and isinstance(raw.get("items"), list):
        canvas = raw.get("canvas", [1920, 1440])
        return {"canvas": canvas, "items": raw["items"]}
    raise ValueError("render file must be .srt or JSON with items[]")


def visual_char_width(text):
    total = 0.0
    for ch in text:
        if ch.isspace():
            total += 0.35
        elif unicodedata.east_asian_width(ch) in {"W", "F"}:
            total += 1.0
        else:
            total += 0.55
    return round(total, 2)


def normalize_text(text, substitutions=None):
    out = text
    for old, new in (substitutions or []):
        out = out.replace(old, new)
    out = PUNCT_SPACE_RE.sub("", out).lower()
    return out


def _overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def evaluate(render_path, ref_srt=None, clear_ranges=None, substitutions=None,
             max_visual_chars=22.0, max_width_px=1180.0,
             safe_y_min=1165.0, safe_y_max=1260.0, min_side_margin_px=360.0):
    payload = load_render_subtitles(render_path)
    canvas_w, canvas_h = payload["canvas"]
    scale_y = canvas_h / 1440.0
    scale_x = canvas_w / 1920.0
    items = payload["items"]

    violations = []
    warnings = []
    checks = {
        "item_count": len(items),
        "canvas": [canvas_w, canvas_h],
        "verbatim_checked": bool(ref_srt),
        "safe_zone_checked_items": 0,
    }

    if not items:
        return {"result": "pending", "checks": checks, "violations": [], "warnings": [], "pending": [{"code": "empty_subtitles"}]}

    clear_list = []
    if clear_ranges:
        raw_clear = json.loads(Path(clear_ranges).read_text(encoding="utf-8-sig"))
        clear_list = raw_clear if isinstance(raw_clear, list) else raw_clear.get("ranges", [])

    subs = []
    if substitutions:
        raw_subs = json.loads(Path(substitutions).read_text(encoding="utf-8-sig"))
        subs = raw_subs if isinstance(raw_subs, list) else list(raw_subs.items())

    prev_end = None
    for idx, item in enumerate(items):
        tag = item.get("index", idx + 1)
        start = item.get("start")
        end = item.get("end")
        text = str(item.get("text", ""))

        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or end <= start:
            violations.append({"code": "invalid_timing", "index": tag, "start": start, "end": end})
        else:
            if prev_end is not None and start < prev_end - 0.001:
                violations.append({"code": "subtitle_overlap", "index": tag, "prev_end": prev_end, "start": start})
            prev_end = end

        if "\n" in text or "\r" in text:
            violations.append({"code": "multiline_wrap_forbidden", "index": tag, "text": text})

        vwidth = visual_char_width(text.replace("\n", " "))
        if vwidth > max_visual_chars:
            violations.append({"code": "line_too_wide_chars", "index": tag, "visual_chars": vwidth, "limit": max_visual_chars, "text": text})

        if "width_px" in item and item["width_px"] is not None:
            limit_w = round(max_width_px * scale_x, 1)
            if float(item["width_px"]) > limit_w:
                violations.append({"code": "line_too_wide_px", "index": tag, "width_px": item["width_px"], "limit_px": limit_w})

        # Safe band check when coordinates are provided.
        y_top = item.get("y_top")
        y_bottom = item.get("y_bottom")
        if y_top is None and isinstance(item.get("box"), list) and len(item["box"]) == 4:
            bx, by, bw, bh = item["box"]
            y_top, y_bottom = by, by + bh
            item = dict(item, x_left=bx, x_right=bx + bw)
        if y_top is not None and y_bottom is not None:
            checks["safe_zone_checked_items"] += 1
            lo = round(safe_y_min * scale_y, 1)
            hi = round(safe_y_max * scale_y, 1)
            if float(y_top) < lo or float(y_bottom) > hi:
                violations.append({
                    "code": "outside_safe_band_y",
                    "index": tag,
                    "y_top": y_top,
                    "y_bottom": y_bottom,
                    "allowed_y": [lo, hi],
                })
        if item.get("x_left") is not None and item.get("x_right") is not None:
            margin_req = round(min_side_margin_px * scale_x, 1)
            left_m = float(item["x_left"])
            right_m = canvas_w - float(item["x_right"])
            if left_m < margin_req or right_m < margin_req:
                violations.append({
                    "code": "side_margin_violation",
                    "index": tag,
                    "left_margin": round(left_m, 1),
                    "right_margin": round(right_m, 1),
                    "min_margin": margin_req,
                })

        if isinstance(start, (int, float)) and isinstance(end, (int, float)):
            for cr in clear_list:
                ov = _overlap(start, end, float(cr["start"]), float(cr["end"]))
                if ov > 0.02:
                    violations.append({
                        "code": "clear_zone_intrusion",
                        "index": tag,
                        "label": cr.get("label", "clear_zone"),
                        "overlap_sec": round(ov, 3),
                        "text": text,
                    })

    if ref_srt:
        ref_items = parse_srt(ref_srt)
        # Exclude reference cues completely inside explicit golden-quote skip zones if flagged skip_verbatim.
        skip_zones = [c for c in clear_list if c.get("skip_verbatim")]
        kept_ref = []
        for r in ref_items:
            if any(_overlap(r["start"], r["end"], float(z["start"]), float(z["end"])) >= (r["end"] - r["start"]) * 0.8 for z in skip_zones):
                continue
            kept_ref.append(r["text"])
        ref_norm = normalize_text("".join(kept_ref), subs)
        ren_norm = normalize_text("".join(str(x.get("text", "")) for x in items), subs)
        checks["ref_char_count"] = len(ref_norm)
        checks["render_char_count"] = len(ren_norm)
        if ref_norm != ren_norm:
            sm = difflib.SequenceMatcher(None, ref_norm, ren_norm)
            diffs = []
            for op, i1, i2, j1, j2 in sm.get_opcodes():
                if op != "equal":
                    diffs.append({"op": op, "ref": ref_norm[i1:i2], "render": ren_norm[j1:j2]})
            violations.append({
                "code": "verbatim_mismatch",
                "diff_count": len(diffs),
                "sample_diffs": diffs[:8],
            })

    result = "fail" if violations else "pass"
    return {"result": result, "checks": checks, "violations": violations, "warnings": warnings, "pending": []}


def main():
    parser = argparse.ArgumentParser(description="Check subtitle redlines: verbatim SRT match, single line, timing, clear zones, and safe band.")
    parser.add_argument("--render", required=True, help="Rendered subtitles (.srt or .json)")
    parser.add_argument("--ref-srt", help="Ground-truth voice SRT for 100% verbatim comparison")
    parser.add_argument("--clear-ranges", help="JSON list of look-segment / breath / golden-quote clear ranges")
    parser.add_argument("--allow-substitutions", help="JSON list of [old, new] approved typo/ASR fixes")
    parser.add_argument("--max-visual-chars", type=float, default=22.0)
    parser.add_argument("--max-width-px", type=float, default=1180.0)
    parser.add_argument("--safe-y-min", type=float, default=1165.0)
    parser.add_argument("--safe-y-max", type=float, default=1260.0)
    args = parser.parse_args()
    try:
        report = evaluate(
            render_path=args.render,
            ref_srt=args.ref_srt,
            clear_ranges=args.clear_ranges,
            substitutions=args.allow_substitutions,
            max_visual_chars=args.max_visual_chars,
            max_width_px=args.max_width_px,
            safe_y_min=args.safe_y_min,
            safe_y_max=args.safe_y_max,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"result": "pending", "error": str(exc)}, ensure_ascii=False, indent=2))
        raise SystemExit(2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["result"] == "pass" else (1 if report["result"] == "fail" else 2))


if __name__ == "__main__":
    main()
