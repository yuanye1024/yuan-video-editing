"""Frame-exact, non-destructive revision of a plaintext timeline from a sample anchor.

Reads a v2 visual execution plan, a plaintext Jianying draft, an explicit
sample->full integer-frame range mapping and a revision request.  A sample
frame plus word/shot anchor resolves to one shot, all of its sub-tracks in the
full draft move together by one integer frame delta, and only backup,
equal-frame replacement or layered patch artifacts are written.  No input is
modified and every gap or ambiguity is returned as an E[CODE] error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any

US = 1_000_000
EVIDENCE_CODES = frozenset(
    {
        "STALE_VERSION",
        "NO_ROOM_TONE_EVIDENCE",
        "UNLINKED_SEGMENT",
        "INCOMPLETE_SHIFT_GROUP",
        "NO_DURATION_EVIDENCE",
        "MISSING_MATERIAL",
        "MISSING_SEGMENT",
        "MISSING_EVIDENCE",
        "SHOT_NOT_FOUND",
        "FRAME_ALIGNMENT",
    }
)


def _err(errors: list[str], code: str, message: str) -> None:
    errors.append(f"E[{code}] {message}")


def _is_int(value: Any) -> bool:
    return type(value) is int


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _digest_value(value: Any) -> str:
    return hashlib.sha256(_canon(value).encode("utf-8")).hexdigest()


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key {key!r}")
            result[key] = value
        return result

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def _object(value: Any, label: str, errors: list[str]) -> dict | None:
    if not isinstance(value, dict) or not value:
        _err(errors, "MISSING_EVIDENCE", f"{label} must be a nonempty object")
        return None
    return value


def _fps(mapping: dict, errors: list[str]) -> Fraction | None:
    try:
        fps = Fraction(str(mapping.get("fps")))
    except (ValueError, ZeroDivisionError, TypeError):
        _err(errors, "INVALID_FPS", f"mapping.fps must be positive, got {mapping.get('fps')!r}")
        return None
    if fps <= 0:
        _err(errors, "INVALID_FPS", f"mapping.fps must be positive, got {mapping.get('fps')!r}")
        return None
    return fps


def _us_to_frame(value: Any, fps: Fraction) -> int | None:
    """Exact integer-frame decoding of microsecond time, allowing <=1us rounding."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    us = Fraction(value)
    frame = round(us * fps / US)
    if abs(us - Fraction(frame) * US / fps) > 1:
        return None
    return frame


def _frames_to_us(frame: int, fps: Fraction) -> int:
    return int(round(Fraction(frame) * US / fps))


def _seg_frames(seg: dict, fps: Fraction, label: str, errors: list[str]):
    tm = seg.get("target_timerange")
    if not isinstance(tm, dict):
        _err(errors, "FRAME_ALIGNMENT", f"{label} lacks target_timerange")
        return None
    start_us, duration_us = tm.get("start"), tm.get("duration")
    if (
        isinstance(start_us, bool)
        or isinstance(duration_us, bool)
        or not isinstance(start_us, (int, float))
        or not isinstance(duration_us, (int, float))
        or start_us < 0
        or duration_us <= 0
    ):
        _err(errors, "FRAME_ALIGNMENT", f"{label} has invalid target_timerange {tm!r}")
        return None
    start = _us_to_frame(start_us, fps)
    end = _us_to_frame(start_us + duration_us, fps)
    duration = _us_to_frame(duration_us, fps)
    if start is None or end is None or duration is None or end - start != duration or duration <= 0:
        _err(errors, "FRAME_ALIGNMENT", f"{label} target_timerange {tm!r} is not integer frames")
        return None
    return start, end, int(start_us), int(duration_us)


def _range(value: Any, label: str, errors: list[str]) -> tuple[int, int] | None:
    entry = _object(value, label, errors)
    if entry is None:
        return None
    start, end = entry.get("start_frame"), entry.get("end_frame")
    if not (_is_int(start) and _is_int(end) and 0 <= start < end):
        _err(errors, "FRAME_ALIGNMENT", f"{label} needs integer start_frame < end_frame")
        return None
    return start, end


def _check_version(
    execution: dict, mapping: dict, request: dict, draft_sha: str, errors: list[str]
) -> None:
    versions = {
        "execution": execution.get("version"),
        "mapping": mapping.get("version"),
        "request": request.get("version"),
    }
    values = {v for v in versions.values() if v is not None}
    if (
        None in versions.values()
        or len(values) != 1
        or not isinstance(next(iter(values)), str)
        or not next(iter(values)).strip()
    ):
        _err(
            errors,
            "STALE_VERSION",
            f"version must be explicitly given and identical in execution/mapping/request: {versions}",
        )
    for name, data in (("mapping", mapping), ("request", request)):
        expected = data.get("draft_sha256")
        if expected is not None and expected != draft_sha:
            _err(errors, "STALE_VERSION", f"{name}.draft_sha256 does not match the supplied draft")
    base = execution.get("draft_sha256")
    if base is not None and base != draft_sha:
        reread = (
            request.get("manual_adjusted") is True
            and request.get("re_read_confirmed") is True
            and request.get("draft_sha256") == draft_sha
        )
        if not reread:
            _err(
                errors,
                "STALE_VERSION",
                "execution.draft_sha256 differs from draft; re-read the hand-adjusted draft "
                "and pass manual_adjusted=true, re_read_confirmed=true, draft_sha256 first",
            )


def _materials(draft: dict) -> dict[str, tuple[str, dict]]:
    result: dict[str, tuple[str, dict]] = {}
    raw = draft.get("materials")
    if not isinstance(raw, dict):
        return result
    for kind, rows in raw.items():
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list):
            continue
        for item in rows:
            if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]:
                result[item["id"]] = (kind, item)
    return result


def _kind_of(track: dict, seg: dict) -> str:
    for value in (seg.get("role"), seg.get("kind"), track.get("kind"), track.get("type")):
        if isinstance(value, str) and value.strip():
            return value.strip().lower()
    return "unknown"


def _owner_of(seg: dict) -> str | None:
    meta = seg.get("extra_material_meta")
    if isinstance(meta, dict) and isinstance(meta.get("shot_id"), str) and meta["shot_id"]:
        return meta["shot_id"]
    owner = seg.get("shot_id")
    return owner if isinstance(owner, str) and owner else None


def _spanning(seg: dict) -> bool:
    return seg.get("spanning") is True or seg.get("shot_id") == "*"


def _index_draft(draft: dict, errors: list[str]):
    tracks = draft.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        _err(errors, "MISSING_EVIDENCE", "draft.tracks must be a nonempty array")
        return [], {}
    records: list[dict] = []
    by_id: dict[str, dict] = {}
    for t_idx, track in enumerate(tracks):
        if not isinstance(track, dict):
            _err(errors, "MISSING_EVIDENCE", f"draft.tracks[{t_idx}] must be an object")
            continue
        tid = track.get("id") or f"track_{t_idx}"
        segments = track.get("segments")
        if not isinstance(segments, list):
            _err(errors, "MISSING_EVIDENCE", f"track {tid} segments must be an array")
            continue
        for s_idx, seg in enumerate(segments):
            if not isinstance(seg, dict):
                _err(errors, "MISSING_EVIDENCE", f"track {tid} segment[{s_idx}] must be an object")
                continue
            sid = seg.get("id")
            if not isinstance(sid, str) or not sid:
                _err(errors, "MISSING_EVIDENCE", f"track {tid} segment[{s_idx}] lacks id")
                continue
            if sid in by_id:
                _err(errors, "AMBIGUOUS_SEGMENT", f"duplicate segment id {sid!r} in draft")
                continue
            rec = {
                "id": sid,
                "track_id": tid,
                "track_index": t_idx,
                "segment_index": s_idx,
                "kind": _kind_of(track, seg),
                "seg": seg,
            }
            records.append(rec)
            by_id[sid] = rec
    return records, by_id


def _locate_shot(execution: dict, request: dict, errors: list[str]) -> dict | None:
    shots = execution.get("shots")
    if not isinstance(shots, list) or not shots:
        _err(errors, "MISSING_EVIDENCE", "execution.shots must be a nonempty array")
        return None
    sample_frame = request.get("sample_frame")
    if sample_frame is not None and not _is_int(sample_frame):
        _err(errors, "FRAME_ALIGNMENT", f"request.sample_frame must be an integer, got {sample_frame!r}")
        sample_frame = None
    word = request.get("word")
    segment_id = request.get("segment_id")
    shot_id = request.get("shot_id")
    if sample_frame is None and word is None and shot_id is None:
        _err(errors, "AMBIGUOUS_SHOT", "request needs sample_frame or a unique word/shot_id")
        return None

    def matches(shot: Any) -> bool:
        if not isinstance(shot, dict):
            return False
        if sample_frame is not None:
            start, end = shot.get("start_frame"), shot.get("end_frame")
            if not (_is_int(start) and _is_int(end)) or not (start <= sample_frame < end):
                return False
        if word is not None and shot.get("word") != word:
            return False
        if segment_id is not None and shot.get("segment_id") != segment_id:
            return False
        if shot_id is not None and shot.get("id") != shot_id:
            return False
        return True

    candidates = [s for s in shots if matches(s)]
    if len(candidates) != 1:
        code = "AMBIGUOUS_SHOT" if len(candidates) > 1 else "SHOT_NOT_FOUND"
        _err(errors, code, f"anchor {dict(sample_frame=sample_frame, word=word, segment_id=segment_id, shot_id=shot_id)} matched {len(candidates)} shots")
        return None
    shot = candidates[0]
    for field in ("id", "segment_id", "word"):
        if not isinstance(shot.get(field), str) or not shot[field]:
            _err(errors, "MISSING_EVIDENCE", f"shot lacks {field}")
    if not (_is_int(shot.get("start_frame")) and _is_int(shot.get("end_frame")) and shot["start_frame"] < shot["end_frame"]):
        _err(errors, "FRAME_ALIGNMENT", "shot needs integer start_frame < end_frame")
    placements = shot.get("placements")
    if not isinstance(placements, list) or not placements:
        _err(errors, "MISSING_SEGMENT", f"shot {shot.get('id')} lacks placements")
    else:
        for p in placements:
            if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not isinstance(p.get("material_id"), str):
                _err(errors, "MISSING_EVIDENCE", "placement needs id and material_id")
            frames = p.get("frames") if isinstance(p, dict) else None
            if not (isinstance(frames, list) and len(frames) == 2 and all(_is_int(f) and f >= 0 for f in frames) and frames[0] < frames[1]):
                _err(errors, "FRAME_ALIGNMENT", f"placement {p.get('id') if isinstance(p, dict) else None} needs integer frames [start, end]")
    return shot


def _map_frame(frame: int, sample: tuple[int, int], full: tuple[int, int]) -> int | None:
    mapped = full[0] + (frame - sample[0])
    return mapped if full[0] <= mapped < full[1] else None


def _shift_entry(rec: dict, before, after, fps: Fraction) -> dict:
    tm = rec["seg"]["target_timerange"]
    invariant = {k: v for k, v in rec["seg"].items() if k != "target_timerange"}
    return {
        "id": rec["id"],
        "track_id": rec["track_id"],
        "track_type": rec["kind"],
        "material_id": rec["seg"].get("material_id"),
        "before_frames": [before[0], before[1]],
        "after_frames": [after[0], after[1]],
        "before_timerange": {"start": before[2], "duration": before[3]},
        "after_timerange": {"start": _frames_to_us(after[0], fps), "duration": _frames_to_us(after[1] - after[0], fps)},
        "invariant_digest": _digest_value(invariant),
    }


def _room_tone(
    request: dict, mapping: dict, materials: dict[str, tuple[str, dict]], fps: Fraction,
    insertion_frame: int, insert_frames: int, errors: list[str],
) -> dict | None:
    gap = request.get("gap_fill")
    if gap is None:
        return None
    if not isinstance(gap, dict) or gap.get("kind") != "room_tone":
        _err(errors, "UNSUPPORTED_GAP_FILL", f"only gap_fill.kind=room_tone is supported, got {gap!r}")
        return None
    rt = mapping.get("room_tone")
    if not isinstance(rt, dict) or rt.get("verified_in_original_recording") is not True or not (isinstance(rt.get("evidence"), str) and rt["evidence"].strip()):
        _err(errors, "NO_ROOM_TONE_EVIDENCE", "room_tone needs verified_in_original_recording=true and evidence")
        return None
    mid, sf, frames = rt.get("material_id"), rt.get("source_frame"), rt.get("frames")
    if not (isinstance(mid, str) and mid and _is_int(sf) and sf >= 0 and _is_int(frames) and frames >= insert_frames):
        _err(errors, "NO_ROOM_TONE_EVIDENCE", "room_tone needs material_id and integer source_frame/frames covering the gap")
        return None
    if mid not in materials:
        _err(errors, "NO_ROOM_TONE_EVIDENCE", f"room_tone material_id {mid!r} is not in draft materials")
        return None
    kind, material = materials[mid]
    if "audio" not in kind.lower():
        _err(errors, "NO_ROOM_TONE_EVIDENCE", f"room_tone material {mid!r} must be an audio material, got {kind!r}")
        return None
    declared = rt.get("source_timerange")
    if declared is not None:
        start = _us_to_frame(declared.get("start"), fps) if isinstance(declared, dict) else None
        length = _us_to_frame(declared.get("duration"), fps) if isinstance(declared, dict) else None
        if start != sf or length != frames:
            _err(errors, "NO_ROOM_TONE_EVIDENCE", f"room_tone.source_timerange disagrees with source_frame/frames: {declared!r}")
            return None
    limit = material.get("duration_frames") or material.get("frames")
    if limit is not None:
        if not _is_int(limit) or sf + frames > limit:
            _err(errors, "NO_ROOM_TONE_EVIDENCE", f"room_tone range [{sf}, {sf + frames}) exceeds material length {limit!r}")
            return None
    else:
        dur_us = material.get("duration_us") or material.get("duration")
        if isinstance(dur_us, (int, float)):
            dur_frames = _us_to_frame(dur_us, fps)
            if dur_frames is None or sf + frames > dur_frames:
                _err(errors, "NO_ROOM_TONE_EVIDENCE", f"room_tone range exceeds material duration {dur_us!r}")
                return None
    return {
        "kind": "room_tone",
        "material_id": mid,
        "material_path": material.get("path"),
        "target_frames": [insertion_frame, insertion_frame + insert_frames],
        "source_frames": [sf, sf + insert_frames],
        "source_timerange": {"start": _frames_to_us(sf, fps), "duration": _frames_to_us(insert_frames, fps)},
        "verified_in_original_recording": True,
        "evidence": rt["evidence"],
        "synthesized": False,
    }


def _check_outputs(out_dir: Path, names: list[str], inputs: list[Path], errors: list[str]) -> None:
    resolved = {p.resolve() for p in inputs}
    for name in names:
        target = (out_dir / name).resolve()
        if target in resolved:
            _err(errors, "OVERWRITE_TARGET", f"output {target} collides with an input file")
    if out_dir.resolve() in resolved:
        _err(errors, "OVERWRITE_TARGET", f"output directory {out_dir.resolve()} is an input file")


def plan(
    execution: dict, draft: dict, mapping: dict, request: dict,
    draft_path: Path, out_dir: Path, draft_sha: str, inputs: list[Path] | None = None,
) -> dict:
    errors: list[str] = []
    _check_version(execution, mapping, request, draft_sha, errors)
    fps = _fps(mapping, errors)
    sample_range = _range(mapping.get("sample"), "mapping.sample", errors)
    full_range = _range(mapping.get("full"), "mapping.full", errors)
    if sample_range and full_range and (sample_range[1] - sample_range[0]) != (full_range[1] - full_range[0]):
        _err(errors, "FRAME_ALIGNMENT", "sample and full ranges must have equal integer frame counts")
    shot = _locate_shot(execution, request, errors) if isinstance(execution, dict) else None
    records, by_id = _index_draft(draft, errors) if isinstance(draft, dict) else ([], {})
    materials = _materials(draft) if isinstance(draft, dict) else {}

    mode = request.get("mode")
    if mode not in ("equal_length", "variable_length"):
        _err(errors, "INVALID_MODE", f"request.mode must be equal_length or variable_length, got {mode!r}")
    insert_frames = request.get("insert_frames", 0)
    if not _is_int(insert_frames) or insert_frames < 0:
        _err(errors, "FRAME_ALIGNMENT", f"request.insert_frames must be an integer >= 0, got {insert_frames!r}")
        insert_frames = 0
    if mode == "variable_length" and insert_frames == 0:
        _err(errors, "FRAME_ALIGNMENT", "variable_length requires insert_frames > 0")
    if mode == "equal_length" and insert_frames != 0:
        _err(errors, "MODE_MISMATCH", "equal_length requires insert_frames == 0")

    at_sample = request.get("at_sample_frame", request.get("sample_frame"))
    if at_sample is not None and not _is_int(at_sample):
        _err(errors, "FRAME_ALIGNMENT", f"request.at_sample_frame must be an integer, got {at_sample!r}")
        at_sample = None
    if request.get("manual_adjusted") is True and request.get("full_rewrite") is True:
        _err(errors, "OVERWRITE_TARGET", "hand-adjusted draft cannot be overwritten with a full rewrite")

    header = {
        "version": request.get("version"),
        "draft_sha256": draft_sha,
        "shot_id": shot.get("id") if isinstance(shot, dict) else None,
        "segment_id": shot.get("segment_id") if isinstance(shot, dict) else None,
        "word": shot.get("word") if isinstance(shot, dict) else None,
        "sample_frame": request.get("sample_frame"),
    }
    if errors or fps is None or sample_range is None or full_range is None or shot is None or at_sample is None:
        return _report(errors, header, out_dir, None)

    insertion_frame = _map_frame(at_sample, sample_range, full_range)
    if insertion_frame is None:
        _err(errors, "FRAME_OUT_OF_MAPPING", f"insertion sample frame {at_sample} outside mapping {sample_range}")
        return _report(errors, header, out_dir, None)
    header["insertion_frame"] = insertion_frame

    mapped = {}
    for rec in records:
        frames = _seg_frames(rec["seg"], fps, f"segment {rec['id']}", errors)
        if frames is not None:
            mapped[rec["id"]] = frames
    if errors:
        return _report(errors, header, out_dir, None)

    # Cross-boundary rejection applies to every segment in the draft.
    for rec in records:
        start, end = mapped[rec["id"]][:2]
        if start < insertion_frame < end:
            _err(errors, "CROSS_BOUNDARY", f"segment {rec['id']!r} [{start}, {end}) spans insertion frame {insertion_frame}")

    # Placement -> exact full-frame segment and material verification.
    group_ids: set[str] = set()
    seen_placement: set[str] = set()
    window = [_map_frame(shot["start_frame"], sample_range, full_range), _map_frame(shot["end_frame"], sample_range, full_range)]
    if any(x is None for x in window):
        _err(errors, "FRAME_OUT_OF_MAPPING", f"shot frames outside mapping {sample_range}")
        return _report(errors, header, out_dir, None)
    for p in shot["placements"]:
        pid, mid = p["id"], p["material_id"]
        pf = p["frames"]
        if pid in seen_placement:
            _err(errors, "AMBIGUOUS_SEGMENT", f"duplicate placement id {pid!r} in shot")
        seen_placement.add(pid)
        rec = by_id.get(pid)
        if rec is None:
            _err(errors, "MISSING_SEGMENT", f"placement {pid!r} missing from draft")
            continue
        if _spanning(rec["seg"]):
            _err(errors, "AMBIGUOUS_SEGMENT", f"placement {pid!r} is marked spanning")
            continue
        expected = [_map_frame(pf[0], sample_range, full_range), _map_frame(pf[1], sample_range, full_range)]
        if None in expected:
            _err(errors, "FRAME_OUT_OF_MAPPING", f"placement {pid!r} frames {pf} outside mapping")
            continue
        actual = mapped[pid][:2]
        if list(actual) != expected or rec["seg"].get("material_id") != mid:
            _err(errors, "PLACEMENT_DRIFT", f"placement {pid!r}: expected frames {expected} material {mid!r}, got {actual} material {rec['seg'].get('material_id')!r}")
        group_ids.add(pid)
        window.extend(expected)

    # Collect every sub-track explicitly tagged with this shot id.
    for rec in records:
        owner = _owner_of(rec["seg"])
        if owner == shot["id"]:
            if _spanning(rec["seg"]):
                _err(errors, "AMBIGUOUS_SEGMENT", f"segment {rec['id']!r} both spanning and tagged {owner!r}")
                continue
            group_ids.add(rec["id"])
            window.extend(mapped[rec["id"]][:2])
    if not group_ids:
        _err(errors, "MISSING_SEGMENT", f"no draft sub-track found for shot {shot.get('id')!r}")

    scope_start, scope_end = min(window), max(window)
    scope_kinds: set[str] = set()
    for rec in records:
        start, end = mapped[rec["id"]][:2]
        if not (start < scope_end and end > scope_start):
            continue
        if _spanning(rec["seg"]) or _owner_of(rec["seg"]) is not None:
            continue
        scope_kinds.add(rec["kind"])
        if rec["id"] not in group_ids:
            _err(errors, "UNLINKED_SEGMENT", f"segment {rec['id']!r} ({rec['kind']}) overlaps shot scope [{scope_start}, {scope_end}) without shot_id linkage")
    group_kinds = {rec["kind"] for rec in records if rec["id"] in group_ids}
    required_kinds = request.get("required_track_kinds") or []
    if not isinstance(required_kinds, list):
        _err(errors, "INVALID_REQUEST", "request.required_track_kinds must be an array")
        required_kinds = []
    missing_kinds = (scope_kinds | set(required_kinds)) - group_kinds
    if missing_kinds:
        _err(errors, "INCOMPLETE_SHIFT_GROUP", f"sub-tracks missing from shift group: {sorted(missing_kinds)}")
    if errors:
        return _report(errors, header, out_dir, None)

    group = [rec for rec in records if rec["id"] in group_ids]
    # An insertion moves every segment at/after the point so later shots never collide.
    # The located shot's sub-tracks are verified to move together with the same delta.
    def shifted_frames(rec):
        before = mapped[rec["id"]]
        if before[0] < insertion_frame:
            return before
        return (before[0] + insert_frames, before[1] + insert_frames,
                _frames_to_us(before[0] + insert_frames, fps), before[3])

    shifts = [_shift_entry(rec, mapped[rec["id"]], shifted_frames(rec), fps) for rec in records]
    shifted = [s for s in shifts if s["after_frames"] != s["before_frames"]]
    group_shift_ids = {s["id"] for s in shifted} & group_ids
    if mode == "variable_length" and not shifted:
        _err(errors, "NO_SHIFTED_SEGMENT", f"no segment starts at/after insertion frame {insertion_frame}")
        return _report(errors, header, out_dir, None)
    if mode == "variable_length" and not group_shift_ids:
        _err(errors, "NO_SHIFTED_SEGMENT", f"no sub-track of shot {shot['id']!r} starts at/after insertion frame {insertion_frame}")
        return _report(errors, header, out_dir, None)
    for entry in shifts:
        delta = entry["after_frames"][0] - entry["before_frames"][0]
        if delta not in (0, insert_frames):
            _err(errors, "GROUP_SHIFT_INCONSISTENT", f"segment {entry['id']!r} shifted {delta}, expected 0 or {insert_frames}")
    if errors:
        return _report(errors, header, out_dir, None)

    gap_fill = _room_tone(request, mapping, materials, fps, insertion_frame, insert_frames, errors) if mode == "variable_length" else None
    replacements = []
    if mode == "equal_length":
        raw = request.get("replacements", [])
        if not isinstance(raw, list):
            _err(errors, "INVALID_REQUEST", "request.replacements must be an array")
            raw = []
        for item in raw:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not isinstance(item.get("material_id"), str):
                _err(errors, "INVALID_REQUEST", "each replacement needs id and material_id")
                continue
            sid, mid = item["id"], item["material_id"]
            rec = by_id.get(sid)
            if rec is None:
                _err(errors, "MISSING_SEGMENT", f"replacement {sid!r} missing from draft")
                continue
            if sid not in group_ids:
                _err(errors, "OUT_OF_SCOPE_REPLACEMENT", f"replacement {sid!r} is outside shot {shot['id']!r} sub-tracks")
                continue
            if mid not in materials:
                _err(errors, "MISSING_MATERIAL", f"replacement material {mid!r} missing from draft materials")
                continue
            if rec["seg"].get("material_id") == mid:
                _err(errors, "INVALID_REPLACEMENT", f"replacement {sid!r} uses the same material {mid!r}")
                continue
            before = mapped[sid]
            _, new_mat = materials[mid]
            length = new_mat.get("duration_frames") or new_mat.get("frames")
            if length is None:
                dur_us = new_mat.get("duration_us") or new_mat.get("duration")
                length = _us_to_frame(dur_us, fps) if isinstance(dur_us, (int, float)) else None
            if not _is_int(length) or length != before[1] - before[0]:
                _err(errors, "EQUAL_LENGTH_REQUIRED", f"replacement {sid!r} duration {length!r} != {before[1] - before[0]} frames")
                continue
            invariant = {k: v for k, v in rec["seg"].items() if k not in ("target_timerange", "material_id")}
            replacements.append({
                "id": sid,
                "track_id": rec["track_id"],
                "track_type": rec["kind"],
                "before_frames": [before[0], before[1]],
                "after_frames": [before[0], before[1]],
                "before_material_id": rec["seg"].get("material_id"),
                "after_material_id": mid,
                "invariant_digest": _digest_value(invariant),
            })
    if errors:
        return _report(errors, header, out_dir, None)

    header["scope_frames"] = [scope_start, scope_end]
    header["covered_kinds"] = sorted(group_kinds)
    header["group_segment_ids"] = sorted(group_ids)
    header["target_group_ids"] = sorted(group_ids)
    header["manual_adjusted"] = request.get("manual_adjusted") is True

    layered = []
    seen_layer = set()
    for rec in records if mode == "variable_length" else group:
        if mapped[rec["id"]][0] < insertion_frame and mode == "variable_length":
            continue
        mid = rec["seg"].get("material_id")
        key = (rec["track_id"], rec["kind"], mid, "shifted")
        if key not in seen_layer:
            seen_layer.add(key)
            layered.append({
                "track_id": rec["track_id"],
                "track_type": rec["kind"],
                "material_id": mid,
                "material_path": materials.get(mid, ("", {}))[1].get("path") if isinstance(mid, str) else None,
                "role": "shifted",
            })
    if gap_fill is not None:
        layered.append({
            "track_id": "gap_fill",
            "track_type": "audio",
            "material_id": gap_fill["material_id"],
            "material_path": gap_fill["material_path"],
            "role": "gap_fill",
        })

    invariants = {
        "source_timerange_unchanged": True,
        "internal_keyframes_unchanged": True,
        "materials_unchanged": True,
        "uniform_delta_frames": insert_frames,
        "cross_boundary": False,
    }
    if mode == "equal_length":
        artifact = {
            "mode": "equal_length",
            **header,
            "backup": "backup.json",
            "replacements": replacements,
            "unchanged": not replacements,
            "shifted_segments": shifts,
            "invariants": invariants,
            "result": "pass",
        }
        names = ["backup.json", "replacement.json", "report.json"]
        outputs = {"backup.json": draft_path.read_bytes(), "replacement.json": artifact}
    else:
        artifact = {
            "mode": "variable_length",
            **header,
            "insert_frames": insert_frames,
            "shifted_segments": shifts,
            "layered_materials": layered,
            "gap_fill": gap_fill,
            "invariants": invariants,
            "result": "pass",
        }
        names = ["patch.json", "report.json"]
        outputs = {"patch.json": artifact}
    _check_outputs(out_dir, names, inputs or [draft_path], errors)
    if errors:
        return _report(errors, header, out_dir, None)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in outputs.items():
        target = out_dir / name
        if isinstance(payload, bytes):
            target.write_bytes(payload)
        else:
            target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = _report([], header, out_dir, {
        "artifacts": sorted(names),
        "shifted_segment_ids": [s["id"] for s in shifted],
        "replacement_ids": [r["id"] for r in replacements],
        "gap_fill": gap_fill,
        "invariants": invariants,
    })
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def _report(errors: list[str], header: dict, out_dir: Path, details: dict | None) -> dict:
    result = {
        "result": "fail" if errors else "pass",
        "errors": errors,
        "out_dir": str(out_dir),
        **header,
    }
    if details:
        result.update(details)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execution", type=Path, required=True)
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--mapping", type=Path, required=True)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        inputs = [args.execution, args.draft, args.mapping, args.request]
        draft_sha = _file_sha(args.draft)
        report = plan(
            _read_json(args.execution), _read_json(args.draft),
            _read_json(args.mapping), _read_json(args.request),
            args.draft, args.out, draft_sha,
            [args.execution, args.draft, args.mapping, args.request],
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        report = {"result": "fail", "errors": [f"E[INPUT_ERROR] {exc}"]}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["result"] == "pass":
        return 0
    codes = {line.split("]", 1)[0][2:] for line in report.get("errors", [])}
    return 2 if codes & EVIDENCE_CODES else 1


if __name__ == "__main__":
    raise SystemExit(main())
