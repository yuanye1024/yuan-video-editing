"""Read a local plaintext draft_content.json without launching Jianying."""
import hashlib
import json
import math
import sys
from pathlib import Path

if __package__:
    from .check_revision import read
else:
    from check_revision import read


def index_ids(value):
    """Keep ordering, including tracks, and address individual items by ID."""
    if isinstance(value, dict):
        return {k: index_ids(v) for k, v in value.items()}
    if not isinstance(value, list):
        return value
    if value and all(isinstance(x, dict) and isinstance(x.get("id"), str)
                     and x["id"] for x in value):
        ids = [x["id"] for x in value]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate ID in draft collection")
        return {"order": ids, "items": {x["id"]: index_ids(x) for x in value}}
    return [index_ids(x) for x in value]


def _round_corner(mask):
    if not isinstance(mask, dict):
        return None
    value = mask.get("roundCorner")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _crop_size(value):
    if isinstance(value, dict):
        for width_key, height_key in (("width", "height"), ("w", "h")):
            if isinstance(value.get(width_key), (int, float)) and isinstance(value.get(height_key), (int, float)):
                return float(value[width_key]), float(value[height_key])
    if isinstance(value, (list, tuple)) and len(value) >= 4:
        if all(isinstance(x, (int, float)) for x in value[2:4]):
            return float(value[2]), float(value[3])
    return None


def _material_size(material):
    if not isinstance(material, dict):
        return None
    source = None
    for width_key, height_key in (("width", "height"), ("w", "h"), ("source_width", "source_height")):
        if isinstance(material.get(width_key), (int, float)) and isinstance(material.get(height_key), (int, float)):
            source = float(material[width_key]), float(material[height_key])
            break
    nested = material.get("material")
    crop = material.get("crop") or (nested.get("crop") if isinstance(nested, dict) else None)
    if not crop:
        return source
    if isinstance(crop, dict) and any(k.startswith(("upper_", "lower_")) for k in crop):
        if not source:
            return None
        try:
            def point(name):
                return tuple(float(crop[f"{name}_{axis}"]) * extent
                             for axis, extent in zip("xy", source))
            tl, tr, bl, br = map(point, ("upper_left", "upper_right", "lower_left", "lower_right"))
            w, h = math.dist(tl, tr), math.dist(tl, bl)
            if not (math.isclose(w, math.dist(bl, br), abs_tol=1)
                    and math.isclose(h, math.dist(tr, br), abs_tol=1)):
                return None
            return w, h
        except (KeyError, TypeError, ValueError):
            return None
    return _crop_size(crop)


def _mask_config(mask):
    if not isinstance(mask, dict):
        return None
    config = mask.get("config")
    return config if isinstance(config, dict) else mask


def _mask_entries(draft):
    materials = draft.get("materials", {}) if isinstance(draft, dict) else {}
    entries = {}
    raw = materials.get("common_mask", []) if isinstance(materials, dict) else []
    if isinstance(raw, dict):
        raw = [raw]
    if isinstance(raw, list):
        for index, mask in enumerate(raw):
            if isinstance(mask, dict) and mask.get("id"):
                entries[mask["id"]] = (mask, f"materials.common_mask.{index}")
    return entries


def _segments(draft):
    for track_index, track in enumerate(draft.get("tracks", [])):
        if not isinstance(track, dict):
            continue
        for segment_index, segment in enumerate(track.get("segments", [])):
            if isinstance(segment, dict):
                yield segment, f"tracks.{track_index}.segments.{segment_index}"


def mask_gate(draft, tolerance=0.01):
    """Validate segment activation and feather bounds for Jianying video masks."""
    masks = _mask_entries(draft)
    violations, pending = [], []
    for segment, path in _segments(draft):
        refs = segment.get("extra_material_refs", [])
        if not isinstance(refs, list):
            refs = []
        mask_refs = [ref for ref in refs if ref in masks]
        if mask_refs and segment.get("enable_video_mask") is not True:
            violations.append({"code": "video_mask_not_enabled", "path": path,
                               "mask_ids": mask_refs})
        inline = segment.get("common_mask")
        if inline:
            inline_items = inline if isinstance(inline, list) else [inline]
            if segment.get("enable_video_mask") is not True:
                violations.append({"code": "video_mask_not_enabled", "path": path,
                                   "mask_ids": [x.get("id") for x in inline_items if isinstance(x, dict)]})
            for index, mask in enumerate(inline_items):
                config = _mask_config(mask)
                if config:
                    _check_feather(config, f"{path}.common_mask.{index}", violations, pending, tolerance)
    for mask_id, (mask, path) in masks.items():
        config = _mask_config(mask)
        if config:
            _check_feather(config, path, violations, pending, tolerance)
        else:
            pending.append({"code": "mask_config_unresolved", "path": path, "mask_id": mask_id})
    return violations, pending


def _check_feather(config, path, violations, pending, tolerance):
    try:
        feather = float(config.get("feather", 0))
        width = float(config["width"])
        height = float(config["height"])
    except (KeyError, TypeError, ValueError):
        pending.append({"code": "mask_feather_unresolved", "path": path})
        return
    if not all(math.isfinite(x) for x in (width, height, feather)):
        pending.append({"code": "mask_geometry_unresolved", "path": path})
    elif feather < 0 or width <= 0 or height <= 0:
        violations.append({"code": "mask_geometry_invalid", "path": path,
                           "width": width, "height": height, "feather": feather})
    elif feather > 0 and (width * (1 + feather * 6) > 1 + tolerance
                          or height * (1 + feather * 6) > 1 + tolerance):
        violations.append({"code": "mask_feather_overflow", "path": path,
                           "width": width, "height": height, "feather": feather,
                           "effective_width": width * (1 + feather * 6),
                           "effective_height": height * (1 + feather * 6)})


def circle_aspect_gate(draft, tolerance=0.01):
    """Check effective source aspect for rounded masks without assuming a schema version."""
    materials = {}
    for item in (draft.get("materials", {}).get("videos", []) if isinstance(draft.get("materials"), dict) else []):
        if isinstance(item, dict) and item.get("id"):
            materials[item["id"]] = item
    violations, pending = [], []
    masks = _mask_entries(draft)
    for segment, path in _segments(draft):
        material_id = segment.get("material_id")
        material = materials.get(material_id)
        size = _material_size(material) if material else None
        size = size or _crop_size(segment.get("crop")) or _crop_size(segment.get("material_crop"))
        mask_items = []
        inline = segment.get("common_mask")
        if inline:
            mask_items.extend(inline if isinstance(inline, list) else [inline])
        refs = segment.get("extra_material_refs", [])
        if isinstance(refs, list):
            mask_items.extend(masks[ref][0] for ref in refs if ref in masks)
        for index, mask_item in enumerate(mask_items):
            config = _mask_config(mask_item)
            corner = _round_corner(config)
            if corner is None or corner < 0.99:
                continue
            item = {"path": f"{path}.common_mask.{index}", "material_id": material_id}
            if not size or size[0] <= 0 or size[1] <= 0:
                item["reason"] = "effective_crop_size_unresolved"
                pending.append(item)
            else:
                ratio = size[0] / size[1]
                if "width" in config and "height" in config:
                    try:
                        ratio *= float(config["width"]) / float(config["height"])
                    except (TypeError, ValueError, ZeroDivisionError):
                        pending.append(dict(item, reason="mask_dimensions_unresolved"))
                        continue
                item.update(width=size[0], height=size[1], ratio=round(ratio, 6))
                if abs(ratio - 1.0) > tolerance:
                    violations.append(item)
    return violations, pending


def snapshot(draft, render_source_sha256=None, mp4_sha256=None):
    if not isinstance(draft, dict) or not isinstance(draft.get("tracks"), list) or not draft["tracks"]:
        raise ValueError("expected nonempty draft tracks")
    materials = draft["materials"]
    if not isinstance(materials, dict):
        raise ValueError("expected materials object")
    paths, hashes, pending = {}, {}, []
    known = set()
    for kind in ("videos", "audios", "texts"):
        for item in materials.get(kind, []):
            uid = item["id"]
            if not uid or uid in known:
                raise ValueError("missing or ambiguous material ID")
            known.add(uid)
            if kind == "texts":
                continue
            path = Path(item.get("path") or "")
            if not path.is_absolute() or not path.is_file():
                pending.append(f"{kind}/{uid}: missing absolute media file")
                continue
            if path not in paths:
                with path.open("rb") as source:
                    paths[path] = hashlib.file_digest(source, "sha256").hexdigest()
            hashes[uid] = paths[path]
    if materials.get("drafts"):
        pending.append("nested drafts require separate inspection")
    for track in draft["tracks"]:
        for seg in track["segments"]:
            if seg["material_id"] not in known:
                pending.append(f"{track['id']}/{seg['id']}: unresolved material")
    circle_violations, circle_pending = circle_aspect_gate(draft)
    mask_violations, mask_pending = mask_gate(draft)
    pending.extend({"code": "circle_aspect_unresolved", **item} for item in circle_pending)
    pending.extend(mask_pending)
    result = {"jianying_snapshot": 1, "draft": index_ids(draft),
            "media_sha256": hashes, "circle_aspect_violations": circle_violations,
            "video_mask_violations": mask_violations, "pending": pending}
    result["result"] = "fail" if circle_violations or mask_violations else "pending" if pending else "pass"
    if render_source_sha256 is not None:
        result["render_source_sha256"] = render_source_sha256
    if mp4_sha256 is not None:
        result["mp4_sha256"] = mp4_sha256
    return result


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3, 4):
        sys.exit("usage: snapshot_jianying.py draft_content.json [render_source_sha256] [mp4_sha256]")
    try:
        result = snapshot(read(sys.argv[1]), *(sys.argv[2:] or [None, None]))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
    if result.get("circle_aspect_violations") or result.get("video_mask_violations"):
        sys.exit(1)
    sys.exit(2 if result["pending"] else 0)
