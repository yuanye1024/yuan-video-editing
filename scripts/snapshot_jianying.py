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
    return {"jianying_snapshot": 1, "draft": index_ids(draft),
            "media_sha256": hashes, "pending": pending}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: snapshot_jianying.py draft_content.json")
    try:
        result = snapshot(read(sys.argv[1]))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
    sys.exit(2 if result["pending"] else 0)
