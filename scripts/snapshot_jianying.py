"""Read a local plaintext draft_content.json without launching Jianying."""
import hashlib
import json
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
    for candidate in (material.get("crop"), material.get("material", {}).get("crop") if isinstance(material.get("material"), dict) else None):
        size = _crop_size(candidate)
        if size:
            return size
    for width_key, height_key in (("width", "height"), ("w", "h"), ("source_width", "source_height")):
        if isinstance(material.get(width_key), (int, float)) and isinstance(material.get(height_key), (int, float)):
            return float(material[width_key]), float(material[height_key])
    return None


def circle_aspect_gate(draft, tolerance=0.01):
    """Check effective source aspect for rounded masks without assuming a schema version."""
    materials = {}
    for item in (draft.get("materials", {}).get("videos", []) if isinstance(draft.get("materials"), dict) else []):
        if isinstance(item, dict) and item.get("id"):
            materials[item["id"]] = item
    violations, pending = [], []

    def visit(value, path=(), current_segment=None):
        if isinstance(value, dict):
            segment = value if "material_id" in value else current_segment
            mask = value.get("common_mask")
            if mask is not None and _round_corner(mask) is not None and _round_corner(mask) >= 0.99:
                material_id = segment.get("material_id") if isinstance(segment, dict) else None
                material = materials.get(material_id)
                size = _material_size(material) if material else None
                size = size or _crop_size(value.get("crop")) or _crop_size(value.get("material_crop"))
                if not size and isinstance(value.get("width"), (int, float)) and isinstance(value.get("height"), (int, float)):
                    size = float(value["width"]), float(value["height"])
                item = {"path": ".".join(map(str, path)), "material_id": material_id}
                if not size or size[0] <= 0 or size[1] <= 0:
                    item["reason"] = "effective_crop_size_unresolved"
                    pending.append(item)
                else:
                    ratio = size[0] / size[1]
                    item.update(width=size[0], height=size[1], ratio=round(ratio, 6))
                    if abs(ratio - 1.0) > tolerance:
                        violations.append(item)
            for key, child in value.items():
                visit(child, path + (key,), segment)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, path + (index,), current_segment)

    visit(draft)
    return violations, pending


def snapshot(draft):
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
    pending.extend({"code": "circle_aspect_unresolved", **item} for item in circle_pending)
    return {"jianying_snapshot": 1, "draft": index_ids(draft),
            "media_sha256": hashes, "circle_aspect_violations": circle_violations,
            "pending": pending}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: snapshot_jianying.py draft_content.json")
    try:
        result = snapshot(read(sys.argv[1]))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
    if result.get("circle_aspect_violations"):
        sys.exit(1)
    sys.exit(2 if result["pending"] else 0)
