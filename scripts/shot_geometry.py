"""Geometry, integer-frame timeline and source-recording checks for 4:3 shot edits.

Public API: ``check(spec: dict) -> list[str]``.  An empty list means every
supplied basis passed; any missing or contradictory evidence is returned as an
explicit ``E[CODE] ...`` error string (never silently skipped or guessed).

Specification sections (at least one must be present):
    timeline          - id+quote anchoring, integer source/sample/final frames,
                        breath insertion group shift, local keyframe invariance
                        and cross-boundary clip protection.
    geometry          - one uniform 4:3 scale/crop view shared by source,
                        annotations and masks; per-frame target coverage;
                        protected areas; per-shot per-frame before/after
                        trajectory comparison (aggregates are rejected).
    source_recording  - optional full-duration frame difference on the source
                        screen recording, locating changed regions that were
                        cropped out or that enter the subtitle band; requires
                        retained before/after comparison images or an explicit
                        intentional-crop reason.  Flagged/comparison/intentional
                        regions use source-recording pixel coordinates.

All frame values are integer frame indices (``type(v) is int``), never seconds
or floats.  Mapping convention: canvas = source * scale + (offset_x, offset_y).
"""

from __future__ import annotations

import json
import math
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

try:  # Reuse the neighbouring read-only helpers when run inside the repo.
    from scripts.check_media import probe as ffprobe
except ImportError:  # pragma: no cover - direct script invocation

    def ffprobe(path, *args):
        result = subprocess.run(
            ["ffprobe", "-v", "error", *args, "-of", "json", str(path)], capture_output=True, check=True
        )
        if result.stderr:
            raise ValueError(result.stderr.decode(errors="replace")[:500])
        return json.loads(result.stdout)


try:
    from scripts.check_subtitles import normalize_text as _normalize_quote
except ImportError:  # pragma: no cover - direct script invocation
    import re

    _PUNCT = re.compile(r"[\s\u3000.,!?;:'\"()\[\]{}<>《》「」『』【】（）—…·、，。！？；：～~\-_/\\]+")

    def _normalize_quote(text):
        return _PUNCT.sub("", str(text)).lower()


TIMEBASES = ("source", "sample", "final")
SHIFT_KINDS = ("subtitle", "sfx")
SECTIONS = ("timeline", "geometry", "source_recording")
SUMMARY_KEYS = (
    "max_shift",
    "max_delta",
    "max_offset",
    "max_change",
    "trajectory_max",
    "max_trajectory",
    "max",
    "summary",
)


class _Fatal(Exception):
    """Structural problem that makes the remaining checks meaningless."""


def _err(errors: list[str], code: str, message: str) -> None:
    errors.append(f"E[{code}] {message}")


def _is_int(value: Any) -> bool:
    return type(value) is int


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _require_dict(value: Any, label: str) -> dict:
    if not isinstance(value, dict):
        raise _Fatal(f"E[SPEC_TYPE] {label} must be an object")
    return value


def _require_list(value: Any, label: str) -> list:
    if not isinstance(value, list):
        raise _Fatal(f"E[SPEC_TYPE] {label} must be an array")
    return value


def _require_int(value: Any, label: str, errors: list[str], minimum: int = 0) -> int | None:
    if not _is_int(value) or value < minimum:
        _err(
            errors, "INTEGER_FRAME_REQUIRED", f"{label} must be an integer >= {minimum}, got {value!r}"
        )
        return None
    return value


def _require_str(value: Any, label: str, errors: list[str]) -> str | None:
    if not isinstance(value, str) or not value.strip():
        _err(errors, "MISSING_EVIDENCE", f"{label} must be a non-empty string")
        return None
    return value


def _box(value: Any, label: str, errors: list[str]) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4 or not all(_is_num(v) for v in value):
        _err(errors, "INVALID_BOX", f"{label} must be a finite [x0, y0, x1, y1] box")
        return None
    x0, y0, x1, y1 = (float(v) for v in value)
    if x1 <= x0 or y1 <= y0:
        _err(errors, "INVALID_BOX", f"{label} must have positive width and height: {value!r}")
        return None
    return x0, y0, x1, y1


def _map_box(box, view):
    scale, ox, oy = view["scale"], view["offset_x"], view["offset_y"]
    x0, y0, x1, y1 = box
    return (x0 * scale + ox, y0 * scale + oy, x1 * scale + ox, y1 * scale + oy)


def _unmap_box(box, view):
    scale, ox, oy = view["scale"], view["offset_x"], view["offset_y"]
    x0, y0, x1, y1 = box
    return ((x0 - ox) / scale, (y0 - oy) / scale, (x1 - ox) / scale, (y1 - oy) / scale)


def _same_box(a, b, tol: float) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def _intersection_area(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _uncovered_fraction(target, masks, tol: float = 1e-6) -> float:
    """Exact uncovered area fraction of an axis-aligned target under mask union."""
    tx0, ty0, tx1, ty1 = target
    xs = {tx0, tx1}
    ys = {ty0, ty1}
    for m in masks:
        xs.update((min(max(tx0, m[0]), tx1), min(max(tx0, m[2]), tx1)))
        ys.update((min(max(ty0, m[1]), ty1), min(max(ty0, m[3]), ty1)))
    xs, ys = sorted(xs), sorted(ys)
    uncovered = 0.0
    for xa, xb in zip(xs, xs[1:]):
        cx = (xa + xb) / 2
        for ya, yb in zip(ys, ys[1:]):
            cy = (ya + yb) / 2
            if not any(
                m[0] - tol <= cx <= m[2] + tol and m[1] - tol <= cy <= m[3] + tol for m in masks
            ):
                uncovered += (xb - xa) * (yb - ya)
    total = (tx1 - tx0) * (ty1 - ty0)
    return uncovered / total if total > 0 else 1.0


def _union_box(boxes):
    if not boxes:
        return None
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _validate_size(value, label: str, errors: list[str]):
    box = _box(value, label, errors)
    if box is None:
        return None
    if box[0] != 0 or box[1] != 0 or not all(_is_int(v) for v in value):
        _err(errors, "INVALID_CANVAS", f"{label} must be integer [0, 0, width, height]")
        return None
    return tuple(int(v) for v in box)


def _validate_canvas(value, label: str, errors: list[str]):
    box = _validate_size(value, label, errors)
    if box is None:
        return None
    width, height = box[2] - box[0], box[3] - box[1]
    if abs(width / height - 4 / 3) > 1e-3:
        _err(errors, "CANVAS_NOT_4_3", f"{label} must be 4:3, got {width}x{height}")
        return None
    return box


def _validate_view(value, canvas, source, label: str, errors: list[str]):
    """Validate a single uniform scale+crop view and full canvas coverage."""
    view = _require_dict(value, label)
    if "scale_x" in view or "scale_y" in view:
        _err(errors, "NON_UNIFORM_SCALE", f"{label} must declare one uniform scale")
    scale = view.get("scale")
    ox, oy = view.get("offset_x"), view.get("offset_y")
    if not _is_num(scale) or scale <= 0 or not _is_num(ox) or not _is_num(oy):
        _err(errors, "INVALID_VIEW", f"{label} needs positive scale and numeric offset_x/offset_y")
        return None
    scale, ox, oy = float(scale), float(ox), float(oy)
    cw, ch = canvas[2] - canvas[0], canvas[3] - canvas[1]
    sw, sh = source[2] - source[0], source[3] - source[1]
    eps = 1e-6
    if ox > eps or oy > eps:
        _err(errors, "CANVAS_NOT_FULLY_COVERED", f"{label} leaves blank edge: offset ({ox}, {oy})")
    if sw * scale + ox < cw - eps or sh * scale + oy < ch - eps:
        _err(
            errors,
            "CANVAS_NOT_FULLY_COVERED",
            f"{label} scaled source ({sw * scale:.2f}x{sh * scale:.2f}) does not cover {cw}x{ch}",
        )
    if ox < cw - sw * scale - eps or oy < ch - sh * scale - eps:
        _err(errors, "VIEW_OUT_OF_SOURCE", f"{label} samples outside the source frame")
    return {"scale": scale, "offset_x": ox, "offset_y": oy}


def _collect_boxes(entry, view, source, canvas, label: str, errors: list[str]):
    """Return (canvas_box, source_box, mapped_source_box) for a boxed item."""
    source_box = (
        _box(entry.get("source_box"), f"{label}.source_box", errors) if "source_box" in entry else None
    )
    if source_box is not None:
        x0, y0, x1, y1 = source_box
        if x0 < -1e-6 or y0 < -1e-6 or x1 > source[2] + 1e-6 or y1 > source[3] + 1e-6:
            _err(errors, "BOX_OUT_OF_SOURCE", f"{label}.source_box {source_box!r} outside source")
    canvas_box = (
        _box(entry.get("canvas_box"), f"{label}.canvas_box", errors) if "canvas_box" in entry else None
    )
    if canvas_box is not None:
        x0, y0, x1, y1 = canvas_box
        if x0 < -1e-6 or y0 < -1e-6 or x1 > canvas[2] + 1e-6 or y1 > canvas[3] + 1e-6:
            _err(errors, "BOX_OUT_OF_CANVAS", f"{label}.canvas_box {canvas_box!r} outside canvas")
    if source_box is not None:
        mapped = _map_box(source_box, view)
        if canvas_box is not None:
            return canvas_box, source_box, mapped
        return mapped, source_box, mapped
    if canvas_box is not None:
        return canvas_box, _unmap_box(canvas_box, view), canvas_box
    _err(errors, "MISSING_EVIDENCE", f"{label} needs source_box and/or canvas_box")
    return None, None, None


# --------------------------------------------------------------------------- #
# 1. Timeline: id+quote anchoring, integer frames, breath insertion
# --------------------------------------------------------------------------- #


def _check_timebases(data, errors: list[str]):
    data = _require_dict(data, "timeline.timebases")
    if set(data) != set(TIMEBASES):
        _err(
            errors,
            "TIMEBASE_MISSING",
            f"timeline.timebases must declare exactly {TIMEBASES}, got {sorted(data)}",
        )
        return {}
    out = {}
    for tb in TIMEBASES:
        entry = _require_dict(data.get(tb), f"timeline.timebases.{tb}")
        frames = _require_int(entry.get("frames"), f"timebases.{tb}.frames", errors, 1)
        fps = entry.get("fps")
        if fps is not None:
            try:
                value = Fraction(str(fps))
                if value <= 0:
                    raise ValueError("non-positive")
            except (ValueError, ZeroDivisionError):
                _err(errors, "INVALID_FPS", f"timebases.{tb}.fps must be positive, got {fps!r}")
        out[tb] = {"frames": frames}
    return out


def _check_anchors(anchors, timebases, label: str, errors: list[str]):
    anchors = _require_list(anchors, label)
    if not anchors:
        _err(errors, "MISSING_EVIDENCE", f"{label} must contain at least one id+quote anchor")
        return []
    seen = set()
    for idx, item in enumerate(anchors):
        entry = _require_dict(item, f"{label}[{idx}]")
        aid = _require_str(entry.get("id"), f"{label}[{idx}].id", errors)
        _require_str(entry.get("quote"), f"{label}[{idx}].quote", errors)
        if aid in seen:
            _err(errors, "DUPLICATE_ANCHOR_ID", f"{label}: duplicate anchor id {aid!r}")
        seen.add(aid)
        for tb in TIMEBASES:
            key = f"{tb}_frame"
            frame = _require_int(entry.get(key), f"{label}[{idx}].{key}", errors)
            if frame is not None and timebases.get(tb, {}).get("frames") is not None:
                if frame >= timebases[tb]["frames"]:
                    _err(
                        errors,
                        "FRAME_OUT_OF_RANGE",
                        f"{label}[{idx}].{key}={frame} >= {timebases[tb]['frames']}",
                    )
    for i in range(1, len(anchors)):
        a, b = anchors[i - 1], anchors[i]
        if not isinstance(a, dict) or not isinstance(b, dict):
            continue
        orders = []
        for tb in TIMEBASES:
            k = f"{tb}_frame"
            if _is_int(a.get(k)) and _is_int(b.get(k)):
                orders.append(b[k] - a[k] >= 0)
        if orders and (any(orders) and not all(orders)):
            _err(
                errors,
                "ANCHOR_ORDER_CONFLICT",
                f"{label}: anchor order conflicts between timebases at {a.get('id')} -> {b.get('id')}",
            )
    return anchors


def _check_cues(cues, anchors, timebases, label: str, errors: list[str]):
    cues = _require_list(cues, label)
    parsed = []
    for idx, item in enumerate(cues):
        entry = _require_dict(item, f"{label}[{idx}]")
        tb = entry.get("timebase")
        if tb not in TIMEBASES:
            _err(
                errors,
                "TIMEBASE_MISMATCH",
                f"{label}[{idx}].timebase must be in {TIMEBASES}, got {tb!r}",
            )
            continue
        start = _require_int(entry.get("start_frame"), f"{label}[{idx}].start_frame", errors)
        end = _require_int(entry.get("end_frame"), f"{label}[{idx}].end_frame", errors)
        text = _require_str(entry.get("text"), f"{label}[{idx}].text", errors)
        if start is None or end is None or text is None:
            continue
        limit = timebases.get(tb, {}).get("frames")
        if start >= end or (limit is not None and end > limit):
            _err(errors, "INVALID_CUE_RANGE", f"{label}[{idx}] has invalid range [{start}, {end})")
            continue
        parsed.append((tb, start, end, _normalize_quote(text)))
    if not parsed:
        _err(errors, "MISSING_EVIDENCE", f"{label} has no usable integer-frame quote cues")
    for anchor in anchors:
        if not isinstance(anchor, dict):
            continue
        quote = _normalize_quote(anchor.get("quote", ""))
        if not quote:
            continue
        for tb in TIMEBASES:
            frame = anchor.get(f"{tb}_frame")
            if not _is_int(frame):
                continue
            if not any(
                c_tb == tb and c_start <= frame < c_end and quote in c_text
                for c_tb, c_start, c_end, c_text in parsed
            ):
                _err(
                    errors,
                    "MISSING_QUOTE_EVIDENCE",
                    f"{label}: anchor {anchor.get('id')!r} quote {anchor.get('quote')!r} "
                    f"is not backed by a {tb} cue covering frame {frame}",
                )
    return parsed


def _check_version(version, label: str, timebases, op_timebase: str, errors: list[str]):
    version = _require_dict(version, label)
    anchors = _check_anchors(version.get("anchors"), timebases, f"{label}.anchors", errors)
    _check_cues(version.get("cues"), anchors, timebases, f"{label}.cues", errors)
    tracks = _require_list(version.get("tracks"), f"{label}.tracks")
    track_map, event_map = {}, {}
    track_ids = set()
    for t_idx, item in enumerate(tracks):
        track = _require_dict(item, f"{label}.tracks[{t_idx}]")
        tid = _require_str(track.get("id"), f"{label}.tracks[{t_idx}].id", errors)
        kind = track.get("kind")
        if not isinstance(kind, str) or not kind.strip():
            _err(errors, "INVALID_TRACK_KIND", f"{label}.tracks[{t_idx}].kind must be a string")
        if tid in track_ids:
            _err(errors, "DUPLICATE_TRACK_ID", f"{label}: duplicate track id {tid!r}")
        track_ids.add(tid)
        tb = track.get("timebase")
        if kind in SHIFT_KINDS and tb != op_timebase:
            _err(
                errors,
                "TIMEBASE_MISMATCH",
                f"{label}.tracks[{tid}] ({kind}) must use operation timebase {op_timebase!r}, got {tb!r}",
            )
        events = _require_list(track.get("events"), f"{label}.tracks[{tid}].events")
        seen_events = set()
        for e_idx, raw in enumerate(events):
            ev = _require_dict(raw, f"{label}.tracks[{tid}].events[{e_idx}]")
            eid = _require_str(ev.get("id"), f"{label}.tracks[{tid}].events[{e_idx}].id", errors)
            start = _require_int(
                ev.get("start_frame"), f"{label}.tracks[{tid}].{eid}.start_frame", errors
            )
            end = _require_int(ev.get("end_frame"), f"{label}.tracks[{tid}].{eid}.end_frame", errors)
            if start is not None and end is not None and start >= end:
                _err(errors, "INVALID_EVENT_RANGE", f"{label}.tracks[{tid}].{eid}: start >= end")
            if eid in seen_events:
                _err(errors, "DUPLICATE_EVENT_ID", f"{label}.tracks[{tid}]: duplicate event id {eid!r}")
            seen_events.add(eid)
            if isinstance(eid, str) and tid is not None:
                event_map[(tid, eid)] = ev
        if isinstance(tid, str):
            track_map[tid] = track
    clips = _require_list(version.get("clips"), f"{label}.clips")
    clip_map = {}
    for c_idx, raw in enumerate(clips):
        clip = _require_dict(raw, f"{label}.clips[{c_idx}]")
        cid = _require_str(clip.get("id"), f"{label}.clips[{c_idx}].id", errors)
        tb = clip.get("timebase")
        start = _require_int(clip.get("start_frame"), f"{label}.clips[{cid}].start_frame", errors)
        end = _require_int(clip.get("end_frame"), f"{label}.clips[{cid}].end_frame", errors)
        s_start = _require_int(
            clip.get("source_start_frame"), f"{label}.clips[{cid}].source_start_frame", errors
        )
        s_end = _require_int(
            clip.get("source_end_frame"), f"{label}.clips[{cid}].source_end_frame", errors
        )
        if None not in (start, end) and start >= end:
            _err(errors, "INVALID_CLIP_RANGE", f"{label}.clips[{cid}]: start >= end")
        if None not in (start, end, s_start, s_end) and (end - start) != (s_end - s_start):
            _err(
                errors,
                "RETIME_WITHOUT_EVIDENCE",
                f"{label}.clips[{cid}]: timeline length {end - start} != source length {s_end - s_start}",
            )
        kfs = _require_list(clip.get("local_keyframes"), f"{label}.clips[{cid}].local_keyframes")
        for k_idx, kf in enumerate(kfs):
            kd = _require_dict(kf, f"{label}.clips[{cid}].local_keyframes[{k_idx}]")
            _require_str(kd.get("id"), f"{label}.clips[{cid}].local_keyframes[{k_idx}].id", errors)
            kf_frame = _require_int(
                kd.get("local_frame"),
                f"{label}.clips[{cid}].local_keyframes[{k_idx}].local_frame",
                errors,
            )
            if kf_frame is not None and None not in (start, end) and not (0 <= kf_frame < end - start):
                _err(
                    errors,
                    "KEYFRAME_OUT_OF_CLIP",
                    f"{label}.clips[{cid}]: local_frame {kf_frame} outside [0, {end - start})",
                )
        if isinstance(cid, str):
            if cid in clip_map:
                _err(errors, "DUPLICATE_CLIP_ID", f"{label}: duplicate clip id {cid!r}")
            clip_map[cid] = (tb, clip)
    return {"anchors": anchors, "tracks": track_map, "events": event_map, "clips": clip_map}


def _check_timeline(tl, errors: list[str]) -> None:
    tl = _require_dict(tl, "timeline")
    timebases = _check_timebases(tl.get("timebases"), errors)
    before_anchors = _check_anchors(tl.get("anchors"), timebases, "timeline.anchors", errors)
    _check_cues(tl.get("cues"), before_anchors, timebases, "timeline.cues", errors)
    op = _require_dict(tl.get("operation"), "timeline.operation")
    if op.get("kind") != "insert_breath":
        _err(errors, "UNSUPPORTED_OPERATION", "timeline.operation.kind must be 'insert_breath'")
        return
    shift = _require_int(op.get("frames"), "timeline.operation.frames", errors, 1)
    tb = op.get("timebase")
    if tb not in TIMEBASES:
        _err(
            errors,
            "TIMEBASE_MISMATCH",
            f"timeline.operation.timebase must be in {TIMEBASES}, got {tb!r}",
        )
        return
    anchor_id = _require_str(op.get("at_anchor"), "timeline.operation.at_anchor", errors)
    anchor = next((a for a in before_anchors if isinstance(a, dict) and a.get("id") == anchor_id), None)
    if anchor is None:
        _err(
            errors, "ANCHOR_NOT_FOUND", f"operation.at_anchor {anchor_id!r} is not in timeline.anchors"
        )
        return
    point = anchor.get(f"{tb}_frame")
    if not _is_int(point) or (
        timebases.get(tb, {}).get("frames") is not None and point >= timebases[tb]["frames"]
    ):
        _err(errors, "INVALID_INSERTION_POINT", f"insertion point for anchor {anchor_id!r} is invalid")
        return
    shifted = op.get("shifted_tracks", list(SHIFT_KINDS))
    if (
        not isinstance(shifted, list)
        or set(shifted) != set(SHIFT_KINDS)
        or len(shifted) != len(SHIFT_KINDS)
    ):
        _err(
            errors,
            "INCOMPLETE_SHIFT_GROUP",
            f"shifted_tracks must include every kind in {SHIFT_KINDS} once, got {shifted!r}",
        )
        return
    policy = op.get("boundary_policy", "reject")
    if policy not in ("reject", "split"):
        _err(
            errors,
            "INVALID_BOUNDARY_POLICY",
            f"boundary_policy must be reject or split, got {policy!r}",
        )
        return

    before = _check_version(tl.get("before"), "timeline.before", timebases, tb, errors)
    after = _check_version(tl.get("after"), "timeline.after", timebases, tb, errors)

    # Anchors keep id and quote; only frames at/after the insertion point move by +shift.
    b_anchors = {a.get("id"): a for a in before["anchors"] if isinstance(a, dict)}
    a_anchors = {a.get("id"): a for a in after["anchors"] if isinstance(a, dict)}
    if set(b_anchors) != set(a_anchors):
        _err(
            errors,
            "ANCHOR_SET_CHANGED",
            f"anchor ids changed: {sorted(set(b_anchors) ^ set(a_anchors))}",
        )
    for aid in sorted(set(b_anchors) & set(a_anchors)):
        b, a = b_anchors[aid], a_anchors[aid]
        if b.get("quote") != a.get("quote"):
            _err(errors, "ANCHOR_QUOTE_CHANGED", f"anchor {aid!r} quote changed")
        for frame_tb in TIMEBASES:
            bf, af = b.get(f"{frame_tb}_frame"), a.get(f"{frame_tb}_frame")
            if not (_is_int(bf) and _is_int(af)):
                continue
            expected = bf + shift if (frame_tb == tb and bf >= point) else bf
            if af != expected:
                _err(
                    errors,
                    "ANCHOR_SHIFT_MISMATCH",
                    f"anchor {aid!r} {frame_tb}_frame: expected {expected}, got {af}",
                )

    # Group shift for subtitle + editing-SFX events; non-shift tracks must not move.
    if set(before["tracks"]) != set(after["tracks"]):
        _err(
            errors,
            "TRACK_SET_CHANGED",
            f"track ids changed: {sorted(set(before['tracks']) ^ set(after['tracks']))}",
        )
    observed_deltas = set()
    for tid in sorted(set(before["tracks"]) & set(after["tracks"])):
        btrack = before["tracks"][tid]
        kind = btrack.get("kind")
        shifts_group = kind in shifted and btrack.get("timebase") == tb
        for (e_tid, eid), bev in sorted(before["events"].items()):
            if e_tid != tid:
                continue
            b_start, b_end = bev.get("start_frame"), bev.get("end_frame")
            if not (_is_int(b_start) and _is_int(b_end)):
                continue
            if b_start >= point:
                expected = (b_start + shift, b_end + shift) if shifts_group else (b_start, b_end)
            elif b_end <= point:
                expected = (b_start, b_end)
            else:
                # Cross-boundary event: never cut silently.
                left_key, right_key = f"{eid}#left", f"{eid}#right"
                left = after["events"].get((tid, left_key))
                right = after["events"].get((tid, right_key))
                if policy != "split":
                    _err(
                        errors,
                        "CROSS_BOUNDARY_EVENT",
                        f"track {tid!r} event {eid!r} spans insertion frame {point}; "
                        "silent cut/stretch forbidden (set boundary_policy=split with both halves)",
                    )
                    continue
                if not (isinstance(left, dict) and isinstance(right, dict)):
                    _err(
                        errors,
                        "CROSS_BOUNDARY_SPLIT_MISSING",
                        f"track {tid!r} event {eid!r} needs explicit {left_key}/{right_key} halves",
                    )
                    continue
                if (
                    left.get("start_frame") != b_start
                    or left.get("end_frame") != point
                    or right.get("start_frame") != point + shift
                    or right.get("end_frame") != b_end + shift
                ):
                    _err(
                        errors,
                        "CROSS_BOUNDARY_EVENT_DAMAGED",
                        f"track {tid!r} event {eid!r} split lost or shifted frames",
                    )
                continue
            aev = after["events"].get((tid, eid))
            if aev is None:
                _err(
                    errors,
                    "EVENT_MISSING",
                    f"track {tid!r} event {eid!r} missing after breath insertion",
                )
                continue
            actual = (aev.get("start_frame"), aev.get("end_frame"))
            if actual != expected:
                code = (
                    "GROUP_SHIFT_INCONSISTENT"
                    if shifts_group and b_start >= point
                    else "UNEXPECTED_EVENT_CHANGE"
                )
                _err(errors, code, f"track {tid!r} event {eid!r}: expected {expected}, got {actual}")
            if shifts_group and b_start >= point and _is_int(actual[0]) and _is_int(b_start):
                observed_deltas.add(actual[0] - b_start)
        a_extra = {
            eid
            for (e_tid, eid) in after["events"]
            if e_tid == tid and (tid, eid) not in before["events"]
        }
        for eid in sorted(a_extra):
            if eid.endswith("#left") or eid.endswith("#right"):
                continue
            _err(errors, "UNEXPECTED_EVENT_ADDED", f"track {tid!r} gained event {eid!r}")
    if len(observed_deltas) > 1:
        _err(
            errors,
            "GROUP_SHIFT_INCONSISTENT",
            f"shifted tracks used different deltas: {sorted(observed_deltas)}",
        )

    # Clips: same id group shift, untouched local keyframes, protected boundaries.
    for cid, (b_tb, bclip) in sorted(before["clips"].items()):
        b_start, b_end = bclip.get("start_frame"), bclip.get("end_frame")
        if not (_is_int(b_start) and _is_int(b_end)):
            continue
        entry = after["clips"].get(cid)
        if entry is None and policy == "split" and b_tb == tb and b_start < point < b_end:
            left = after["clips"].get(f"{cid}#left")
            right = after["clips"].get(f"{cid}#right")
            if not (left and right):
                _err(
                    errors,
                    "CROSS_BOUNDARY_SPLIT_MISSING",
                    f"clip {cid!r} spans {point} and needs explicit #left/#right halves",
                )
                continue
            l, r = left[1], right[1]
            if (
                l.get("start_frame") != b_start
                or l.get("end_frame") != point
                or r.get("start_frame") != point + shift
                or r.get("end_frame") != b_end + shift
            ):
                _err(errors, "CROSS_BOUNDARY_EVENT_DAMAGED", f"clip {cid!r} split lost frames")
            orig_s, orig_e = bclip.get("source_start_frame"), bclip.get("source_end_frame")
            if (
                l.get("source_start_frame") != orig_s
                or l.get("source_end_frame") != orig_s + (point - b_start)
                or r.get("source_start_frame") != l.get("source_end_frame")
                or r.get("source_end_frame") != orig_e
            ):
                _err(
                    errors,
                    "CROSS_BOUNDARY_EVENT_DAMAGED",
                    f"clip {cid!r} split broke source-frame continuity",
                )
            orig_kfs = {
                k.get("id"): k.get("local_frame")
                for k in bclip.get("local_keyframes", [])
                if isinstance(k, dict)
            }
            halves_kfs = {}
            for half in (l, r):
                for k in half.get("local_keyframes", []):
                    if isinstance(k, dict):
                        halves_kfs[k.get("id")] = k.get("local_frame")
            if halves_kfs != orig_kfs:
                _err(errors, "LOCAL_KEYFRAME_CHANGED", f"clip {cid!r} split altered local keyframes")
            continue
        if entry is None:
            _err(errors, "CLIP_MISSING", f"clip {cid!r} missing after breath insertion")
            continue
        a_tb, aclip = entry
        if a_tb != b_tb:
            _err(errors, "TIMEBASE_MISMATCH", f"clip {cid!r} changed timebase from {b_tb} to {a_tb}")
        if b_tb == tb and b_start < point < b_end:
            _err(
                errors,
                "CROSS_BOUNDARY_CLIP_TRUNCATED",
                f"clip {cid!r} spans insertion frame {point}; "
                "trimming or stretching it silently is forbidden",
            )
            continue
        expected = (
            (b_start + shift, b_end + shift) if (b_tb == tb and b_start >= point) else (b_start, b_end)
        )
        actual = (aclip.get("start_frame"), aclip.get("end_frame"))
        if actual != expected:
            _err(errors, "CLIP_SHIFT_MISMATCH", f"clip {cid!r}: expected {expected}, got {actual}")
        if _canon(bclip.get("local_keyframes")) != _canon(aclip.get("local_keyframes")):
            _err(
                errors,
                "LOCAL_KEYFRAME_CHANGED",
                f"clip {cid!r} local keyframes changed (must not change on breath insertion)",
            )
        if bclip.get("source_start_frame") != aclip.get("source_start_frame") or bclip.get(
            "source_end_frame"
        ) != aclip.get("source_end_frame"):
            _err(errors, "SOURCE_RANGE_CHANGED", f"clip {cid!r} source range changed")
    extra_clips = set(after["clips"]) - set(before["clips"])
    extra_clips = {
        c for c in extra_clips if not (policy == "split" and c.endswith(("#left", "#right")))
    }
    for cid in sorted(extra_clips):
        _err(errors, "UNEXPECTED_CLIP_ADDED", f"clip {cid!r} added without basis")


# --------------------------------------------------------------------------- #
# 2. Geometry: single 4:3 view, per-frame coverage, per-frame trajectory diff
# --------------------------------------------------------------------------- #


def _geometry_shots(shots, view, source, canvas, tol, errors: list[str], require_full: bool):
    """Validate shot frames, return {shot_id: {frame: {masks, targets, annotations, protected, trajectory}}}."""
    shots = _require_list(shots, "geometry.shots")
    result = {}
    seen = set()
    for s_idx, raw in enumerate(shots):
        shot = _require_dict(raw, f"geometry.shots[{s_idx}]")
        sid = _require_str(shot.get("id"), f"geometry.shots[{s_idx}].id", errors)
        if sid in seen:
            _err(errors, "DUPLICATE_SHOT_ID", f"duplicate shot id {sid!r}")
        seen.add(sid)
        start = _require_int(shot.get("start_frame"), f"shot {sid}.start_frame", errors)
        end = _require_int(shot.get("end_frame"), f"shot {sid}.end_frame", errors)
        if None in (start, end) or start >= end:
            _err(errors, "INVALID_SHOT_RANGE", f"shot {sid} must have start_frame < end_frame")
            continue
        shot_tb = shot.get("timebase")
        if shot_tb not in TIMEBASES:
            _err(
                errors,
                "TIMEBASE_MISMATCH",
                f"shot {sid}.timebase must be in {TIMEBASES}, got {shot_tb!r}",
            )
        shot_protected = []
        for p_idx, p in enumerate(shot.get("protected", [])):
            p = _require_dict(p, f"shot {sid}.protected[{p_idx}]")
            pbox, _, _ = _collect_boxes(
                p, view, source, canvas, f"shot {sid}.protected[{p_idx}]", errors
            )
            if pbox is not None:
                shot_protected.append(pbox)
        frames_list = _require_list(shot.get("frames"), f"shot {sid}.frames")
        by_frame = {}
        for f_idx, raw_f in enumerate(frames_list):
            fr = _require_dict(raw_f, f"shot {sid}.frames[{f_idx}]")
            frame = _require_int(fr.get("frame"), f"shot {sid}.frames[{f_idx}].frame", errors)
            if frame is None:
                continue
            if not (start <= frame < end):
                _err(errors, "FRAME_OUT_OF_SHOT", f"shot {sid}: frame {frame} outside [{start}, {end})")
            if frame in by_frame:
                _err(errors, "DUPLICATE_FRAME", f"shot {sid}: duplicate frame {frame}")
            targets, masks, annotations, protected = [], [], [], list(shot_protected)
            for key, bucket in (("targets", targets), ("masks", masks), ("annotations", annotations)):
                for i_idx, item in enumerate(fr.get(key, [])):
                    item = _require_dict(item, f"shot {sid}.frame {frame}.{key}[{i_idx}]")
                    iid = _require_str(
                        item.get("id"), f"shot {sid}.frame {frame}.{key}[{i_idx}].id", errors
                    )
                    cbox, sbox, mapped = _collect_boxes(
                        item,
                        view,
                        source,
                        canvas,
                        f"shot {sid}.frame {frame}.{key}[{iid or i_idx}]",
                        errors,
                    )
                    if cbox is None:
                        continue
                    if "canvas_box" in item and not _same_box(cbox, mapped, tol):
                        _err(
                            errors,
                            "MAPPING_MISMATCH",
                            f"shot {sid} frame {frame} {key}[{iid}] canvas_box {cbox!r} "
                            f"!= shared-view mapping {mapped!r}",
                        )
                    bucket.append({"id": iid, "canvas_box": cbox, "source_box": sbox})
            for p_idx, p in enumerate(fr.get("protected", [])):
                p = _require_dict(p, f"shot {sid}.frame {frame}.protected[{p_idx}]")
                pbox, _, _ = _collect_boxes(
                    p, view, source, canvas, f"shot {sid}.frame {frame}.protected[{p_idx}]", errors
                )
                if pbox is not None:
                    protected.append(pbox)
            declared_traj = None
            if "trajectory" in fr:
                declared_traj = _box(fr["trajectory"], f"shot {sid} frame {frame}.trajectory", errors)
            elif isinstance(shot.get("trajectory"), list):
                traj = shot["trajectory"]
                if len(traj) == end - start and isinstance(traj[frame - start], (list, tuple)):
                    declared_traj = _box(
                        traj[frame - start], f"shot {sid} trajectory[{frame - start}]", errors
                    )
            by_frame[frame] = {
                "targets": targets,
                "masks": masks,
                "annotations": annotations,
                "protected": protected,
                "trajectory": declared_traj,
            }
        if require_full:
            for frame in range(start, end):
                if frame not in by_frame:
                    _err(
                        errors,
                        "MISSING_FRAME_EVIDENCE",
                        f"shot {sid}: missing per-frame target/mask evidence at frame {frame}",
                    )
        result[sid] = {"start": start, "end": end, "frames": by_frame}
    return result


def _frame_trajectory(data, tol: float):
    """Actual per-frame trajectory = union of that frame's mask canvas boxes."""
    boxes = [m["canvas_box"] for m in data.get("masks", [])]
    union = _union_box(boxes)
    declared = data.get("trajectory")
    if declared is not None and union is not None and not _same_box(declared, union, tol):
        return declared
    return union


def _check_geometry(geo, errors: list[str]) -> None:
    geo = _require_dict(geo, "geometry")
    canvas = _validate_canvas(geo.get("canvas"), "geometry.canvas", errors)
    source = _validate_size(geo.get("source"), "geometry.source", errors)
    if canvas is None or source is None:
        return
    tol = geo.get("tolerance_px", 1.0)
    if not _is_num(tol) or tol < 0:
        _err(errors, "INVALID_TOLERANCE", f"geometry.tolerance_px must be >= 0, got {tol!r}")
        return
    tol = float(tol)
    view = _validate_view(geo.get("view"), canvas, source, "geometry.view", errors)
    if view is None:
        return
    shots = _geometry_shots(geo.get("shots"), view, source, canvas, tol, errors, require_full=True)

    # Per-frame coverage, protected areas, and actual trajectory consistency.
    for sid, shot in shots.items():
        for frame in sorted(shot["frames"]):
            data = shot["frames"][frame]
            label = f"shot {sid} frame {frame}"
            mask_boxes = [m["canvas_box"] for m in data["masks"]]
            for target in data["targets"]:
                tbox = target["canvas_box"]
                uncovered = _uncovered_fraction(tbox, mask_boxes)
                if uncovered > 1e-6:
                    _err(
                        errors,
                        "TARGET_NOT_FULLY_COVERED",
                        f"{label} target {target['id']!r} {tuple(round(v, 2) for v in tbox)} "
                        f"has {uncovered * 100:.2f}% uncovered by masks",
                    )
            for pbox in data["protected"]:
                for mask in data["masks"]:
                    area = _intersection_area(mask["canvas_box"], pbox)
                    if area > tol * tol:
                        _err(
                            errors,
                            "MASK_COVERS_PROTECTED_AREA",
                            f"{label} mask {mask['id']!r} overlaps protected box by {area:.1f}px^2",
                        )
                for target in data["targets"]:
                    area = _intersection_area(target["canvas_box"], pbox)
                    if area > tol * tol:
                        _err(
                            errors,
                            "TARGET_IN_PROTECTED_AREA",
                            f"{label} target {target['id']!r} overlaps protected box by {area:.1f}px^2",
                        )
            union = _union_box(mask_boxes)
            if (
                data["trajectory"] is not None
                and union is not None
                and not _same_box(data["trajectory"], union, tol)
            ):
                _err(
                    errors,
                    "TRAJECTORY_MISMATCH",
                    f"{label} declared trajectory {data['trajectory']!r} != actual mask union {union!r}",
                )

    # Before/after actual trajectories compared by shot id and integer frame.
    previous = geo.get("previous")
    if previous is not None:
        previous = _require_dict(previous, "geometry.previous")
        if "view" in previous and previous["view"] != geo["view"]:
            _err(
                errors,
                "VIEW_CHANGED_BETWEEN_VERSIONS",
                "geometry.previous.view differs from geometry.view (must share one 4:3 view)",
            )
        summary = [k for k in SUMMARY_KEYS if k in previous]
        for shot in previous.get("shots", []):
            if isinstance(shot, dict):
                summary.extend(f"shots[{shot.get('id')}].{k}" for k in SUMMARY_KEYS if k in shot)
        if summary:
            _err(
                errors,
                "SUMMARY_ONLY_TRAJECTORY_FORBIDDEN",
                f"aggregate trajectory fields {summary} cannot replace per-frame trajectories",
            )
        prev_shots = _geometry_shots(
            previous.get("shots"), view, source, canvas, tol, errors, require_full=False
        )
        if set(prev_shots) != set(shots):
            _err(
                errors,
                "SHOT_SET_CHANGED",
                f"shot ids differ between versions: {sorted(set(prev_shots) ^ set(shots))}",
            )
        allowed = {
            (c.get("shot"), c.get("frame"))
            for c in previous.get("allowed_frame_changes", [])
            if isinstance(c, dict)
        }
        deltas = []
        for sid in sorted(set(prev_shots) & set(shots)):
            for frame in range(shots[sid]["start"], shots[sid]["end"]):
                b_data = prev_shots[sid]["frames"].get(frame)
                a_data = shots[sid]["frames"].get(frame)
                if b_data is None or a_data is None:
                    _err(
                        errors,
                        "MISSING_FRAME_TRAJECTORY",
                        f"shot {sid} frame {frame}: both versions need per-frame trajectory",
                    )
                    continue
                b_traj = _frame_trajectory(b_data, tol)
                a_traj = _frame_trajectory(a_data, tol)
                if b_traj is None or a_traj is None:
                    _err(
                        errors,
                        "MISSING_FRAME_TRAJECTORY",
                        f"shot {sid} frame {frame}: no actual mask trajectory in one version",
                    )
                    continue
                delta = max(abs(x - y) for x, y in zip(b_traj, a_traj))
                deltas.append(delta)
                if delta > tol and (sid, frame) not in allowed:
                    _err(
                        errors,
                        "TRAJECTORY_FRAME_CHANGED",
                        f"shot {sid} frame {frame}: before {tuple(round(v, 2) for v in b_traj)} "
                        f"!= after {tuple(round(v, 2) for v in a_traj)} (delta {delta:.2f}px)",
                    )
        declared_max = previous.get("declared_max_delta")
        if declared_max is not None:
            actual_max = max(deltas) if deltas else 0.0
            if not _is_num(declared_max) or abs(float(declared_max) - actual_max) > tol:
                _err(
                    errors,
                    "DECLARED_MAX_DELTA_MISMATCH",
                    f"declared_max_delta {declared_max!r} != actual per-frame max {actual_max:.2f}",
                )

    # Optional pixel evidence: rendered frames vs baseline, in canvas coordinates.
    pixel = geo.get("pixel_evidence")
    if pixel is not None:
        _check_pixel_evidence(pixel, shots, canvas, errors)


def _load_rgb(path, video_frame=None):
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"missing image/video: {path}")
    if video_frame is None or path.suffix.lower() not in (".mp4", ".mov", ".mkv", ".avi"):
        from PIL import Image

        with Image.open(path) as image:
            return image.convert("RGB")
    info = ffprobe(path, "-select_streams", "v:0", "-show_entries", "stream=width,height")
    stream = info["streams"][0]
    w, h = int(stream["width"]), int(stream["height"])
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-i",
        str(path),
        "-vf",
        f"select=eq(n\\,{video_frame})",
        "-vsync",
        "0",
        "-frames:v",
        "1",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    raw = subprocess.check_output(cmd, stderr=subprocess.PIPE)
    import numpy as np

    if len(raw) != w * h * 3:
        raise ValueError(f"cannot decode frame {video_frame} from {path}")
    return np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3)


def _check_pixel_evidence(pixel, shots, canvas, errors: list[str]) -> None:
    pixel = _require_dict(pixel, "geometry.pixel_evidence")
    import numpy as np

    min_change = pixel.get("min_target_mean_diff", 2.0)
    max_protected = pixel.get("max_protected_diff", 1.0)
    if not _is_num(min_change) or not _is_num(max_protected):
        _err(errors, "INVALID_THRESHOLD", "pixel_evidence thresholds must be numbers")
        return
    entries = _require_list(pixel.get("frames"), "geometry.pixel_evidence.frames")
    for idx, raw in enumerate(entries):
        entry = _require_dict(raw, f"geometry.pixel_evidence.frames[{idx}]")
        frame = _require_int(entry.get("frame"), f"pixel_evidence.frames[{idx}].frame", errors)
        if frame is None:
            continue
        data = next((sh["frames"][frame] for sh in shots.values() if frame in sh["frames"]), None)
        if data is None:
            _err(errors, "MISSING_FRAME_EVIDENCE", f"pixel_evidence: no geometry for frame {frame}")
            continue
        try:
            baseline = np.asarray(
                _load_rgb(entry.get("baseline"), entry.get("baseline_frame")), dtype=np.float32
            )
            rendered = np.asarray(
                _load_rgb(entry.get("rendered"), entry.get("rendered_frame")), dtype=np.float32
            )
        except (OSError, ValueError, subprocess.SubprocessError, KeyError) as exc:
            _err(errors, "INVALID_PIXEL_EVIDENCE", f"frame {frame}: {exc}")
            continue
        if baseline.shape != rendered.shape or baseline.shape[:2] != (canvas[3], canvas[2]):
            _err(
                errors,
                "PIXEL_SIZE_MISMATCH",
                f"frame {frame}: expected {canvas[2]}x{canvas[3]} RGB, got {baseline.shape} / {rendered.shape}",
            )
            continue
        diff = np.abs(rendered - baseline)
        for target in data["targets"]:
            x0, y0, x1, y1 = (int(round(v)) for v in target["canvas_box"])
            region = diff[y0:y1, x0:x1]
            if region.size and float(region.mean()) < min_change:
                _err(
                    errors,
                    "TARGET_PIXEL_UNCHANGED",
                    f"frame {frame} target {target['id']!r}: mean diff {region.mean():.2f} < {min_change}",
                )
        for pbox in data["protected"]:
            x0, y0, x1, y1 = (int(round(v)) for v in pbox)
            region = diff[y0:y1, x0:x1]
            if region.size and float(region.max()) > max_protected:
                _err(
                    errors,
                    "PROTECTED_PIXEL_CHANGED",
                    f"frame {frame} protected {tuple(round(v, 1) for v in pbox)}: max diff {region.max():.2f} > {max_protected}",
                )


# --------------------------------------------------------------------------- #
# 3. Optional source-recording full-duration frame difference
# --------------------------------------------------------------------------- #


def _decode_gray(path, width, height):
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-i",
        str(path),
        "-map",
        "0:v:0",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    size = width * height
    frames = []
    import numpy as np

    try:
        while True:
            chunk = proc.stdout.read(size)
            if not chunk:
                break
            if len(chunk) != size:
                raise ValueError("incomplete decoded frame")
            frames.append(np.frombuffer(chunk, dtype=np.uint8).reshape(height, width).copy())
    finally:
        proc.stdout.close()
    stderr = proc.stderr.read().decode(errors="replace")
    proc.stderr.close()
    code = proc.wait()
    if code != 0 or stderr:
        raise ValueError(f"ffmpeg decode failed: {stderr[:300]}")
    return frames


def _bbox_of(mask):
    import numpy as np

    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def _check_source_recording(rec, errors: list[str]) -> None:
    rec = _require_dict(rec, "source_recording")
    canvas = _validate_canvas(rec.get("canvas"), "source_recording.canvas", errors)
    video = _require_str(rec.get("video"), "source_recording.video", errors)
    band = _box(rec.get("subtitle_band"), "source_recording.subtitle_band", errors)
    declared_frames = _require_int(rec.get("frames"), "source_recording.frames", errors, 1)
    threshold = rec.get("threshold", 6.0)
    min_fraction = rec.get("changed_fraction", 0.02)
    if (
        not _is_num(threshold)
        or not _is_num(min_fraction)
        or threshold < 0
        or not (0 <= min_fraction <= 1)
    ):
        _err(errors, "INVALID_THRESHOLD", "source_recording.threshold/changed_fraction invalid")
        return
    if canvas is None or band is None or video is None:
        return
    x0, y0, x1, y1 = band
    if x0 < 0 or y0 < 0 or x1 > canvas[2] or y1 > canvas[3]:
        _err(errors, "INVALID_SUBTITLE_BAND", f"subtitle_band {band!r} outside canvas {canvas!r}")
        return
    if not Path(video).expanduser().is_file():
        _err(errors, "MISSING_VIDEO", f"source_recording.video does not exist: {video}")
        return
    try:
        info = ffprobe(video, "-select_streams", "v:0", "-show_entries", "stream=width,height")
        stream = info["streams"][0]
        w, h = int(stream["width"]), int(stream["height"])
        source = (0, 0, w, h)
        view = _validate_view(rec.get("view"), canvas, source, "source_recording.view", errors)
        if view is None:
            return
        frames = _decode_gray(video, w, h)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        _err(errors, "VIDEO_DECODE_FAILED", f"source_recording.video: {exc}")
        return
    if declared_frames != len(frames):
        _err(
            errors,
            "FRAME_COUNT_MISMATCH",
            f"source_recording.frames={declared_frames} != decoded {len(frames)}",
        )
    import numpy as np

    crop_mask = np.ones((h, w), dtype=bool)
    vx0, vy0, vx1, vy1 = _unmap_box((0, 0, canvas[2], canvas[3]), view)
    ix0, iy0 = max(0, int(math.floor(vx0))), max(0, int(math.floor(vy0)))
    ix1, iy1 = min(w, int(math.ceil(vx1))), min(h, int(math.ceil(vy1)))
    crop_mask[iy0:iy1, ix0:ix1] = False
    bx0, by0, bx1, by1 = _unmap_box(band, view)
    band_mask = np.zeros((h, w), dtype=bool)
    band_mask[
        max(0, int(math.floor(by0))) : min(h, int(math.ceil(by1))),
        max(0, int(math.floor(bx0))) : min(w, int(math.ceil(bx1))),
    ] = True
    band_mask &= ~crop_mask

    comparisons = _require_list(rec.get("comparisons"), "source_recording.comparisons")
    intentional = _require_list(rec.get("intentional_crops"), "source_recording.intentional_crops")
    for idx, item in enumerate(intentional):
        entry = _require_dict(item, f"source_recording.intentional_crops[{idx}]")
        _require_str(entry.get("reason"), f"intentional_crops[{idx}].reason", errors)
        _box(entry.get("region"), f"intentional_crops[{idx}].region", errors)
        _require_int(entry.get("start_frame"), f"intentional_crops[{idx}].start_frame", errors)
        _require_int(entry.get("end_frame"), f"intentional_crops[{idx}].end_frame", errors)
    parsed_comparisons = []
    for idx, item in enumerate(comparisons):
        entry = _require_dict(item, f"source_recording.comparisons[{idx}]")
        frame = _require_int(entry.get("frame"), f"comparisons[{idx}].frame", errors)
        kind = entry.get("kind")
        region = _box(entry.get("region"), f"comparisons[{idx}].region", errors)
        before = entry.get("before")
        after = entry.get("after")
        if not isinstance(before, str) or not isinstance(after, str):
            _err(
                errors, "MISSING_COMPARISON_IMAGE", f"comparisons[{idx}] needs before/after image paths"
            )
            continue
        try:
            if Path(before).resolve() == Path(after).resolve():
                _err(
                    errors,
                    "IDENTICAL_COMPARISON_IMAGES",
                    f"comparisons[{idx}] before and after point to the same file",
                )
                continue
            from PIL import Image

            with Image.open(before) as b_img, Image.open(after) as a_img:
                b_arr = np.asarray(b_img.convert("RGB"), dtype=np.float32)
                a_arr = np.asarray(a_img.convert("RGB"), dtype=np.float32)
            if b_arr.shape != a_arr.shape:
                _err(
                    errors,
                    "COMPARISON_SIZE_MISMATCH",
                    f"comparisons[{idx}] before {b_arr.shape} != after {a_arr.shape}",
                )
                continue
            if b_arr.size and float(np.abs(b_arr - a_arr).mean()) <= 0:
                _err(
                    errors,
                    "IDENTICAL_COMPARISON_IMAGES",
                    f"comparisons[{idx}] before/after images are pixel-identical",
                )
                continue
        except (OSError, ValueError) as exc:
            _err(errors, "INVALID_COMPARISON_IMAGE", f"comparisons[{idx}]: {exc}")
            continue
        parsed_comparisons.append({"frame": frame, "kind": kind, "region": region})

    flagged = []
    for i in range(1, len(frames)):
        diff = np.abs(frames[i].astype(np.int16) - frames[i - 1].astype(np.int16))
        changed = diff > threshold
        for kind, mask in (("cropped", crop_mask), ("subtitle_band", band_mask)):
            area = int(mask.sum())
            if area == 0:
                continue
            hit = changed & mask
            if float(hit.sum()) / area < min_fraction:
                continue
            # Regions are reported in source-recording pixel coordinates.
            source_bbox = _bbox_of(hit)
            if source_bbox is None:
                continue
            flagged.append({"frame": i, "kind": kind, "region": source_bbox})

    for item in flagged:
        frame, kind, region = item["frame"], item["kind"], item["region"]
        covered_by_reason = False
        region_area = (region[2] - region[0]) * (region[3] - region[1])
        if kind == "cropped":
            for c in intentional:
                c_region = _box(c.get("region"), "intentional_crops.region", errors)
                if (
                    c_region is not None
                    and _is_int(c.get("start_frame"))
                    and _is_int(c.get("end_frame"))
                    and c["start_frame"] <= frame < c["end_frame"]
                    and _intersection_area(c_region, region) >= 0.5 * region_area
                ):
                    covered_by_reason = True
                    break
        if covered_by_reason:
            continue
        matches = [
            c
            for c in parsed_comparisons
            if c["frame"] == frame
            and c["kind"] == kind
            and c["region"] is not None
            and _intersection_area(c["region"], region) >= 0.5 * region_area
        ]
        if not matches:
            _err(
                errors,
                "MISSING_COMPARISON_IMAGE",
                f"source recording frame {frame} has changed {kind} region "
                f"{tuple(round(v, 1) for v in region)} without retained before/after comparison",
            )


# --------------------------------------------------------------------------- #
# Public entrypoint
# --------------------------------------------------------------------------- #


def check(spec: dict) -> list[str]:
    """Return a list of error strings; empty means all supplied evidence passed."""
    errors: list[str] = []
    if not isinstance(spec, dict):
        return ["E[SPEC_TYPE] check(spec) expects a dict"]
    if "contract_version" in spec and spec["contract_version"] != 1:
        return ["E[CONTRACT_VERSION] only contract_version=1 is supported"]
    sections = {k: v for k, v in spec.items() if k in SECTIONS}
    unknown = set(spec) - set(SECTIONS) - {"contract_version"}
    if unknown:
        _err(errors, "UNKNOWN_SECTION", f"unknown top-level keys: {sorted(unknown)}")
    if not sections:
        _err(errors, "NO_BASIS", f"spec must contain at least one of {SECTIONS}")
        return errors
    dispatch = {
        "timeline": _check_timeline,
        "geometry": _check_geometry,
        "source_recording": _check_source_recording,
    }
    for name in SECTIONS:
        if name in sections:
            if sections[name] is None or sections[name] == {}:
                _err(errors, "NO_BASIS", f"{name} section is empty")
                continue
            try:
                dispatch[name](sections[name], errors)
            except _Fatal as exc:
                _err(errors, "SPEC_TYPE", str(exc))
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                ZeroDivisionError,
                subprocess.SubprocessError,
            ) as exc:
                _err(errors, "CHECK_FAILED", f"{name}: {type(exc).__name__}: {exc}")
    return errors


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path, help="JSON spec file")
    args = parser.parse_args()
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        errors = [f"E[SPEC_LOAD] {exc}"]
    else:
        errors = check(spec)
    print(
        json.dumps(
            {"result": "pass" if not errors else "fail", "errors": errors}, ensure_ascii=False, indent=2
        )
    )
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
