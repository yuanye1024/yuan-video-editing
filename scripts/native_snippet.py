"""Native Jianying template snippet extractor (read-only sources, structural validation only).

Scope and safety contract:
* Reads ONLY root-level plaintext ``template.json`` / ``draft_content.json`` /
  ``draft_info.json`` of whitelisted third-party project folders and the 8
  existing ``xiaoding-30`` preset JSON files.
* Skips subdrafts, backups, resources, media and personal directories.
* Non-plaintext files are marked ``reference_only``; this module never
  decrypts, never launches an application, never uses the network and never
  modifies any source file.
* Outputs are 4:3 blank-JSON injections with regenerated IDs, verified by
  disk readback. Every result is ``structural_only``, never an application test.

All paths are derived from ``Path.home()`` (no hardcoded username).
"""

import argparse
import copy
import hashlib
import json
import os
import plistlib
import re
import sys
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1

STUDY_FOLDERS = ("小鼎博主拆解", "高级感剪辑模版2", "40条一创", "工程1")
TARGET_FILENAMES = ("template.json", "draft_content.json", "draft_info.json")
APP_BUNDLE_DEFAULT = "/Applications/VideoFusion-macOS.app"
STRUCTURAL_ONLY = "structural_only"
APPLICATION_VERIFIED = "application_verified"
APPLICATION_TEST_KINDS = frozenset(
    ("independent_application_import_render", "independent_application_preview_render")
)
VIDEO_SOURCE_KINDS = frozenset(("application_capture_video", "rendered_video"))
FRAME_COMPARISON_KINDS = frozenset(("application_video_frame", "rendered_video_frame"))

# Directories inside a third-party project that must never be entered.
SKIP_DIR_NAMES = frozenset(
    (
        "subdraft",
        "sub_draft",
        "subdrafts",
        ".backup",
        "backup",
        "backups",
        "resources",
        "materials",
        "matting",
        "smart_crop",
        "adjust_mask",
        "qr_upload",
        "draft_settings",
        "common_attachment",
        "cache",
        "caches",
        "成片展示",
        "导入草稿教程",
        "发布",
        "导出",
        "成片",
        "本人",
        "my_drafts",
    )
)
# Extra path components that indicate personal / own content.
HARD_EXCLUDE_TOKENS = frozenset(
    (
        "movies",
        "发布",
        "导出",
        "成片",
        "已发布",
        "本人",
        "我的成片",
        "小袁",
        "方不方",
        "私人",
        "隐私",
        "账号",
        "密码",
        "密钥",
        "credentials",
        "secrets",
        ".ssh",
        ".keychain",
    )
)
NEUTRAL_COMPONENTS = frozenset(
    (
        "/",
        "users",
        "yuanwork",
        "自媒体工作夹",
        "公共素材",
        ".t3",
        "projects",
    )
)

# A directory is a Jianying project root when it contains one of these markers
# alongside a root-level target file.
ROOT_MARKERS = frozenset(
    (
        "draft_meta_info.json",
        "draft_virtual_store.json",
        "draft_settings",
        "Resources",
        "subdraft",
        "draft_biz_config.json",
        "draft.extra",
    )
)
MAX_TARGET_BYTES = 40 * 1024 * 1024

CANVAS_4X3 = {"width": 1440, "height": 1080}
DEFAULT_FPS = 30
PRESET_EXTENSION_KEYS = frozenset(
    (
        "fps",
        "duration_us",
        "window_orig_s",
        "preset_id",
        "category",
        "name",
        "when",
        "avoid",
        "params",
        "slots",
        "orig_track_index",
        "_orig_start_s",
        "_orig_end_s",
        "_orig_track_index",
    )
)
# Provenance annotations added by this tool, not part of Jianying's draft schema.
ANNOTATION_KEYS = frozenset(
    (
        "source_sha256",
        "source_ref",
        "source_type",
        "external_resources",
        "dependencies",
        "id_mapping",
        "slot_counts",
        "validation_level",
        "application_verified",
        "plate_sha256",
        "injection_mode",
        "target_tracks",
        "runtime_version",
        "application_evidence",
        "staleness_status",
    )
)

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
ENGINE_CONSTANT_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$", re.I
)
ABSOLUTE_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]+(?:Users|ProgramData|AppData)[\\/][^\s\"']*"
    r"|/[Uu]sers/[^\s\"']+|/[Hh]ome/[^\s\"']+)"
)
SUBDRAFT_PATH_KEYS = frozenset(
    (
        "draft_file_path",
        "draft_config_path",
        "draft_cover_path",
        "draft_path",
    )
)
PATH_VALUE_KEYS = (
    frozenset(
        (
            "path",
            "font_path",
            "lumi_hub_path",
            "file_path",
            "cover_path",
            "material_path",
            "template_path",
            "resource_path",
            "effect_path",
        )
    )
    | SUBDRAFT_PATH_KEYS
)
# Keys holding mutable draft-local IDs (as opposed to engine resource IDs).
ID_KEYS = frozenset(("id", "material_id", "combination_id", "graphID"))
ID_LIST_KEYS = frozenset(("extra_material_refs",))
RESOURCE_ID_KEYS = frozenset(
    (
        "resource_id",
        "constant_material_id",
        "effect_id",
        "category_id",
        "request_id",
        "third_resource_id",
        "combination_resource_id",
        "source_resource_id",
        "panel_id",
        "aigc_resource_id",
    )
)
SLOT_KIND_BY_CATEGORY = {
    "texts": ("text", "text"),
    "text_templates": ("text", "text_template"),
    "images": ("image", "image"),
    "stickers": ("image", "sticker"),
    "shapes": ("image", "shape"),
    "videos": ("footage", "video"),
}
NAMESPACE = uuid.UUID("6e6b7f56-42e2-5c1a-9a2b-3ab8d47e19c0")


class UnsafeSnippetError(Exception):
    """Raised when an extraction would violate the safety/dependency contract."""

    def __init__(self, reasons, code="unsafe_snippet"):
        self.reasons = list(reasons)
        self.code = code
        super().__init__("; ".join(self.reasons))


class PlaintextRequiredError(UnsafeSnippetError):
    """Raised when a source is not a plaintext JSON document."""


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def default_roots(home=None):
    """Return whitelisted roots derived from the current user's home."""
    base = Path(home).expanduser() if home else Path.home()
    public = base / "YuanWork" / "自媒体工作夹" / "公共素材"
    return {
        "home": base,
        "public": public,
        "study": public / "风格研究",
        "presets": public / "视觉素材库" / "jianying-presets" / "xiaoding-30" / "snippets",
        "out": public / "视觉素材库" / "workshop" / "native-trial",
    }


def _excluded_components(path, study_root):
    try:
        rel = path.relative_to(study_root)
    except ValueError:
        rel = path
    parts = [p.lower() for p in rel.parts]
    for name in parts:
        if name in HARD_EXCLUDE_TOKENS:
            return True
    # Defense in depth on absolute path components outside neutral containers.
    abs_parts = [p.lower() for p in Path(path).parts if p.lower() not in NEUTRAL_COMPONENTS]
    return any(p in HARD_EXCLUDE_TOKENS or p.startswith(".") for p in abs_parts)


def discover_targets(study_root, folders=STUDY_FOLDERS):
    """Discover root-level target JSONs of third-party projects only.

    Returns descriptor dicts; does NOT read file contents.
    """
    study_root = Path(study_root).expanduser()
    found = []
    if not study_root.is_dir():
        return found
    for folder in folders:
        folder_root = study_root / folder
        if not folder_root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(str(folder_root), followlinks=False):
            current = Path(dirpath)
            # Prune in place: never descend into subdrafts, backups, resources,
            # media/showcase folders or dot directories.
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d.lower() not in SKIP_DIR_NAMES
                and not d.startswith(".")
                and not (current / d).is_symlink()
                and d.lower() not in HARD_EXCLUDE_TOKENS
            )
            rel_dir = current.relative_to(folder_root)
            if any(
                part.lower() in SKIP_DIR_NAMES or part.lower() in HARD_EXCLUDE_TOKENS
                for part in rel_dir.parts
            ):
                continue
            if _excluded_components(current, study_root):
                continue
            present = sorted(set(filenames) & set(TARGET_FILENAMES))
            if not present:
                continue
            markers = (set(filenames) & ROOT_MARKERS) or (set(dirnames) & ROOT_MARKERS)
            if not markers:
                continue
            for name in present:
                p = current / name
                if p.is_symlink() or not p.is_file():
                    continue
                if _excluded_components(p, study_root):
                    continue
                found.append(
                    {
                        "path": str(p),
                        "relative_path": str(p.relative_to(study_root)),
                        "folder": folder,
                        "project": str(current.relative_to(folder_root)),
                        "filename": name,
                        "size_bytes": p.stat().st_size,
                        "root_markers": sorted(markers),
                    }
                )
    return found


def read_plaintext_json(path, max_bytes=MAX_TARGET_BYTES):
    """Read a root-level target file; classify without ever decrypting."""
    p = Path(path)
    size = p.stat().st_size
    if size > max_bytes:
        raise UnsafeSnippetError(
            ["target exceeds max read bytes: %d > %d" % (size, max_bytes)],
            code="target_too_large",
        )
    raw = p.read_bytes()
    sha = _sha256_bytes(raw)
    stripped = raw.lstrip()
    if not stripped.startswith((b"{", b"[")):
        raise PlaintextRequiredError(
            ["non-plaintext payload; marked reference_only, decryption forbidden"],
            code="non_plaintext_reference_only",
        )
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PlaintextRequiredError(
            ["invalid UTF-8 JSON: %s; marked reference_only" % exc],
            code="non_plaintext_reference_only",
        )
    if not isinstance(doc, dict):
        raise PlaintextRequiredError(
            ["plaintext JSON root is not an object"], code="non_plaintext_reference_only"
        )
    return doc, sha


def _lightweight_summary(doc):
    mats = doc.get("materials", {})
    tracks = doc.get("tracks", [])
    return {
        "new_version": str(doc.get("new_version", "")),
        "version": doc.get("version"),
        "duration_us": doc.get("duration_us", doc.get("duration")),
        "top_level_keys": sorted(doc),
        "track_types": sorted({t.get("type") for t in tracks if isinstance(t, dict)}),
        "material_categories": sorted(k for k, v in mats.items() if isinstance(v, list)),
        "track_count": len(tracks),
        "segment_count": sum(len(t.get("segments", [])) for t in tracks if isinstance(t, dict)),
        "canvas_config": doc.get("canvas_config"),
    }


def build_inventory(study_root, presets_root=None, folders=STUDY_FOLDERS):
    """Deduplicate by content sha256 and compute plaintext readability rates."""
    targets = discover_targets(study_root, folders=folders)
    by_hash = defaultdict(
        lambda: {
            "paths": [],
            "folder": None,
            "filename": None,
            "size_bytes": None,
            "status": None,
            "summary": None,
            "reason": None,
        }
    )
    for item in targets:
        try:
            doc, sha = read_plaintext_json(item["path"])
        except UnsafeSnippetError as exc:
            entry = by_hash[_sha256_bytes(Path(item["path"]).read_bytes())]
            entry["paths"].append(item["relative_path"])
            entry["folder"] = entry["folder"] or item["folder"]
            entry["filename"] = entry["filename"] or item["filename"]
            entry["size_bytes"] = entry["size_bytes"] or item["size_bytes"]
            entry["status"] = "reference_only"
            entry["reason"] = exc.code
            continue
        entry = by_hash[sha]
        entry["paths"].append(item["relative_path"])
        entry["folder"] = entry["folder"] or item["folder"]
        entry["filename"] = entry["filename"] or item["filename"]
        entry["size_bytes"] = entry["size_bytes"] or item["size_bytes"]
        entry["status"] = "plaintext_json"
        entry["summary"] = _lightweight_summary(doc)

    unique = []
    for sha, entry in sorted(by_hash.items(), key=lambda kv: (kv[1]["filename"], kv[1]["paths"][0])):
        unique.append(
            {
                "sha256": sha,
                "filename": entry["filename"],
                "folder": entry["folder"],
                "size_bytes": entry["size_bytes"],
                "status": entry["status"],
                "reason": entry["reason"],
                "occurrences": len(entry["paths"]),
                "first_path": entry["paths"][0],
                "duplicate_paths": entry["paths"][1:],
                "summary": entry["summary"],
            }
        )
    plain_unique = sum(1 for u in unique if u["status"] == "plaintext_json")
    plain_files = sum(u["occurrences"] for u in unique if u["status"] == "plaintext_json")
    by_filename = {}
    for name in TARGET_FILENAMES:
        rows = [u for u in unique if u["filename"] == name]
        p_unique = sum(1 for u in rows if u["status"] == "plaintext_json")
        p_files = sum(u["occurrences"] for u in rows if u["status"] == "plaintext_json")
        by_filename[name] = {
            "unique_contents": len(rows),
            "plaintext_unique": p_unique,
            "files": sum(u["occurrences"] for u in rows),
            "plaintext_files": p_files,
            "plaintext_readable_rate_unique": round(p_unique / len(rows), 4) if rows else 0.0,
            "plaintext_readable_rate_files": round(p_files / sum(u["occurrences"] for u in rows), 4)
            if rows
            else 0.0,
            "reference_only_unique": len(rows) - p_unique,
        }
    result = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": _utc_now(),
        "validation_level": "structural_only",
        "application_verified": False,
        "study_root": str(Path(study_root)),
        "folders": list(folders),
        "counts": {
            "discovered_files": len(targets),
            "unique_contents": len(unique),
            "plaintext_unique": plain_unique,
            "reference_only_unique": len(unique) - plain_unique,
            "duplicate_files": len(targets) - len(unique),
            "plaintext_readable_rate_unique": round(plain_unique / len(unique), 4) if unique else 0.0,
            "plaintext_readable_rate_files": round(plain_files / len(targets), 4) if targets else 0.0,
        },
        "by_filename": by_filename,
        "unique_contents": unique,
    }
    if presets_root:
        result["preset_samples"] = inventory_presets(presets_root)
    return result


def _preset_files(presets_root):
    root = Path(presets_root).expanduser()
    if not root.is_dir():
        return []
    return sorted(
        p
        for p in root.rglob("*.json")
        if p.is_file()
        and not p.is_symlink()
        and not any("backup" in part.lower() or part.startswith(".") for part in p.parts)
    )


def inventory_presets(presets_root):
    rows = []
    for p in _preset_files(presets_root):
        try:
            doc, sha = read_plaintext_json(p)
        except UnsafeSnippetError:
            continue
        mats = doc.get("materials", {})
        rows.append(
            {
                "relative_path": str(p.relative_to(presets_root)),
                "sha256": sha,
                "canvas_config": doc.get("canvas_config"),
                "preset_id": doc.get("preset_id"),
                "category": doc.get("category"),
                "window_orig_s": doc.get("window_orig_s"),
                "duration_us": doc.get("duration_us"),
                "track_count": len(doc.get("tracks", [])),
                "material_counts": {k: len(v) for k, v in mats.items() if isinstance(v, list)},
                "declared_slots": doc.get("slots", []),
                "embedded_compound_drafts": sum(
                    1
                    for m in mats.get("drafts", [])
                    if isinstance(m, dict) and isinstance(m.get("draft"), dict)
                ),
            }
        )
    return rows


def _range_of(segment):
    tr = segment.get("target_timerange") or {}
    start = int(tr.get("start", 0) or 0)
    duration = int(tr.get("duration", 0) or 0)
    return start, start + duration


def _clamp_keyframes(segment_keyframes, delta, overlap_len, reasons, warnings):
    """Clip keyframe offsets to [delta, delta+overlap_len] and rebase to 0."""
    out = []
    lo, hi = delta, delta + overlap_len
    for group in segment_keyframes or []:
        if not isinstance(group, dict):
            reasons.append("invalid_keyframe_group")
            continue
        items = group.get("keyframe_list") or []
        timed = [k for k in items if isinstance(k, dict) and "time_offset" in k]
        kept, dropped = [], []
        for k in items:
            if not isinstance(k, dict):
                continue
            if "time_offset" not in k:
                kept.append(copy.deepcopy(k))  # Bezier control point
                continue
            t = int(k["time_offset"])
            if lo <= t <= hi:
                nk = copy.deepcopy(k)
                nk["time_offset"] = t - delta
                kept.append(nk)
            else:
                dropped.append((t, k))
        # Conservative check: an out-of-window keyframe whose Bezier handle
        # reaches into the kept window makes boundary truncation ambiguous.
        for t, k in dropped:
            left = (k.get("left_control") or {}).get("x") or 0
            right = (k.get("right_control") or {}).get("x") or 0
            for ctrl in (left, right):
                if not isinstance(ctrl, (int, float)):
                    continue
                ctrl_us = int(ctrl) if abs(ctrl) > 1 else 0  # normalized != us
                if ctrl_us and lo <= t + ctrl_us <= hi:
                    reasons.append("boundary_keyframe_handle_crossing")
        timed_kept = [k for k in kept if "time_offset" in k]
        if timed_kept:
            ng = copy.deepcopy(group)
            # Control points without time_offset belong to timed keyframes;
            # keep only those still bounded by the retained keyframe span.
            ng["keyframe_list"] = kept
            out.append(ng)
        elif timed:
            if all(int(k["time_offset"]) > hi for k in timed):
                # Animation starts after the cut: no keyframe affects the window.
                warnings.append("post_window_keyframes_trimmed")
            else:
                # All keyframes are before the cut; the held value may depend
                # on the removed animation curve, so refuse to guess.
                reasons.append("pre_window_keyframe_held_value_ambiguous")
    return out


def _clamp_segment(seg, w_start, w_end, reasons, warnings):
    s_start, s_end = _range_of(seg)
    overlap_start = max(s_start, w_start)
    overlap_end = min(s_end, w_end)
    overlap_len = overlap_end - overlap_start
    if overlap_len <= 0:
        return None
    delta = overlap_start - s_start
    out = copy.deepcopy(seg)
    tr = out.setdefault("target_timerange", {})
    tr["start"] = overlap_start - w_start
    tr["duration"] = overlap_len
    src = out.get("source_timerange")
    if isinstance(src, dict) and "duration" in src:
        src_dur = int(src.get("duration", 0) or 0)
        src_start = int(src.get("start", 0) or 0)
        orig_target = max(1, s_end - s_start)
        if abs(src_dur - orig_target) > max(1000, orig_target * 0.01):
            # Non-unity speed: proportional clip keeps the speed ratio intact.
            ratio = src_dur / orig_target
            src["duration"] = int(round(overlap_len * ratio))
            src["start"] = src_start + int(round(delta * ratio))
            warnings.append("proportional_source_timerange_for_speed")
        else:
            src["duration"] = overlap_len
            src["start"] = src_start + delta
    render = out.get("render_timerange")
    if isinstance(render, dict) and "duration" in render:
        r_dur = int(render.get("duration", 0) or 0)
        r_start = int(render.get("start", 0) or 0)
        if r_dur == s_end - s_start:
            render["duration"] = overlap_len
            render["start"] = r_start + delta
        else:
            warnings.append("render_timerange_nonmatching_kept")
    if "_orig_start_s" in out and "_orig_end_s" in out:
        out["_orig_start_s"] = round(overlap_start / 1e6, 6)
        out["_orig_end_s"] = round(overlap_end / 1e6, 6)
    if "common_keyframes" in out and out["common_keyframes"]:
        out["common_keyframes"] = _clamp_keyframes(
            out["common_keyframes"], delta, overlap_len, reasons, warnings
        )
        if not out["common_keyframes"]:
            out.pop("common_keyframes", None)
    return out


def _uid_like(value):
    return isinstance(value, str) and bool(UUID_RE.fullmatch(value))


def _is_engine_constant_id(value):
    """UUIDv5 mask/effect constants are engine identities, not draft-local IDs."""
    return isinstance(value, str) and bool(ENGINE_CONSTANT_UUID_RE.fullmatch(value))


def _collect_constant_material_ids(materials):
    out = set()
    for items in (materials or {}).values():
        if isinstance(items, list):
            for m in items:
                if isinstance(m, dict):
                    cid = m.get("constant_material_id")
                    if isinstance(cid, str) and cid:
                        out.add(cid.upper())
    return out


def _collect_id_refs(node, found):
    """Collect draft-local UUID references in a segment or material subtree."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in RESOURCE_ID_KEYS:
                continue
            if k in ID_KEYS or k in ID_LIST_KEYS:
                if isinstance(v, str) and _uid_like(v):
                    found.add(v.upper())
                elif isinstance(v, list):
                    for x in v:
                        if _uid_like(x):
                            found.add(x.upper())
            elif k in ("draft_file_path", "draft_config_path", "draft_cover_path"):
                for match in UUID_RE.findall(str(v)):
                    found.add(match.upper())
            elif isinstance(v, (dict, list)):
                _collect_id_refs(v, found)
    elif isinstance(node, list):
        for item in node:
            _collect_id_refs(item, found)


def _scrub_paths(node, external_resources, context=""):
    """Replace absolute personal/cache paths with portable placeholders."""
    if isinstance(node, dict):
        for k, v in list(node.items()):
            if k in PATH_VALUE_KEYS and isinstance(v, str) and ABSOLUTE_PATH_RE.search(v):
                token = "##_external_resource_placeholder_%s_##" % _sha256_text(v)[:12]
                external_resources.append(
                    {
                        "placeholder": token,
                        "field": k,
                        "context": context,
                        "kind": "absolute_local_path",
                    }
                )
                node[k] = token
            elif isinstance(v, (dict, list)):
                _scrub_paths(v, external_resources, context)
            elif isinstance(v, str) and ABSOLUTE_PATH_RE.search(v):
                # Paths embedded inside serialized JSON strings (e.g. texts.content).
                token = "##_external_resource_placeholder_%s_##" % _sha256_text(v)[:12]
                external_resources.append(
                    {
                        "placeholder": token,
                        "field": k,
                        "context": context,
                        "kind": "embedded_absolute_path",
                    }
                )
                node[k] = ABSOLUTE_PATH_RE.sub(token, v)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            if isinstance(item, (dict, list)):
                _scrub_paths(item, external_resources, context)


def _material_index(materials):
    index = {}
    for cat, items in (materials or {}).items():
        if not isinstance(items, list):
            continue
        for m in items:
            if isinstance(m, dict) and m.get("id"):
                index[str(m["id"]).upper()] = (cat, m)
    return index


def _verify_dependencies(
    tracks,
    materials,
    keyframe_graphs,
    reasons,
    warnings,
    external_resources,
    *,
    allow_unresolved_compound=False,
    embedded_compounds=None,
    depth=0,
):
    """Check material, mask, keyframe-graph and compound-clip dependencies."""
    idx = _material_index(materials)
    # Jianying mask keyframes may address a mask's engine constant id rather
    # than its draft-local material id; both are valid targets.
    valid_keyframe_mat_ids = set(idx) | _collect_constant_material_ids(materials)
    graph_ids = {
        str(g.get("id")).upper() for g in (keyframe_graphs or []) if isinstance(g, dict) and g.get("id")
    }
    masks, keyframe_groups, keyframe_count, compounds = 0, 0, 0, 0
    for track in tracks or []:
        for seg in (track.get("segments") or []) if isinstance(track, dict) else []:
            if not isinstance(seg, dict):
                continue
            refs = []
            if seg.get("material_id"):
                refs.append(str(seg["material_id"]))
            for r in seg.get("extra_material_refs") or []:
                refs.append(str(r))
            for r in refs:
                if r.upper() not in idx:
                    reasons.append("dangling_material_ref:%s" % r[:8])
            cat_refs = {idx[r.upper()][0] for r in refs if r.upper() in idx}
            if "common_mask" in cat_refs or "masks" in cat_refs:
                masks += 1
            for kg in seg.get("common_keyframes") or []:
                if not isinstance(kg, dict):
                    continue
                keyframe_groups += 1
                mid = kg.get("material_id")
                if mid:
                    mid_str = str(mid)
                    if mid_str.upper() not in valid_keyframe_mat_ids:
                        if _is_engine_constant_id(mid_str):
                            warnings.append("external_engine_constant_keyframe_target:%s" % mid_str[:8])
                        else:
                            reasons.append("dangling_keyframe_material:%s" % mid_str[:8])
                for k in kg.get("keyframe_list") or []:
                    if not isinstance(k, dict):
                        continue
                    keyframe_count += 1
                    gid = k.get("graphID")
                    if gid and str(gid).upper() not in graph_ids:
                        reasons.append("missing_keyframe_graph:%s" % str(gid)[:8])
    # Compound-clip dependency safety: subdrafts are out of scope, so an
    # embedded `draft` is required; otherwise explicitly reject.
    for mid, (cat, mat) in idx.items():
        if cat == "drafts" or mat.get("type") == "combination":
            compounds += 1
            emb = mat.get("draft")
            if isinstance(emb, dict) and depth < 4:
                sub_reasons = []
                _verify_dependencies(
                    emb.get("tracks", []),
                    emb.get("materials", {}),
                    emb.get("keyframe_graph_list", []),
                    sub_reasons,
                    warnings,
                    external_resources,
                    allow_unresolved_compound=allow_unresolved_compound,
                    embedded_compounds=embedded_compounds,
                    depth=depth + 1,
                )
                reasons.extend("embedded_compound:" + r for r in sub_reasons)
                if embedded_compounds is not None:
                    embedded_compounds.append(mid)
            elif not allow_unresolved_compound:
                reasons.append("unresolved_compound_subdraft:%s" % mid[:8])
            else:
                warnings.append("unverified_external_compound_subdraft")
    # Masks must keep their constant/resource identity and external resources logged.
    for mid, (cat, mat) in idx.items():
        if cat in ("common_mask", "masks") or mat.get("type") == "mask":
            if not mat.get("constant_material_id") and not mat.get("resource_id"):
                warnings.append("mask_without_resource_identity:%s" % mid[:8])
    return {
        "material_count": len(idx),
        "mask_segment_refs": masks,
        "keyframe_groups": keyframe_groups,
        "keyframe_items": keyframe_count,
        "keyframe_graphs": len(graph_ids),
        "compound_clips": compounds,
    }


def extract_window(
    doc, window_us, source_ref="", *, source_sha256=None, source_type="template_json", strict=True
):
    """Extract a time-window track subtree with clean boundary clamping.

    ``window_us`` is an absolute ``(start_us, end_us)`` pair. Returns a
    self-contained structural excerpt, or raises ``UnsafeSnippetError``.
    """
    if not isinstance(doc, dict):
        raise UnsafeSnippetError(["source is not a JSON object"])
    try:
        w_start, w_end = int(window_us[0]), int(window_us[1])
    except (TypeError, ValueError, IndexError):
        raise UnsafeSnippetError(["invalid window_us"])
    if w_start < 0 or w_end <= w_start:
        raise UnsafeSnippetError(["window_us must satisfy 0 <= start < end"])
    doc_dur = doc.get("duration_us", doc.get("duration"))
    if isinstance(doc_dur, (int, float)) and w_end > int(doc_dur) + 1000:
        raise UnsafeSnippetError(
            ["window end %d exceeds source duration %d" % (w_end, int(doc_dur))],
            code="window_out_of_range",
        )
    reasons, warnings = [], []
    tracks_out = []
    for track in doc.get("tracks", []):
        if not isinstance(track, dict):
            continue
        kept_segs = []
        for seg in track.get("segments") or []:
            if not isinstance(seg, dict):
                continue
            clamped = _clamp_segment(seg, w_start, w_end, reasons, warnings)
            if clamped is not None:
                kept_segs.append(clamped)
        if not kept_segs:
            continue
        nt = copy.deepcopy(track)
        nt["segments"] = kept_segs
        tracks_out.append(nt)
    if not tracks_out:
        raise UnsafeSnippetError(["no segments overlap the requested window"], code="empty_window")
    if reasons and strict:
        raise UnsafeSnippetError(reasons, code="unsafe_boundary_clip")

    # Dependency closure: start from kept segments, then expand through
    # top-level materials until no new referenced ID appears.
    needed = set()
    for t in tracks_out:
        for s in t["segments"]:
            _collect_id_refs(s, needed)
    idx = _material_index(doc.get("materials", {}))
    mat_out = defaultdict(list)
    expanded = set()
    queue = list(needed)
    while queue:
        mid = queue.pop().upper()
        if mid in expanded or mid not in idx:
            continue
        expanded.add(mid)
        cat, mat = idx[mid]
        clone = copy.deepcopy(mat)
        mat_out[cat].append(clone)
        nested = set()
        _collect_id_refs(clone, nested)
        queue.extend(nested - expanded)
    # Keep deterministic order of materials as in the source.
    ordered_mats = {}
    for cat, items in (doc.get("materials") or {}).items():
        if cat not in mat_out:
            continue
        keep_ids = {str(m["id"]).upper() for m in mat_out[cat] if m.get("id")}
        ordered_mats[cat] = [
            copy.deepcopy(m)
            for m in items
            if isinstance(m, dict) and str(m.get("id", "")).upper() in keep_ids
        ]
    graph_ids = set()
    for t in tracks_out:
        for s in t["segments"]:
            for kg in s.get("common_keyframes") or []:
                for k in (kg.get("keyframe_list") or []) if isinstance(kg, dict) else []:
                    if isinstance(k, dict) and k.get("graphID"):
                        graph_ids.add(str(k["graphID"]).upper())
    graphs_out = [
        copy.deepcopy(g)
        for g in doc.get("keyframe_graph_list", [])
        if isinstance(g, dict) and str(g.get("id", "")).upper() in graph_ids
    ]

    external_resources = []
    _scrub_paths(tracks_out, external_resources, "tracks")
    _scrub_paths(ordered_mats, external_resources, "materials")
    _scrub_paths(graphs_out, external_resources, "keyframe_graph_list")
    # Scrub any preset metadata paths too.
    meta = {}
    for key in ("preset_id", "category", "name", "when", "avoid", "params", "slots"):
        if key in doc:
            meta[key] = copy.deepcopy(doc[key])

    dep_reasons, dep_warnings = [], []
    embedded_compounds = []
    dep_stats = _verify_dependencies(
        tracks_out,
        ordered_mats,
        graphs_out,
        dep_reasons,
        dep_warnings,
        external_resources,
        allow_unresolved_compound=not strict,
        embedded_compounds=embedded_compounds,
    )
    if dep_reasons and strict:
        raise UnsafeSnippetError(dep_reasons, code="unsafe_dependencies")
    warnings.extend(dep_warnings)
    window_len = w_end - w_start
    return {
        "schema_version": SCHEMA_VERSION,
        "source_ref": source_ref,
        "source_sha256": source_sha256,
        "source_type": source_type,
        "source_new_version": str(doc.get("new_version", "")),
        "source_version": doc.get("version"),
        "window_orig_us": [w_start, w_end],
        "window_us": [0, window_len],
        "duration_us": window_len,
        "tracks": tracks_out,
        "materials": ordered_mats,
        "keyframe_graph_list": graphs_out,
        "preset_meta": meta,
        "external_resources": external_resources,
        "dependencies": dict(
            dep_stats,
            referenced_material_ids=sorted(expanded),
            embedded_compound_ids=embedded_compounds,
        ),
        "warnings": warnings,
        "validation_level": "structural_only",
        "application_verified": False,
    }


def mine_slots(extracted):
    """Mine replaceable text / image / footage slots from the extracted subtree."""
    idx = _material_index(extracted.get("materials", {}))
    used_by = defaultdict(set)
    for t in extracted.get("tracks", []):
        ttype = t.get("type", "")
        for s in t.get("segments") or []:
            refs = ([str(s["material_id"])] if s.get("material_id") else []) + [
                str(r) for r in (s.get("extra_material_refs") or [])
            ]
            for r in refs:
                used_by[r.upper()].add((ttype, str(s.get("id", ""))))
    slots = []
    for mid, (cat, mat) in sorted(idx.items(), key=lambda kv: (kv[1][0], kv[0])):
        if cat not in SLOT_KIND_BY_CATEGORY:
            continue
        kind, subtype = SLOT_KIND_BY_CATEGORY[cat]
        content_preview, text_len = "", None
        if kind == "text":
            content = mat.get("content")
            parsed = None
            if isinstance(content, str):
                try:
                    parsed = json.loads(content)
                except ValueError:
                    parsed = None
            if isinstance(parsed, dict) and isinstance(parsed.get("text"), str):
                content_preview = parsed["text"][:60]
                text_len = len(parsed["text"])
            elif isinstance(mat.get("text"), str):
                content_preview = mat["text"][:60]
                text_len = len(mat["text"])
        refs = sorted(used_by.get(mid, set()))
        is_compound_substitute = bool(
            cat == "videos"
            and any(
                other.get("combination_id") == mat.get("id")
                or other.get("id") == mat.get("material_id")
                for other in extracted.get("materials", {}).get("drafts", [])
                if isinstance(other, dict)
            )
        )
        slots.append(
            {
                "slot_id": "slot_%s_%s" % (kind, _sha256_text(mid)[:10]),
                "kind": kind,
                "subtype": subtype,
                "material_id": mid,
                "material_category": cat,
                "material_name": str(mat.get("material_name", ""))[:80],
                "text_preview": content_preview,
                "text_char_count": text_len,
                "replaceable_fields": {
                    "text": ["content.text", "font_path", "text_color"],
                    "image": ["path", "resource_id", "material_name"],
                    "footage": ["path", "material_id", "material_name", "width", "height"],
                }[kind],
                "track_types": sorted({x[0] for x in refs}),
                "segment_ids": sorted({x[1] for x in refs if x[1]}),
                "is_compound_substitute": is_compound_substitute,
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "validation_level": "structural_only",
        "application_verified": False,
        "preset_slot_hints": extracted.get("preset_meta", {}).get("slots", []),
        "counts": dict(Counter(s["kind"] for s in slots), total=len(slots)),
        "slots": slots,
    }


def blank_4x3_json(duration_us=0, fps=DEFAULT_FPS, target_version=None):
    """Create a blank 4:3 Jianying-style JSON shell."""
    return {
        "canvas_config": dict(CANVAS_4X3),
        "fps": int(fps),
        "render_index_track_mode_on": True,
        "color_space": "",
        "duration_us": int(duration_us),
        "duration": int(duration_us),
        "id": str(uuid.uuid4()).upper(),
        "tracks": [],
        "materials": {},
        "keyframe_graph_list": [],
        "version": 360000,
        "new_version": target_version or "137.0.0",
        "config": {},
        "keyframes": {},
        "platform": {},
        "last_modified_platform": {},
        "uneven_animation_template_info": {},
        "update_time": 1,
        "is_minimal_draft": True,
        "extra_info": {},
        "path": "",
    }


def _collect_all_local_ids(node, found, constant_ids=frozenset()):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in RESOURCE_ID_KEYS:
                continue
            if (
                k in ID_KEYS
                and isinstance(v, str)
                and _uid_like(v)
                and not _is_engine_constant_id(v)
                and v.upper() not in constant_ids
            ):
                found.add(v.upper())
            if k in ID_LIST_KEYS and isinstance(v, list):
                for x in v:
                    if _uid_like(x):
                        found.add(x.upper())
            if k in SUBDRAFT_PATH_KEYS and isinstance(v, str):
                for x in UUID_RE.findall(v):
                    found.add(x.upper())
            if isinstance(v, (dict, list)):
                _collect_all_local_ids(v, found, constant_ids)
    elif isinstance(node, list):
        for item in node:
            _collect_all_local_ids(item, found, constant_ids)


def _remap_ids(node, id_map, constant_ids=frozenset()):
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if isinstance(v, str):
                if (
                    k in ID_KEYS
                    and v.upper() in id_map
                    and not _is_engine_constant_id(v)
                    and v.upper() not in constant_ids
                ):
                    out[k] = id_map[v.upper()]
                elif k in SUBDRAFT_PATH_KEYS:
                    out[k] = UUID_RE.sub(lambda m: id_map.get(m.group(0).upper(), m.group(0)), v)
                else:
                    out[k] = v
            elif isinstance(v, list):
                if k in ID_LIST_KEYS:
                    out[k] = [id_map.get(x.upper(), x) if _uid_like(x) else x for x in v]
                else:
                    out[k] = [_remap_ids(x, id_map, constant_ids) for x in v]
            elif isinstance(v, dict):
                out[k] = _remap_ids(v, id_map, constant_ids)
            else:
                out[k] = v
        return out
    if isinstance(node, list):
        return [_remap_ids(x, id_map, constant_ids) for x in node]
    return node


def inject_into_blank(extracted, slots=None, *, seed=None, target_version=None):
    """Inject an extracted subtree into a 4:3 blank JSON with fresh IDs."""
    old_ids = set()
    payload = {
        "tracks": copy.deepcopy(extracted.get("tracks", [])),
        "materials": copy.deepcopy(extracted.get("materials", {})),
        "keyframe_graph_list": copy.deepcopy(extracted.get("keyframe_graph_list", [])),
    }
    constants = _collect_constant_material_ids(payload["materials"])
    _collect_all_local_ids(payload, old_ids, constants)
    if slots and isinstance(slots, dict):
        for s in slots.get("slots", []):
            if _uid_like(s.get("material_id")):
                old_ids.add(str(s["material_id"]).upper())
    seed_base = str(extracted.get("source_sha256") or "")[:16]
    seed_str = seed or (seed_base + ":" + str(extracted.get("window_orig_us", "")))
    id_map = {}
    for old in sorted(old_ids):
        candidate = str(uuid.uuid5(NAMESPACE, "%s:%s" % (seed_str, old))).upper()
        suffix = 1
        while candidate in id_map or candidate in old_ids:
            candidate = str(uuid.uuid5(NAMESPACE, "%s:%s:%d" % (seed_str, old, suffix))).upper()
            suffix += 1
        id_map[old] = candidate
    mapped = _remap_ids(payload, id_map, constants)
    injected = blank_4x3_json(
        duration_us=extracted.get("duration_us", 0),
        target_version=target_version or extracted.get("source_new_version"),
    )
    injected.update(mapped)
    injected["window_orig_s"] = [round(x / 1e6, 6) for x in extracted.get("window_orig_us", [0, 0])]
    injected["source_sha256"] = extracted.get("source_sha256")
    injected["source_ref"] = extracted.get("source_ref")
    injected["source_type"] = extracted.get("source_type")
    injected["external_resources"] = copy.deepcopy(extracted.get("external_resources", []))
    deps = copy.deepcopy(extracted.get("dependencies", {}))
    for key in ("referenced_material_ids", "embedded_compound_ids"):
        if key in deps and isinstance(deps[key], list):
            deps[key] = [id_map.get(str(x).upper(), x) for x in deps[key]]
    injected["dependencies"] = deps
    injected["id_mapping"] = {
        "algorithm": "uuid5(namespace, seed:old_id)",
        "seed": seed_str,
        "count": len(id_map),
    }
    if slots:
        new_slots = copy.deepcopy(slots)
        for s in new_slots.get("slots", []):
            mid = s.get("material_id")
            if isinstance(mid, str):
                s["material_id"] = id_map.get(mid.upper(), mid)
            if isinstance(s.get("segment_ids"), list):
                s["segment_ids"] = [id_map.get(str(x).upper(), x) for x in s["segment_ids"]]
        injected["slots"] = new_slots.get("slots", [])
        injected["slot_counts"] = new_slots.get("counts", {})
    injected["validation_level"] = "structural_only"
    injected["application_verified"] = False
    return injected, id_map


def verify_readback(path, injected, *, expected_duration_us=None, old_ids=None):
    """Re-read an injected JSON from disk and check dependencies / duration / IDs."""
    p = Path(path)
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)
    checks, errors, warnings = {}, [], []
    canvas = data.get("canvas_config") or {}
    w, h = canvas.get("width"), canvas.get("height")
    checks["canvas_4x3"] = w == CANVAS_4X3["width"] and h == CANVAS_4X3["height"]
    if not checks["canvas_4x3"]:
        errors.append("canvas_not_4x3")
    dur = data.get("duration_us")
    expected = expected_duration_us if expected_duration_us is not None else dur
    checks["duration_matches_window"] = dur == expected
    if not checks["duration_matches_window"]:
        errors.append("duration_mismatch:%s!=%s" % (dur, expected))
    seg_count = 0
    bounds_ok = True
    for t in data.get("tracks", []):
        for s in (t.get("segments") or []) if isinstance(t, dict) else []:
            seg_count += 1
            tr = s.get("target_timerange") or {}
            st = int(tr.get("start", 0) or 0)
            du = int(tr.get("duration", 0) or 0)
            if st < 0 or du <= 0 or st + du > int(dur or 0) + 1000:
                bounds_ok = False
                errors.append("segment_out_of_window:%s" % str(s.get("id", ""))[:8])
            for kg in s.get("common_keyframes") or []:
                for k in (kg.get("keyframe_list") or []) if isinstance(kg, dict) else []:
                    if isinstance(k, dict) and "time_offset" in k:
                        off = int(k["time_offset"])
                        if off < -1000 or off > du + 1000:
                            warnings.append("keyframe_offset_out_of_segment")
    checks["segments_within_window"] = bounds_ok
    checks["segment_count"] = seg_count
    dep_reasons = []
    dep_stats = _verify_dependencies(
        data.get("tracks", []),
        data.get("materials", {}),
        data.get("keyframe_graph_list", []),
        dep_reasons,
        warnings,
        data.get("external_resources", []),
    )
    checks["dependencies_resolved"] = not dep_reasons
    errors.extend(dep_reasons)
    # Fresh ID check: no old draft-local ID survives in mutable ID fields.
    leaked = set()
    if old_ids:
        found = set()
        constants = _collect_constant_material_ids(data.get("materials", {}))
        _collect_all_local_ids(
            {
                "tracks": data.get("tracks", []),
                "materials": data.get("materials", {}),
                "keyframe_graph_list": data.get("keyframe_graph_list", []),
            },
            found,
            constants,
        )
        leaked = found & {str(x).upper() for x in old_ids}
    checks["no_old_ids_leaked"] = not leaked
    if leaked:
        errors.append("old_id_leaked:%s" % sorted(leaked)[0][:8])
    # Slot material resolution.
    slot_ids = {str(s.get("material_id", "")).upper() for s in data.get("slots", [])}
    mat_ids = set(_material_index(data.get("materials", {})))
    checks["slots_resolved"] = slot_ids.issubset(mat_ids)
    if not checks["slots_resolved"]:
        errors.append("dangling_slot_material")
    # Portable paths: no absolute local paths remain.
    raw_text = json.dumps(data, ensure_ascii=False)
    checks["no_absolute_local_paths"] = not ABSOLUTE_PATH_RE.search(raw_text)
    if not checks["no_absolute_local_paths"]:
        errors.append("absolute_local_path_remains")
    checks["application_verified"] = False
    return {
        "path": str(p),
        "ok": not errors,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "dependencies": dep_stats,
        "validation_level": "structural_only",
        "application_verified": False,
    }


def build_version_profiles(plaintext_docs):
    """Derive observed structural profiles from real plaintext templates."""
    by_ver = defaultdict(list)
    all_key_sets = []
    for doc in plaintext_docs:
        ver = str(doc.get("new_version", "unknown"))
        by_ver[ver].append(doc)
        all_key_sets.append(set(doc))
    core_keys = set.intersection(*all_key_sets) if all_key_sets else set()
    profiles = {}
    for ver, docs in by_ver.items():
        key_sets = [set(d) for d in docs]
        union_keys = set.union(*key_sets) if key_sets else set()
        signature = {
            k
            for k in union_keys
            if sum(1 for ks in key_sets if k in ks) > len(key_sets) / 2 and k not in core_keys
        }
        cat_union, type_union = set(), set()
        for d in docs:
            cat_union.update(k for k, v in (d.get("materials") or {}).items() if isinstance(v, list))
            type_union.update(
                t.get("type") for t in d.get("tracks", []) if isinstance(t, dict) and t.get("type")
            )
        profiles[ver] = {
            "sample_count": len(docs),
            "core_required_keys": sorted(core_keys),
            "version_signature_keys": sorted(signature),
            "observed_top_level_keys": sorted(union_keys),
            "observed_material_categories": sorted(cat_union),
            "observed_track_types": sorted(type_union),
        }
    return profiles


def check_version_compatibility(doc, profile, version):
    """Check one structural document against a version's observed profile."""
    keys = set(doc)
    required = set(profile["core_required_keys"])
    missing = sorted(required - keys)
    missing_sig = sorted(set(profile["version_signature_keys"]) - keys)
    unknown = sorted(
        keys - set(profile["observed_top_level_keys"]) - PRESET_EXTENSION_KEYS - ANNOTATION_KEYS
    )
    cats = sorted(k for k, v in (doc.get("materials") or {}).items() if isinstance(v, list))
    bad_cats = sorted(set(cats) - set(profile["observed_material_categories"]))
    types = sorted(
        {t.get("type") for t in doc.get("tracks", []) if isinstance(t, dict) and t.get("type")}
    )
    bad_types = sorted(set(types) - set(profile["observed_track_types"]))
    if missing or bad_cats or bad_types:
        status = "incompatible"
    elif unknown or missing_sig:
        status = "partial_extension_keys"
    else:
        status = "compatible"
    return {
        "version": version,
        "status": status,
        "missing_required_keys": missing,
        "missing_version_signature_keys": missing_sig,
        "unsupported_material_categories": bad_cats,
        "unsupported_track_types": bad_types,
        "unknown_extension_keys": unknown,
        "annotation_keys_present": sorted(keys & ANNOTATION_KEYS),
    }


def batch_version_report(injected_docs, plaintext_docs, versions=None):
    """Batch structural compatibility report for specified Jianying versions."""
    profiles = build_version_profiles(plaintext_docs)
    versions = list(versions) if versions else sorted(profiles)
    report = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": _utc_now(),
        "validation_level": "structural_only",
        "application_verified": False,
        "disclaimer": "基于真实明文模板字段分布的离线结构兼容比对；非剪映客户端导入/渲染实测。",
        "requested_versions": versions,
        "observed_profiles": profiles,
        "results": {},
    }
    for ver in versions:
        profile = profiles.get(ver)
        rows = []
        if profile is None:
            # Nearest observed profile for structural comparison, clearly marked.
            if not profiles:
                rows = [{"case": "none", "status": "unknown", "reason": "no_plaintext_profile"}]
            else:
                nearest = min(
                    profiles,
                    key=lambda v: (
                        abs(float(v) - float(ver)) if re.fullmatch(r"\d+\.\d+\.\d+", v) else 1e9
                    ),
                )
                for label, doc in injected_docs:
                    row = check_version_compatibility(doc, profiles[nearest], nearest)
                    row["case"] = label
                    row["target_version"] = ver
                    row["compared_against_observed_version"] = nearest
                    rows.append(row)
        else:
            for label, doc in injected_docs:
                row = check_version_compatibility(doc, profile, ver)
                row["case"] = label
                row["compared_against_observed_version"] = ver
                rows.append(row)
        status_counts = dict(Counter(r["status"] for r in rows))
        report["results"][ver] = {
            "checked": len(rows),
            "status_counts": status_counts,
            "has_observed_samples": profile is not None,
            "cases": rows,
        }
    return report


def sha256_plaintext_original(path, max_bytes=MAX_TARGET_BYTES):
    """SHA-256 of an authorized plaintext original; ciphertext is reference_only."""
    p = Path(path).expanduser()
    if p.is_symlink() or not p.is_file():
        raise UnsafeSnippetError(["original is not a regular file"], code="invalid_source")
    size = p.stat().st_size
    if size > max_bytes:
        raise UnsafeSnippetError(
            ["original exceeds max read bytes: %d > %d" % (size, max_bytes)], code="target_too_large"
        )
    raw = p.read_bytes()
    if not raw.lstrip().startswith((b"{", b"[")):
        raise PlaintextRequiredError(
            ["non-plaintext original; marked reference_only, decryption forbidden"],
            code="non_plaintext_reference_only",
        )
    return _sha256_bytes(raw)


def read_runtime_app_version(app_bundle=APP_BUNDLE_DEFAULT):
    """Read the installed app version from Info.plist without touching the app.

    Purely background and read-only: uses ``plistlib`` on the bundle file,
    never launches/activates the app, never reads user defaults or personal
    data, never controls the GUI.
    """
    plist = Path(app_bundle).expanduser() / "Contents" / "Info.plist"
    result = {
        "app_bundle": str(app_bundle),
        "plist_path": str(plist),
        "read_mode": "background_readonly_plist",
        "application_launched": False,
        "foreground_access": False,
        "available": False,
        "runtime_version": None,
        "bundle_short_version": None,
        "bundle_version": None,
        "bundle_id": None,
        "plist_mtime_utc": None,
        "error": None,
    }
    try:
        with plist.open("rb") as f:
            info = plistlib.load(f)
        mtime = plist.stat().st_mtime
    except (OSError, ValueError, TypeError, plistlib.InvalidFileException) as exc:
        result["error"] = str(exc)
        return result
    short = str(info.get("CFBundleShortVersionString") or "").strip()
    build = str(info.get("CFBundleVersion") or "").strip()
    if not short and not build:
        result["error"] = "no_version_fields_in_info_plist"
        return result
    result.update(
        {
            "available": True,
            "bundle_short_version": short,
            "bundle_version": build,
            "bundle_id": str(info.get("CFBundleIdentifier") or "").strip(),
            "runtime_version": (short + "@" + build)
            if (short and build and short != build)
            else (short or build),
            "plist_mtime_utc": datetime.fromtimestamp(mtime, timezone.utc).isoformat(
                timespec="seconds"
            ),
        }
    )
    return result


def _plate_digest(plate):
    return _sha256_text(json.dumps(plate, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def _plate_local_ids(plate):
    constants = _collect_constant_material_ids(plate.get("materials", {}))
    found = set()
    _collect_all_local_ids(
        {
            "tracks": plate.get("tracks", []),
            "materials": plate.get("materials", {}),
            "keyframe_graph_list": plate.get("keyframe_graph_list", []),
        },
        found,
        constants,
    )
    return found


def _check_blank_4x3_plate(plate):
    if not isinstance(plate, dict):
        raise UnsafeSnippetError(["plate is not a JSON object"], code="invalid_plate")
    canvas = plate.get("canvas_config") or {}
    if canvas.get("width") != CANVAS_4X3["width"] or canvas.get("height") != CANVAS_4X3["height"]:
        raise UnsafeSnippetError(["plate canvas is not 4:3 (1440x1080)"], code="plate_not_4x3")
    if not isinstance(plate.get("tracks"), list) or not plate["tracks"]:
        raise UnsafeSnippetError(["plate has no target tracks"], code="target_track_not_found")
    if not isinstance(plate.get("materials"), dict):
        raise UnsafeSnippetError(["plate materials is not an object"], code="invalid_plate")
    if plate.get(APPLICATION_VERIFIED) is True:
        raise UnsafeSnippetError(
            ["plate carries an application_verified claim; structural tool refuses to inherit it"],
            code="unsupported_application_claim",
        )


def _resolve_target_tracks(plate, target_track, extracted_types):
    """Resolve an explicit target track index/type/id or per-type routing map."""
    tracks = plate["tracks"]

    def _one(sel, label):
        if isinstance(sel, bool) or sel is None:
            raise UnsafeSnippetError(["target_track_required:%s" % label], code="target_track_required")
        if isinstance(sel, int):
            if 0 <= sel < len(tracks) and isinstance(tracks[sel], dict):
                return sel
        elif isinstance(sel, str):
            hits = [
                i for i, t in enumerate(tracks) if isinstance(t, dict) and t.get("type") == sel
            ]
            if len(hits) == 1:
                return hits[0]
        elif isinstance(sel, dict):
            if "index" in sel:
                return _one(sel["index"], label)
            if "id" in sel:
                hits = [
                    i for i, t in enumerate(tracks) if isinstance(t, dict) and t.get("id") == sel["id"]
                ]
                if len(hits) == 1:
                    return hits[0]
            if "type" in sel:
                return _one(sel["type"], label)
        raise UnsafeSnippetError(["target_track_not_found:%s" % label], code="target_track_not_found")

    is_routing = (
        isinstance(target_track, dict)
        and bool(target_track)
        and all(isinstance(k, str) and k in extracted_types for k in target_track)
    )
    if is_routing:
        missing = sorted(extracted_types - set(target_track))
        if missing:
            raise UnsafeSnippetError(
                ["target_track_missing_for_types:%s" % ",".join(missing)],
                code="target_track_not_found",
            )
        return {ttype: _one(sel, ttype) for ttype, sel in target_track.items()}
    if target_track is None and len(tracks) == 1:
        target_track = 0
    idx = _one(target_track, "default")
    if len(extracted_types) > 1:
        raise UnsafeSnippetError(
            ["mixed_track_types_for_single_target:%s" % ",".join(sorted(extracted_types))],
            code="mixed_track_types_for_single_target",
        )
    return {next(iter(extracted_types)): idx}


def inject_into_plate(
    extracted, plate, target_track=None, slots=None, *, seed=None, target_version=None,
    source_plate_sha256=None,
):
    """Reuse a readable plaintext snippet on an existing 4:3 blank plate + target track.

    ``plate`` is a 4:3 blank-base JSON dict (or its path); ``target_track`` is an
    explicit index / type / id selector, or a ``{track_type: selector}`` routing
    map. Targeted tracks must exist and be empty; their type must match the
    snippet's track type. All draft-local IDs are regenerated to avoid any
    collision with the existing plate. Returns ``(plate_out, id_map)`` with
    ``validation_level=structural_only`` and ``application_verified=False``.
    """
    if not isinstance(extracted, dict):
        raise UnsafeSnippetError(["extracted is not an object"], code="invalid_extracted")
    if isinstance(plate, (str, os.PathLike)):
        p = Path(plate).expanduser()
        doc, _ = read_plaintext_json(p)
        plate = doc
    _check_blank_4x3_plate(plate)
    plate_sha = source_plate_sha256 or _plate_digest(plate)
    out = copy.deepcopy(plate)
    payload = {
        "tracks": copy.deepcopy(extracted.get("tracks", [])),
        "materials": copy.deepcopy(extracted.get("materials", {})),
        "keyframe_graph_list": copy.deepcopy(extracted.get("keyframe_graph_list", [])),
    }
    extracted_typed = []
    for track in payload["tracks"]:
        if not (track.get("segments") if isinstance(track, dict) else None):
            continue
        ttype = str(track.get("type") or "")
        if not ttype:
            raise UnsafeSnippetError(["extracted track missing type"], code="invalid_extracted")
        extracted_typed.append((ttype, track))
    if not extracted_typed:
        raise UnsafeSnippetError(["extracted has no segments"], code="empty_window")
    routes = _resolve_target_tracks(out, target_track, {t for t, _ in extracted_typed})
    for ttype, idx in routes.items():
        target = out["tracks"][idx]
        if target.get("type") != ttype:
            raise UnsafeSnippetError(
                ["target_track_type_mismatch:%s!=%s" % (target.get("type"), ttype)],
                code="target_track_type_mismatch",
            )
        if target.get("segments"):
            raise UnsafeSnippetError(
                ["target_track_not_blank:index=%d" % idx], code="target_track_not_blank"
            )

    constants = _collect_constant_material_ids(out["materials"]) | _collect_constant_material_ids(
        payload["materials"]
    )
    existing_ids = set()
    _collect_all_local_ids(
        {
            "tracks": out["tracks"],
            "materials": out["materials"],
            "keyframe_graph_list": out["keyframe_graph_list"],
        },
        existing_ids,
        constants,
    )
    old_ids = set()
    _collect_all_local_ids(payload, old_ids, constants)
    if slots and isinstance(slots, dict):
        for s in slots.get("slots", []):
            if _uid_like(s.get("material_id")):
                old_ids.add(str(s["material_id"]).upper())
    seed_base = str(extracted.get("source_sha256") or "")[:16]
    seed_str = seed or (
        seed_base + ":" + str(extracted.get("window_orig_us", "")) + ":" + plate_sha[:12]
    )
    id_map = {}
    forbidden = existing_ids | old_ids
    for old in sorted(old_ids):
        candidate = str(uuid.uuid5(NAMESPACE, "%s:%s" % (seed_str, old))).upper()
        suffix = 1
        while candidate in forbidden or candidate in id_map.values():
            candidate = str(uuid.uuid5(NAMESPACE, "%s:%s:%d" % (seed_str, old, suffix))).upper()
            suffix += 1
        id_map[old] = candidate
    mapped = _remap_ids(payload, id_map, constants)

    for ttype, track in extracted_typed:
        idx = routes[ttype]
        remapped_track = _remap_ids(track, id_map, constants)
        out["tracks"][idx].setdefault("segments", []).extend(remapped_track["segments"])
    for cat, items in mapped["materials"].items():
        if not isinstance(items, list):
            continue
        bucket = out["materials"].setdefault(cat, [])
        have = {str(m.get("id", "")).upper() for m in bucket if isinstance(m, dict)}
        for m in items:
            if isinstance(m, dict) and str(m.get("id", "")).upper() not in have:
                bucket.append(m)
                if m.get("id"):
                    have.add(str(m["id"]).upper())
    graph_have = {str(g.get("id", "")).upper() for g in out["keyframe_graph_list"] if isinstance(g, dict)}
    for g in mapped["keyframe_graph_list"]:
        if isinstance(g, dict) and str(g.get("id", "")).upper() not in graph_have:
            out["keyframe_graph_list"].append(g)
            if g.get("id"):
                graph_have.add(str(g["id"]).upper())

    new_dur = max(int(out.get("duration_us") or 0), int(extracted.get("duration_us") or 0))
    out["duration_us"] = new_dur
    out["duration"] = new_dur
    if target_version:
        out["new_version"] = target_version
    out["window_orig_s"] = [round(x / 1e6, 6) for x in extracted.get("window_orig_us", [0, 0])]
    out["source_sha256"] = extracted.get("source_sha256")
    out["source_ref"] = extracted.get("source_ref")
    out["source_type"] = extracted.get("source_type")
    out["external_resources"] = list(plate.get("external_resources", [])) + list(
        extracted.get("external_resources", [])
    )
    deps = copy.deepcopy(extracted.get("dependencies", {}))
    for key in ("referenced_material_ids", "embedded_compound_ids"):
        if key in deps and isinstance(deps[key], list):
            deps[key] = [id_map.get(str(x).upper(), x) for x in deps[key]]
    out["dependencies"] = deps
    out["id_mapping"] = {
        "algorithm": "uuid5(namespace, seed:old_id)",
        "seed": seed_str,
        "count": len(id_map),
    }
    if slots and isinstance(slots, dict):
        new_slots = copy.deepcopy(slots)
        for s in new_slots.get("slots", []):
            mid = s.get("material_id")
            if isinstance(mid, str):
                s["material_id"] = id_map.get(mid.upper(), mid)
            if isinstance(s.get("segment_ids"), list):
                s["segment_ids"] = [id_map.get(str(x).upper(), x) for x in s["segment_ids"]]
        out["slots"] = new_slots.get("slots", [])
        out["slot_counts"] = new_slots.get("counts", {})
    out["plate_sha256"] = plate_sha
    out["injection_mode"] = "existing_4x3_plate_target_track"
    out["target_tracks"] = {
        ttype: {"index": idx, "type": out["tracks"][idx].get("type")}
        for ttype, idx in sorted(routes.items())
    }
    out["validation_level"] = STRUCTURAL_ONLY
    out[APPLICATION_VERIFIED] = False
    out["staleness_status"] = "unverified_structural_only"
    return out, id_map


def reuse_snippet_to_plate(
    extracted, plate, target_track, *, out_path=None, slots=None, seed=None, target_version=None
):
    """Inject + persist + disk-readback on an existing 4:3 plate; returns full result."""
    plate_doc = plate
    if isinstance(plate, (str, os.PathLike)):
        plate_doc, _ = read_plaintext_json(plate)
    injected, id_map = inject_into_plate(
        extracted, plate_doc, target_track, slots=slots, seed=seed, target_version=target_version
    )
    # Pre-existing plate IDs are legitimately retained; only genuinely new IDs
    # may be checked for old-ID leakage.
    injected_old_ids = set(id_map) - _plate_local_ids(plate_doc)
    if out_path is None:
        import tempfile

        with tempfile.TemporaryDirectory(prefix="native_plate_") as tmp:
            p = _write_json(Path(tmp) / "reused_4x3.json", injected)
            rb = verify_readback(
                p, injected, expected_duration_us=injected["duration_us"], old_ids=injected_old_ids
            )
    else:
        p = _write_json(out_path, injected)
        rb = verify_readback(
            p, injected, expected_duration_us=injected["duration_us"], old_ids=injected_old_ids
        )
    return {
        "path": str(p) if out_path is not None else None,
        "injected": injected,
        "id_map": id_map,
        "readback": rb,
        "target_tracks": injected["target_tracks"],
        "validation_level": STRUCTURAL_ONLY,
        "application_verified": False,
    }


def validate_application_evidence(
    evidence, *, expected_source_sha256=None, expected_runtime_version=None,
    expected_plate_sha256=None,
):
    """Validate an independent real-device application test record (never fabricates one)."""
    if not isinstance(evidence, dict):
        if evidence is None:
            evidence = {}
        else:
            return {
                "valid": False,
                "application_verified": False,
                "checks": {},
                "reasons": ["evidence_not_object"],
            }
    reasons, checks = [], {}
    tid = str(evidence.get("independent_app_test_id") or "").strip()
    checks["independent_app_test_id"] = bool(tid)
    if not tid:
        reasons.append("missing_independent_app_test_id")
    kind = str(evidence.get("test_kind") or "")
    checks["independent_application_test_kind"] = kind in APPLICATION_TEST_KINDS
    if not checks["independent_application_test_kind"]:
        reasons.append("missing_or_non_application_test_kind")
    runtime = str(evidence.get("runtime_version") or "").strip()
    checks["runtime_version"] = bool(runtime)
    if not runtime:
        reasons.append("missing_runtime_version")
    if expected_runtime_version and runtime != str(expected_runtime_version):
        checks["runtime_version_matches_current"] = False
        reasons.append("runtime_version_mismatch")
    src_sha = str(evidence.get("source_sha256") or "").strip()
    checks["source_sha256"] = bool(src_sha)
    if not src_sha:
        reasons.append("missing_source_sha256")
    if expected_source_sha256 and src_sha.lower() != str(expected_source_sha256).lower():
        checks["source_digest_matches_original"] = False
        reasons.append("source_digest_mismatch")
    if expected_plate_sha256 and str(evidence.get("plate_sha256") or "").lower() != str(
        expected_plate_sha256
    ).lower():
        checks["plate_digest_matches_injected"] = False
        reasons.append("plate_digest_mismatch")
    video = evidence.get("video_source")
    video_ok = False
    if isinstance(video, dict):
        vsha = str(video.get("sha256") or "").strip()
        vpath = str(video.get("path") or "").strip()
        frames = video.get("frame_count")
        vkind = str(video.get("kind") or "")
        video_ok = (
            bool(vsha)
            and bool(vpath)
            and isinstance(frames, int)
            and not isinstance(frames, bool)
            and frames >= 1
            and vkind in VIDEO_SOURCE_KINDS
            and not any(
                vpath.lower().endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".json", ".webp")
            )
        )
    checks["video_source_present"] = video_ok
    if not video_ok:
        reasons.append("missing_or_invalid_video_source")
    if evidence.get(APPLICATION_VERIFIED) is True and reasons:
        reasons.append("self_declared_application_verified_rejected")
    valid = not reasons
    return {
        "valid": valid,
        "application_verified": valid,
        "checks": checks,
        "reasons": reasons,
    }


def verify_same_frame_comparison(
    comparison, evidence=None, *, expected_runtime_version=None, expected_source_sha256=None
):
    """Require independent application test + real video source for a same-frame verdict."""
    empty = {
        "status": "rejected_evidence_incomplete",
        "same_frame": None,
        "reasons": [],
        "checks": {},
        "validation_level": STRUCTURAL_ONLY,
        "application_verified": False,
    }
    if not isinstance(comparison, dict):
        empty["reasons"].append("comparison_not_object")
        return empty
    reasons, checks = empty["reasons"], empty["checks"]
    kind = str(comparison.get("comparison_kind") or "")
    checks["application_video_frame_comparison"] = kind in FRAME_COMPARISON_KINDS
    if not checks["application_video_frame_comparison"]:
        reasons.append("requires_independent_application_video_frame_comparison")
    tid = str(comparison.get("independent_app_test_id") or "").strip()
    checks["independent_app_test_id"] = bool(tid)
    if not tid:
        reasons.append("missing_independent_app_test_id")
    vsha = str(comparison.get("video_source_sha256") or "").strip()
    checks["video_source_sha256"] = bool(vsha)
    if not vsha:
        reasons.append("missing_video_source_sha256")
    ft = comparison.get("frame_time_us")
    fi = comparison.get("frame_index")
    has_frame = (isinstance(ft, (int, float)) and not isinstance(ft, bool) and ft >= 0) or (
        isinstance(fi, int) and not isinstance(fi, bool) and fi >= 0
    )
    checks["frame_locator_present"] = has_frame
    if not has_frame:
        reasons.append("missing_frame_locator")
    exp = str(comparison.get("expected_frame_sha256") or "").strip()
    obs = str(comparison.get("observed_frame_sha256") or "").strip()
    checks["two_frame_digests"] = bool(exp and obs)
    if not checks["two_frame_digests"]:
        reasons.append("missing_expected_or_observed_frame_digest")
    ev_obj = evidence if evidence is not None else comparison.get("application_evidence")
    ev = validate_application_evidence(
        ev_obj,
        expected_runtime_version=expected_runtime_version,
        expected_source_sha256=expected_source_sha256,
    )
    checks["application_evidence_valid"] = ev["valid"]
    if not ev["valid"]:
        reasons.extend("application_evidence:" + r for r in ev["reasons"])
    else:
        if tid != str(ev_obj.get("independent_app_test_id") or "").strip():
            reasons.append("test_id_mismatch_with_evidence")
        ev_vsha = str((ev_obj.get("video_source") or {}).get("sha256") or "").lower()
        if vsha.lower() != ev_vsha:
            reasons.append("video_source_sha256_mismatch_with_evidence")
        rt = str(comparison.get("runtime_version") or "").strip()
        if rt and ev_obj.get("runtime_version") and rt != ev_obj["runtime_version"]:
            reasons.append("runtime_version_mismatch_with_evidence")
        if expected_runtime_version and rt != str(expected_runtime_version):
            reasons.append("runtime_version_differs_from_actual")
    if reasons:
        return empty
    same = exp.lower() == obs.lower()
    return {
        "status": "verified_match" if same else "verified_mismatch",
        "same_frame": same,
        "reasons": [],
        "checks": checks,
        "validation_level": APPLICATION_VERIFIED,
        "application_verified": True,
        "independent_app_test_id": tid,
        "video_source_sha256": vsha,
    }


def check_staleness(
    record, *, runtime_version=None, current_source_sha256=None,
    app_bundle=APP_BUNDLE_DEFAULT, structural_readback=None,
):
    """Detect staleness after software upgrades using actual runtime version + original digest."""
    if not isinstance(record, dict):
        raise UnsafeSnippetError(["record is not a JSON object"], code="invalid_record")
    if runtime_version is None:
        runtime_info = read_runtime_app_version(app_bundle)
        runtime_version = runtime_info.get("runtime_version")
    else:
        runtime_info = {
            "runtime_version": str(runtime_version),
            "read_mode": "caller_supplied",
            "application_launched": False,
            "foreground_access": False,
        }
    recorded_sha = str(record.get("source_sha256") or "").lower()
    digest_status = "unknown"
    if current_source_sha256:
        digest_status = (
            "match" if recorded_sha == str(current_source_sha256).lower() else "mismatch"
        )
    ev = validate_application_evidence(record.get("application_evidence"))
    claimed = record.get(APPLICATION_VERIFIED) is True
    has_valid_app = claimed and ev["valid"]
    reasons = []
    if not has_valid_app:
        status = "unverified_structural_only"
        retest = True
        reasons.append("no_valid_independent_application_evidence")
    elif not runtime_version:
        status = "unknown_runtime_version"
        retest = True
        reasons.append("runtime_version_unavailable")
    elif str(record["application_evidence"].get("runtime_version")) != str(runtime_version):
        status = "stale_runtime_upgrade"
        retest = True
        reasons.append(
            "recorded_runtime:%s!=actual_runtime:%s"
            % (record["application_evidence"].get("runtime_version"), runtime_version)
        )
    elif digest_status == "mismatch":
        status = "stale_source_digest"
        retest = True
        reasons.append("recorded_source_sha256!=current_source_sha256")
    elif digest_status == "unknown":
        status = "current_runtime_unverified_source_digest"
        retest = True
        reasons.append("current_source_digest_not_supplied")
    else:
        status = "current"
        retest = False
    return {
        "status": status,
        "retest_required": retest,
        "reasons": reasons,
        "runtime_version": runtime_version,
        "runtime_info": runtime_info,
        "recorded_source_sha256": recorded_sha or None,
        "current_source_sha256": str(current_source_sha256).lower()
        if current_source_sha256
        else None,
        "source_digest_status": digest_status,
        "structural": {
            "validation_level": STRUCTURAL_ONLY,
            "passed": bool(structural_readback.get("ok"))
            if isinstance(structural_readback, dict)
            else None,
            "application_verified": False,
        },
        "application": {
            "record_claim": claimed,
            "evidence_valid": ev["valid"],
            "evidence_reasons": ev["reasons"],
            "verification_level": APPLICATION_VERIFIED if status == "current" else STRUCTURAL_ONLY,
        },
        "validation_level": STRUCTURAL_ONLY,
        "application_verified": False,
    }


def staleness_report(
    records, *, runtime_version=None, app_bundle=APP_BUNDLE_DEFAULT, source_digests=None
):
    """Batch staleness audit; ``records`` is a list of ``(label, record)`` or records."""
    source_digests = source_digests or {}
    rows, runtime_info = [], None
    for item in records:
        label, record = item if isinstance(item, tuple) and len(item) == 2 else (None, item)
        digest = source_digests.get("*") or (
            source_digests.get(label) if label is not None else None
        )
        row = check_staleness(
            record,
            runtime_version=runtime_version,
            current_source_sha256=digest,
            app_bundle=app_bundle,
        )
        if label is not None:
            row["case"] = label
        runtime_info = row["runtime_info"]
        rows.append(row)
    return {
        "generated_at_utc": _utc_now(),
        "runtime_info": runtime_info,
        "status_counts": dict(Counter(r["status"] for r in rows)),
        "retest_required_count": sum(1 for r in rows if r["retest_required"]),
        "results": rows,
        "validation_level": STRUCTURAL_ONLY,
        "application_verified": False,
        "disclaimer": "离线过期审计：结构检查与实际运行时版本/原件摘要比对，不执行应用实测。",
    }


def audit_native_trial(
    trial_dir, *, runtime_version=None, app_bundle=APP_BUNDLE_DEFAULT, source_digests=None
):
    """Audit only injected case records inside ``trial_dir`` (never reads outside it)."""
    root = Path(trial_dir).expanduser()
    if not root.is_dir():
        raise UnsafeSnippetError(["trial_dir does not exist"], code="invalid_trial_dir")
    report_path = root / "report.json"
    record = None
    if report_path.is_file():
        try:
            record = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record = None
    cases = []
    for p in sorted((root / "cases").glob("*/injected_4x3.json")):
        if p.is_symlink() or not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict):
            cases.append((p.parent.name, doc))
    out = staleness_report(
        cases if cases else ([("report", record)] if isinstance(record, dict) else []),
        runtime_version=runtime_version,
        app_bundle=app_bundle,
        source_digests=source_digests,
    )
    out["trial_dir"] = str(root)
    out["case_count"] = len(cases)
    return out


def _write_json(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    return p


def _relative_source(doc, source_ref):
    """Keep source references relative/portable and free of personal paths."""
    return ABSOLUTE_PATH_RE.sub("##_external_source_placeholder_##", str(source_ref))


def _find_clean_windows(doc, window_len_us=1_000_000, max_probes=60):
    """Find deterministic strict-safe windows in a real plaintext template."""
    dur = doc.get("duration_us", doc.get("duration", 0))
    if not isinstance(dur, (int, float)) or dur < window_len_us:
        return []
    step = max(250_000, window_len_us // 2)
    out = []
    for start in range(0, int(dur) - window_len_us + 1, step):
        window = (start, start + window_len_us)
        try:
            extract_window(doc, window, strict=True)
        except UnsafeSnippetError:
            continue
        out.append(window)
        if len(out) >= max_probes:
            break
    return out


def run_pipeline(
    out_dir, study_root=None, presets_root=None, versions=None, max_template_cases=4, max_preset_cases=3
):
    """Run the complete offline pipeline on real whitelisted samples.

    Writes only inside ``out_dir``; never touches source files.
    """
    roots = default_roots()
    study_root = Path(study_root or roots["study"]).expanduser()
    presets_root = Path(presets_root or roots["presets"]).expanduser()
    out_dir = Path(out_dir or roots["out"]).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    inv = build_inventory(study_root, presets_root=presets_root)
    _write_json(out_dir / "inventory.json", inv)

    # Load unique plaintext templates (dedup by content hash).
    plaintext_templates, template_meta = [], []
    seen_hashes = set()
    for item in inv["unique_contents"]:
        if item["filename"] != "template.json" or item["status"] != "plaintext_json":
            continue
        if item["sha256"] in seen_hashes:
            continue
        try:
            doc, sha = read_plaintext_json(study_root / item["first_path"])
        except UnsafeSnippetError:
            continue
        seen_hashes.add(sha)
        plaintext_templates.append(doc)
        template_meta.append((item["first_path"], sha, doc))

    cases_dir = out_dir / "cases"
    cases_summary, injected_docs, rejections = [], [], []

    # Explicit rejection sample: first ciphertext draft_content.json (reference only).
    for item in inv["unique_contents"]:
        if item["status"] == "reference_only":
            rejections.append(
                {
                    "source_ref": item["first_path"],
                    "filename": item["filename"],
                    "status": "rejected_reference_only",
                    "reason": item["reason"],
                    "decryption_attempted": False,
                }
            )
            break

    # Preset cases (self-contained embedded compound drafts, masks, keyframes).
    preset_files = _preset_files(presets_root)
    preset_picks = [
        p
        for p in preset_files
        if any(tag in p.name for tag in ("JY-XD-03", "JY-XD-07", "JY-XD-05", "JY-XD-01"))
    ][:max_preset_cases] or preset_files[:max_preset_cases]
    case_id = 0
    for p in preset_picks:
        try:
            doc, sha = read_plaintext_json(p)
        except UnsafeSnippetError:
            continue
        dur = doc.get("duration_us", 0)
        win = (0, min(int(dur), 1_500_000))
        ref = "xiaoding-30/" + str(p.relative_to(presets_root))
        try:
            extracted = extract_window(
                doc, win, source_ref=ref, source_sha256=sha, source_type="preset_json", strict=True
            )
        except UnsafeSnippetError as exc:
            rejections.append(
                {
                    "source_ref": ref,
                    "reason": exc.code,
                    "details": exc.reasons,
                    "decryption_attempted": False,
                }
            )
            continue
        slots = mine_slots(extracted)
        injected, id_map = inject_into_blank(extracted, slots)
        case_id += 1
        case_name = "case_%02d_%s" % (case_id, doc.get("preset_id", "preset").lower())
        cdir = cases_dir / case_name
        _write_json(cdir / "extracted.json", extracted)
        _write_json(cdir / "slots.json", slots)
        inj_path = _write_json(cdir / "injected_4x3.json", injected)
        rb = verify_readback(
            inj_path, injected, expected_duration_us=extracted["duration_us"], old_ids=set(id_map)
        )
        _write_json(cdir / "readback.json", rb)
        cases_summary.append(
            {
                "case_id": case_name,
                "source_ref": ref,
                "source_type": "preset_json",
                "window_us": list(win),
                "source_new_version": injected.get("new_version"),
                "slots": slots["counts"],
                "dependencies": extracted["dependencies"],
                "id_count": len(id_map),
                "readback_ok": rb["ok"],
                "readback_errors": rb["errors"],
                "validation_level": "structural_only",
                "application_verified": False,
                "files": ["extracted.json", "slots.json", "injected_4x3.json", "readback.json"],
            }
        )
        if rb["ok"]:
            injected_docs.append((case_name, injected))

    # Template cases: prioritize 小鼎30, then spread across versions/folders.
    def _priority(row):
        path, sha, doc = row
        score = 0
        if "学习30期" in path:
            score -= 100
        if "小鼎" in path:
            score -= 10
        return (score, path)

    ordered = sorted(template_meta, key=_priority)
    used_versions = set()
    picked = []
    for row in ordered:
        if len(picked) >= max_template_cases:
            break
        ver = str(row[2].get("new_version", ""))
        # Prefer diversity of versions while still prioritizing 小鼎30.
        if ver in used_versions and len(picked) < 2:
            continue
        windows = _find_clean_windows(row[2])
        if not windows:
            continue
        picked.append((row, windows[0]))
        used_versions.add(ver)
    for row, win in picked:
        path, sha, doc = row
        ref = _relative_source(doc, path)
        try:
            extracted = extract_window(
                doc, win, source_ref=ref, source_sha256=sha, source_type="template_json", strict=True
            )
        except UnsafeSnippetError as exc:
            rejections.append(
                {
                    "source_ref": ref,
                    "window_us": list(win),
                    "reason": exc.code,
                    "details": exc.reasons,
                    "decryption_attempted": False,
                }
            )
            continue
        slots = mine_slots(extracted)
        injected, id_map = inject_into_blank(extracted, slots)
        case_id += 1
        case_name = "case_%02d_%s" % (case_id, "template")
        cdir = cases_dir / case_name
        _write_json(cdir / "extracted.json", extracted)
        _write_json(cdir / "slots.json", slots)
        inj_path = _write_json(cdir / "injected_4x3.json", injected)
        rb = verify_readback(
            inj_path, injected, expected_duration_us=extracted["duration_us"], old_ids=set(id_map)
        )
        _write_json(cdir / "readback.json", rb)
        cases_summary.append(
            {
                "case_id": case_name,
                "source_ref": ref,
                "source_type": "template_json",
                "window_us": list(win),
                "source_new_version": injected.get("new_version"),
                "slots": slots["counts"],
                "dependencies": extracted["dependencies"],
                "id_count": len(id_map),
                "readback_ok": rb["ok"],
                "readback_errors": rb["errors"],
                "validation_level": "structural_only",
                "application_verified": False,
                "files": ["extracted.json", "slots.json", "injected_4x3.json", "readback.json"],
            }
        )
        if rb["ok"]:
            injected_docs.append((case_name, injected))

    # Explicit unsafe rejection demo: a window containing an unresolved compound clip.
    for path, sha, doc in ordered:
        # Only compound drafts without an embedded `draft` need an external
        # subdraft, which is out of the read whitelist and must be rejected.
        unresolved = {
            m.get("id")
            for m in (doc.get("materials") or {}).get("drafts", [])
            if isinstance(m, dict) and not isinstance(m.get("draft"), dict)
        }
        if not unresolved:
            continue
        demo_recorded = False
        for t in doc.get("tracks", []):
            if demo_recorded:
                break
            for s in t.get("segments") or []:
                refs = set(s.get("extra_material_refs") or [])
                if s.get("material_id") not in unresolved and not (refs & unresolved):
                    continue
                tr = s.get("target_timerange") or {}
                st = int(tr.get("start", 0) or 0)
                du = int(tr.get("duration", 0) or 0)
                if du < 400_000:
                    continue
                win = (st + du // 4, st + du // 4 + min(400_000, du // 2))
                try:
                    extract_window(
                        doc, win, source_ref=_relative_source(doc, path), source_sha256=sha, strict=True
                    )
                except UnsafeSnippetError as exc:
                    if not any("unresolved_compound_subdraft" in r for r in exc.reasons):
                        continue
                    rejections.append(
                        {
                            "source_ref": _relative_source(doc, path),
                            "window_us": list(win),
                            "status": "explicitly_rejected",
                            "reason": exc.code,
                            "details": exc.reasons[:6],
                            "decryption_attempted": False,
                        }
                    )
                    demo_recorded = True
                    break
        if demo_recorded:
            break

    # Explicit unsafe rejection demo on a real template: a boundary window
    # whose pre-window keyframes make the held animation value ambiguous.
    if not any(r.get("reason") == "unsafe_boundary_clip" for r in rejections):
        for path, sha, doc in ordered:
            dur = doc.get("duration_us", doc.get("duration", 0))
            if not isinstance(dur, (int, float)):
                continue
            hit = None
            for st in range(500_000, int(dur) - 1_000_000, 1_000_000):
                win = (st, st + 1_000_000)
                try:
                    extract_window(
                        doc, win, source_ref=_relative_source(doc, path), source_sha256=sha, strict=True
                    )
                except UnsafeSnippetError as exc:
                    if any(
                        r
                        in (
                            "pre_window_keyframe_held_value_ambiguous",
                            "boundary_keyframe_handle_crossing",
                        )
                        for r in exc.reasons
                    ):
                        hit = (win, exc)
                        break
            if hit:
                win, exc = hit
                rejections.append(
                    {
                        "source_ref": _relative_source(doc, path),
                        "window_us": list(win),
                        "status": "explicitly_rejected",
                        "reason": exc.code,
                        "details": exc.reasons[:4],
                        "decryption_attempted": False,
                    }
                )
                break

    compat = batch_version_report(injected_docs, plaintext_templates, versions=versions)
    compat_dir = out_dir / "compat"
    for ver, res in compat["results"].items():
        _write_json(
            compat_dir / ("compat_%s.json" % ver),
            {
                "schema_version": SCHEMA_VERSION,
                "generated_at_utc": compat["generated_at_utc"],
                "version": ver,
                "validation_level": "structural_only",
                "application_verified": False,
                "has_observed_samples": res["has_observed_samples"],
                "checked": res["checked"],
                "status_counts": res["status_counts"],
                "cases": res["cases"],
                "observed_profile": compat["observed_profiles"].get(ver),
            },
        )

    report = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": _utc_now(),
        "roots": {"study": str(study_root), "presets": str(presets_root), "out": str(out_dir)},
        "validation_level": "structural_only",
        "application_verified": False,
        "validation_scope": {
            "structural_verification": "JSON 结构、ID 换新与依赖闭包、时间窗裁净与时长、槽位映射、版本字段分布（已离线执行）",
            "application_field_test": "剪映客户端导入/预览/渲染实测（未执行，application_verified=false）",
            "runtime_version_freshness": "后台只读实际运行时版本（Info.plist）与原件摘要，自动识别过期及批复测（离线审计）",
            "same_frame_comparison": "同帧比对须具备独立应用实测记录与应用实录视频来源（本流水线不生成此类证据）",
        },
        "runtime_app_version": read_runtime_app_version(),
        "inventory_counts": inv["counts"],
        "inventory_by_filename": inv["by_filename"],
        "preset_sample_count": len(inv.get("preset_samples", [])),
        "plaintext_template_count": len(plaintext_templates),
        "success_cases": cases_summary,
        "success_case_count": sum(1 for c in cases_summary if c["readback_ok"]),
        "rejections": rejections,
        "version_compatibility_summary": {
            ver: {"checked": res["checked"], "status_counts": res["status_counts"]}
            for ver, res in compat["results"].items()
        },
        "limitations": [
            "全部 draft_content.json 均为非明文密文，仅标 reference_only，未做任何解密尝试。",
            "跳过 subdraft/、备份与资源目录，复合片段若无内嵌 draft 则显式拒绝，未验证其内部时间线。",
            "外部字体/特效/蒙版缓存路径以占位符登记，需在真实剪映环境重新绑定资源。",
            "4:3 注入与版本兼容均为离线结构验证，未启动剪映或任何前台程序，未做导入/渲染应用实测。",
            "仅处理白名单内第三方工程根级三份目标 JSON 与现有 8 预设，不覆盖本人成片/草稿或敏感目录。",
        ],
    }
    _write_json(out_dir / "report.json", report)
    return report


def _parse_window(text):
    parts = [float(x) for x in text.split(",")]
    if len(parts) != 2:
        raise argparse.ArgumentTypeError("window must be START_S,END_S")
    return (int(round(parts[0] * 1_000_000)), int(round(parts[1] * 1_000_000)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    roots = default_roots()

    p_inv = sub.add_parser("inventory", help="deduplicated plaintext readability inventory")
    p_inv.add_argument("--study-root", default=str(roots["study"]))
    p_inv.add_argument("--presets-root", default=str(roots["presets"]))
    p_inv.add_argument("--out", default=None)

    p_ext = sub.add_parser("extract", help="extract one clamped time window")
    p_ext.add_argument("--source", required=True)
    p_ext.add_argument("--window", required=True, type=_parse_window, help="START_S,END_S")
    p_ext.add_argument("--out", required=True)

    p_inj = sub.add_parser("inject", help="extract + mine slots + inject 4:3 + readback")
    p_inj.add_argument("--source", required=True)
    p_inj.add_argument("--window", required=True, type=_parse_window)
    p_inj.add_argument("--out-dir", required=True)

    p_batch = sub.add_parser("batch", help="run full real-sample pipeline")
    p_batch.add_argument("--out", default=str(roots["out"]))
    p_batch.add_argument("--study-root", default=str(roots["study"]))
    p_batch.add_argument("--presets-root", default=str(roots["presets"]))
    p_batch.add_argument("--versions", default=None, help="comma-separated, e.g. 127.0.0,137.0.0")
    p_batch.add_argument("--max-template-cases", type=int, default=4)
    p_batch.add_argument("--max-preset-cases", type=int, default=3)

    p_reuse = sub.add_parser("reuse", help="inject plaintext snippet into existing 4:3 plate + target track")
    p_reuse.add_argument("--extracted", required=True, help="extracted.json from extract command")
    p_reuse.add_argument("--plate", required=True, help="existing 4:3 blank plate JSON")
    p_reuse.add_argument("--target-track", required=True, help="index, track type, or JSON selector/routing map")
    p_reuse.add_argument("--slots", default=None)
    p_reuse.add_argument("--out", required=True)

    p_stale = sub.add_parser("staleness", help="audit staleness by actual runtime version and source digest")
    p_stale.add_argument("--record", default=None)
    p_stale.add_argument("--trial-dir", default=None)
    p_stale.add_argument("--runtime-version", default=None)
    p_stale.add_argument("--source-digest", default=None)
    p_stale.add_argument("--out", default=None)

    args = parser.parse_args(argv)
    if args.command == "inventory":
        data = build_inventory(args.study_root, presets_root=args.presets_root)
        if args.out:
            _write_json(args.out, data)
        print(json.dumps(data["counts"], ensure_ascii=False))
        return 0
    if args.command == "extract":
        try:
            doc, sha = read_plaintext_json(args.source)
            ref = Path(args.source).name
            extracted = extract_window(
                doc,
                args.window,
                source_ref=ref,
                source_sha256=sha,
                source_type="preset_json" if doc.get("preset_id") else "template_json",
            )
        except UnsafeSnippetError as exc:
            print(
                json.dumps(
                    {"status": "rejected", "code": exc.code, "reasons": exc.reasons}, ensure_ascii=False
                ),
                file=sys.stderr,
            )
            return 2
        _write_json(args.out, extracted)
        print(
            json.dumps(
                {
                    "status": "ok",
                    "duration_us": extracted["duration_us"],
                    "dependencies": extracted["dependencies"],
                },
                ensure_ascii=False,
            )
        )
        return 0
    if args.command == "inject":
        try:
            doc, sha = read_plaintext_json(args.source)
            ref = Path(args.source).name
            extracted = extract_window(
                doc,
                args.window,
                source_ref=ref,
                source_sha256=sha,
                source_type="preset_json" if doc.get("preset_id") else "template_json",
            )
        except UnsafeSnippetError as exc:
            print(
                json.dumps(
                    {"status": "rejected", "code": exc.code, "reasons": exc.reasons}, ensure_ascii=False
                ),
                file=sys.stderr,
            )
            return 2
        slots = mine_slots(extracted)
        injected, id_map = inject_into_blank(extracted, slots)
        out_dir = Path(args.out_dir)
        inj_path = _write_json(out_dir / "injected_4x3.json", injected)
        rb = verify_readback(
            inj_path, injected, expected_duration_us=extracted["duration_us"], old_ids=set(id_map)
        )
        _write_json(out_dir / "extracted.json", extracted)
        _write_json(out_dir / "slots.json", slots)
        _write_json(out_dir / "readback.json", rb)
        print(
            json.dumps(
                {
                    "status": "ok" if rb["ok"] else "readback_failed",
                    "slots": slots["counts"],
                    "id_count": len(id_map),
                    "readback_errors": rb["errors"],
                },
                ensure_ascii=False,
            )
        )
        return 0 if rb["ok"] else 3
    if args.command == "batch":
        versions = [v.strip() for v in args.versions.split(",")] if args.versions else None
        report = run_pipeline(
            args.out,
            study_root=args.study_root,
            presets_root=args.presets_root,
            versions=versions,
            max_template_cases=args.max_template_cases,
            max_preset_cases=args.max_preset_cases,
        )
        print(
            json.dumps(
                {
                    "success_case_count": report["success_case_count"],
                    "inventory_counts": report["inventory_counts"],
                    "version_compatibility_summary": report["version_compatibility_summary"],
                    "validation_level": report["validation_level"],
                },
                ensure_ascii=False,
            )
        )
        return 0
    if args.command == "reuse":
        extracted, _ = read_plaintext_json(args.extracted)
        plate, _ = read_plaintext_json(args.plate)
        slots = None
        if args.slots:
            slots, _ = read_plaintext_json(args.slots)
        raw = args.target_track.strip()
        try:
            target = json.loads(raw)
        except ValueError:
            target = int(raw) if re.fullmatch(r"-?\d+", raw) else raw
        result = reuse_snippet_to_plate(
            extracted, plate, target, out_path=args.out, slots=slots
        )
        _write_json(
            Path(args.out).with_name(Path(args.out).stem + "_readback.json"), result["readback"]
        )
        print(
            json.dumps(
                {
                    "status": "ok" if result["readback"]["ok"] else "readback_failed",
                    "target_tracks": result["target_tracks"],
                    "validation_level": result["validation_level"],
                    "application_verified": result["application_verified"],
                    "readback_errors": result["readback"]["errors"],
                },
                ensure_ascii=False,
            )
        )
        return 0 if result["readback"]["ok"] else 3
    if args.command == "staleness":
        digests = None
        if args.trial_dir:
            out = audit_native_trial(
                args.trial_dir,
                runtime_version=args.runtime_version,
                source_digests={"*": args.source_digest} if args.source_digest else None,
            )
        elif args.record:
            record, _ = read_plaintext_json(args.record)
            out = check_staleness(
                record,
                runtime_version=args.runtime_version,
                current_source_sha256=args.source_digest,
            )
        else:
            parser.error("staleness requires --record or --trial-dir")
        if args.out:
            _write_json(args.out, out)
        print(
            json.dumps(
                {
                    "status": out.get("status"),
                    "status_counts": out.get("status_counts"),
                    "retest_required": out.get("retest_required"),
                    "retest_required_count": out.get("retest_required_count"),
                    "runtime_version": out.get("runtime_version")
                    or (out.get("runtime_info") or {}).get("runtime_version"),
                    "validation_level": out["validation_level"],
                    "application_verified": out["application_verified"],
                },
                ensure_ascii=False,
            )
        )
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
