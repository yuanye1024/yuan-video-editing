"""Read-only scanner for whitelisted reference inputs and Jianying project roots.

Produces a JSON manifest with deduplicated realpaths and conservative source
classification. It never modifies, moves, or deletes any input file, never
opens personal finished videos, and never guesses the provenance of ambiguous
items: those are collected in ``ambiguous`` for a human decision.

Python 3.9 compatible (no hashlib.file_digest, no zip(strict=...)).
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1

DEFAULT_WHITELIST_RELATIVE = (
    "低粉高赞对标作品拆解",
    "风格研究/TzFilm",
    "风格研究/废话老洪",
    "视觉素材库/evidence/flova-koda",
    "视觉素材库/evidence/opus55-ai-editing",
)

JIANYING_ROOT_FILES = frozenset(
    (
        "draft_content.json",
        "draft_meta_info.json",
        "draft_info.json",
        "template.json",
    )
)
MAX_METADATA_BYTES = 25 * 1024 * 1024

# Components that are only neutral containers of both reference and own media.
# They are skipped when checking hard-exclusion tokens so that system prefixes
# like "/private/var/folders" and "$HOME/YuanWork/..." do not exclude every
# default whitelist entry. The last neutral component anchors the scan suffix.
NEUTRAL_COMPONENTS = frozenset(
    (
        "private",
        "var",
        "folders",
        "users",
        ".t3",
        "projects",
        "yuanwork",
        "自媒体工作夹",
        "公共素材",
    )
)

SENSITIVE_DIRS = frozenset(
    (
        ".git",
        ".svn",
        ".hg",
        ".ssh",
        ".gnupg",
        ".keychain",
        "credentials",
        "secrets",
        "private",
        "隐私",
        "账号",
        "密码",
        "密钥",
        "私人",
        ".env",
        "node_modules",
        "__pycache__",
        ".trash",
        ".spotlight-v100",
        ".fseventsd",
        "system volume information",
        "$recycle.bin",
    )
)

SKIP_DIRS = frozenset(
    (
        "timelines",
        ".backup",
        "resources",
        "subdraft",
        "sub_draft",
        "subdrafts",
        "cache",
        "caches",
        ".cache",
        "缓存",
        "backup",
        "backups",
        "temp",
        "tmp",
        "log",
        "logs",
        "preview",
        "previews",
        "缩略图",
        "回收站",
    )
)

# Hard exclusions for own finished output / own episode identity. These are
# matched against every non-neutral realpath component and relative component.
HARD_EXCLUDE_TOKENS = (
    "发布",
    "导出",
    "成片",
    "已发布",
    "自有期次",
    "本人",
    "我的成片",
    "小袁",
    "方不方",
    "yuan",
    "published",
    "export",
    "final_cut",
    "finished_video",
    "own_video",
)
OWN_EPISODE_RE = re.compile(r"(?:^|[^a-z0-9])(?:t\d{3,}|t0xx)(?:[^a-z0-9]|$)", re.I)

# Strong output/deliverable markers: any candidate file with one of these is
# ambiguous because its source (reference vs own derivative) cannot be decided.
AMBIGUOUS_NAME_TOKENS = (
    "final",
    "output",
    "复刻",
    "自制",
    "recreate",
    "remake",
    "ours",
    "deliverables",
    "样片",
)
# Directory markers: only candidate media under these directories is ambiguous.
AMBIGUOUS_DIR_TOKENS = ("demo-v", "verification", "render")

SKIP_EXTENSIONS = frozenset(
    (
        ".zip",
        ".rar",
        ".7z",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".tgz",
        ".dmg",
        ".pkg",
        ".iso",
        ".pyc",
        ".pyo",
        ".tmp",
        ".bak",
        ".swp",
        ".lock",
        ".ds_store",
        ".localized",
    )
)

MEDIA_EXTENSIONS = frozenset(
    (
        ".mp4",
        ".mov",
        ".mkv",
        ".avi",
        ".webm",
        ".m4v",
        ".flv",
        ".wmv",
        ".mp3",
        ".wav",
        ".m4a",
        ".aac",
        ".flac",
        ".ogg",
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
        ".tif",
        ".tiff",
        ".bmp",
        ".heic",
    )
)
EVIDENCE_EXTENSIONS = frozenset((".json", ".jsonl", ".tsv", ".csv"))
DOCUMENT_EXTENSIONS = frozenset((".md", ".txt", ".html", ".htm", ".yaml", ".yml"))

SOURCE_CLASSES = frozenset(
    (
        "reference_media",
        "reference_evidence",
        "reference_document",
        "jianying_project_root",
        "jianying_metadata",
        "jianying_media",
    )
)


def default_reference_roots(home=None):
    """Return the prioritized default whitelist under $HOME/YuanWork."""
    base = Path(home).expanduser() if home else Path.home()
    public = base / "YuanWork" / "自媒体工作夹" / "公共素材"
    return [public / rel for rel in DEFAULT_WHITELIST_RELATIVE]


def _components_for_exclusion(realpath):
    """Lowercase realpath suffix after neutral container/system prefix."""
    parts = [part.lower() for part in Path(realpath).parts if part.lower() not in ("/", "")]
    start = 0
    for index in range(max(0, len(parts) - 1)):
        part = parts[index]
        if part in NEUTRAL_COMPONENTS or part.startswith("tmp"):
            start = index + 1
    return parts[start:]


def _is_ignored_filename(name):
    low = name.lower()
    return low.startswith("._") or Path(low).suffix in SKIP_EXTENSIONS


def exclusion_reason(realpath, rel_parts, extra_excludes=(), is_dir=False):
    """Return a reason code if a path is hard-excluded or must be skipped."""
    rel_parts = [str(p).lower() for p in rel_parts]
    all_parts = _components_for_exclusion(realpath)

    for part in all_parts:
        if part in SENSITIVE_DIRS:
            return "sensitive_dir"

    if "com.lveditor.draft" in all_parts and all_parts[all_parts.index("com.lveditor.draft") + 1 :][
        :1
    ] != ["vip拉片-30期-字幕大法"]:
        return "private_project"
    checked = rel_parts + all_parts
    for part in checked:
        if OWN_EPISODE_RE.search(part):
            return "own_episode"
        for token in HARD_EXCLUDE_TOKENS:
            if token in part:
                return "own_finished"

    if is_dir:
        for part in checked:
            if part in SKIP_DIRS:
                return "skip_dir"
    else:
        for part in rel_parts[:-1] + all_parts[:-1]:
            if part in SKIP_DIRS:
                return "skip_subdir"
        name = rel_parts[-1] if rel_parts else all_parts[-1]
        if name in SKIP_DIRS:
            return "skip_dir"
        if _is_ignored_filename(name):
            return "skip_extension"

    real_low = str(realpath).lower()
    rel_low = "/".join(rel_parts).lower()
    for pattern in extra_excludes:
        low = str(pattern).lower()
        if low and (low in real_low or low in rel_low):
            return "user_exclude"
    return None


def ambiguity_reasons(realpath, rel_parts, suffix=""):
    """Return reason codes when provenance cannot be decided for a candidate."""
    parts = [str(p).lower() for p in rel_parts]
    reasons = []
    for part in parts + _components_for_exclusion(realpath):
        for token in AMBIGUOUS_NAME_TOKENS:
            if token in part:
                key = "ambiguous_name:" + token
                if key not in reasons:
                    reasons.append(key)
    if suffix.lower() in MEDIA_EXTENSIONS:
        for part in parts[:-1]:
            for token in AMBIGUOUS_DIR_TOKENS:
                if token in part:
                    key = "ambiguous_dir:" + token
                    if key not in reasons:
                        reasons.append(key)
    reasons.sort()
    return reasons


def _within_roots(realpath, roots):
    for root in roots:
        try:
            if Path(realpath).is_relative_to(root):
                return True
        except AttributeError:  # pragma: no cover - Python < 3.9 fallback
            try:
                Path(realpath).relative_to(root)
                return True
            except ValueError:
                pass
    return False


class ManifestBuilder:
    """Collect deduplicated entries, ambiguous items, and exclusion counts."""

    def __init__(self, allowed_roots, extra_excludes=()):
        self.allowed_roots = [Path(p).resolve() for p in allowed_roots]
        self.extra_excludes = tuple(extra_excludes)
        self.entries = {}
        self.ambiguous = {}
        self.excluded_by_reason = {}
        self.duplicate_realpaths = 0

    def _count_excluded(self, reason):
        self.excluded_by_reason[reason] = self.excluded_by_reason.get(reason, 0) + 1

    def _relative_info(self, realpath, root):
        try:
            rel = Path(realpath).relative_to(Path(root).resolve())
        except ValueError:
            rel = Path(realpath)
        return str(root), rel.as_posix()

    def add_entry(
        self, realpath, source_class, root, kind="file", origin="whitelist", referenced_by=None
    ):
        real = str(Path(realpath).resolve())
        if real in self.entries or real in self.ambiguous:
            self.duplicate_realpaths += 1
            return False
        root_str, rel_str = self._relative_info(real, root)
        item = {
            "realpath": real,
            "source_class": source_class,
            "kind": kind,
            "root": root_str,
            "relative_path": rel_str,
            "origin": origin,
        }
        if referenced_by:
            item["referenced_by"] = referenced_by
        path = Path(real)
        if path.exists():
            try:
                item["size_bytes"] = path.stat().st_size
            except OSError:
                pass
        self.entries[real] = item
        return True

    def add_ambiguous(self, realpath, root, reasons, referenced_by=None):
        real = str(Path(realpath).resolve())
        if real in self.entries or real in self.ambiguous:
            return False
        root_str, rel_str = self._relative_info(real, root)
        item = {
            "realpath": real,
            "root": root_str,
            "relative_path": rel_str,
            "reasons": list(reasons),
        }
        if referenced_by:
            item["referenced_by"] = referenced_by
        self.ambiguous[real] = item
        return True

    def classify_file(self, candidate, root, origin="whitelist", referenced_by=None):
        """Evaluate one candidate file for exclusion, ambiguity, or classification."""
        real = str(Path(candidate).resolve())
        root_real = Path(root).resolve()
        rel_parts = (
            Path(real).relative_to(root_real).parts
            if _within_roots(real, [root_real])
            else Path(candidate).parts
        )
        reason = exclusion_reason(real, rel_parts, self.extra_excludes, is_dir=False)
        if reason:
            self._count_excluded(reason)
            return None
        if not _within_roots(real, self.allowed_roots):
            self.add_ambiguous(real, root, ["media_reference_outside_allowed_roots"], referenced_by)
            return None
        if not Path(real).is_file():
            self._count_excluded("missing_file")
            return None
        suffix = Path(real).suffix.lower()
        if not referenced_by and suffix not in (
            MEDIA_EXTENSIONS | EVIDENCE_EXTENSIONS | DOCUMENT_EXTENSIONS
        ):
            self._count_excluded("unsupported_extension")
            return None
        reasons = ambiguity_reasons(real, rel_parts, suffix)
        if reasons:
            self.add_ambiguous(real, root, reasons, referenced_by)
            return None
        if referenced_by:
            source_class = "jianying_media"
        elif suffix in MEDIA_EXTENSIONS:
            source_class = "reference_media"
        elif suffix in EVIDENCE_EXTENSIONS:
            source_class = "reference_evidence"
        elif suffix in DOCUMENT_EXTENSIONS:
            source_class = "reference_document"
        else:
            self._count_excluded("unsupported_extension")
            return None
        return self.add_entry(real, source_class, root, origin=origin, referenced_by=referenced_by)

    def register_jianying_project(self, project_dir, root, origin):
        """Register only root-level metadata and explicitly referenced media."""
        directory = Path(project_dir).resolve()
        root_real = Path(root).resolve()
        rel_parts = directory.relative_to(root_real).parts
        reason = exclusion_reason(str(directory), rel_parts, self.extra_excludes, is_dir=True)
        if reason:
            self._count_excluded(reason)
            return
        if not _within_roots(str(directory), self.allowed_roots):
            self._count_excluded("project_outside_allowed_roots")
            return
        self.add_entry(str(directory), "jianying_project_root", root, kind="directory", origin=origin)

        try:
            names = sorted(os.listdir(str(directory)))
        except OSError:
            return
        meta_names = [
            name
            for name in names
            if name.lower() in JIANYING_ROOT_FILES and not (directory / name).is_symlink()
        ]
        for name in meta_names:
            path = directory / name
            if path.is_file():
                self.add_entry(str(path), "jianying_metadata", root, origin=origin)

        for name in meta_names:
            path = directory / name
            try:
                if path.stat().st_size > MAX_METADATA_BYTES:
                    self._count_excluded("metadata_too_large")
                    continue
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                self._count_excluded("metadata_unreadable")
                continue
            if isinstance(payload, dict):
                for ref in _referenced_media_paths(payload, directory, name):
                    self.classify_file(ref, root, origin="jianying_reference", referenced_by=name)

    def build(self, reference_roots, draft_roots, excludes, max_depth):
        scan_roots = []
        for label, roots in (("reference", reference_roots), ("draft", draft_roots)):
            for raw in roots:
                path = Path(raw).expanduser()
                if not path.exists() or not path.is_dir():
                    self._count_excluded("missing_root")
                    continue
                real = path.resolve()
                if real not in [item[0] for item in scan_roots]:
                    scan_roots.append((real, label))
        self.allowed_roots = [item[0] for item in scan_roots]

        for root, label in scan_roots:
            reason = exclusion_reason(str(root), (), self.extra_excludes, is_dir=True)
            if reason:
                self._count_excluded("root_" + reason)
                continue
            self._walk(root, label, max_depth)

        entries = [self.entries[key] for key in sorted(self.entries)]
        ambiguous = [self.ambiguous[key] for key in sorted(self.ambiguous)]
        counts = {}
        for item in entries:
            cls = item["source_class"]
            counts[cls] = counts.get(cls, 0) + 1
        return {
            "schema_version": SCHEMA_VERSION,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "read_only": True,
            "source_class_counts": counts,
            "excluded_count": sum(self.excluded_by_reason.values()),
            "excluded_by_reason": dict(sorted(self.excluded_by_reason.items())),
            "duplicate_realpaths": self.duplicate_realpaths,
            "total_entries": len(entries),
            "roots": {
                "reference_roots": [str(p.expanduser().resolve()) for p in reference_roots],
                "draft_roots": [str(p.expanduser().resolve()) for p in draft_roots],
                "excludes": list(excludes),
            },
            "entries": entries,
            "ambiguous": ambiguous,
        }

    def _walk(self, root, label, max_depth):
        for dirpath, dirnames, filenames in os.walk(str(root), topdown=True, followlinks=False):
            current = Path(dirpath).resolve()
            depth = len(current.relative_to(root).parts)
            kept = []
            for name in sorted(dirnames):
                child = current / name
                rel_parts = child.relative_to(root).parts
                reason = exclusion_reason(str(child), rel_parts, self.extra_excludes, is_dir=True)
                if reason:
                    self._count_excluded(reason)
                elif depth + 1 > max_depth:
                    self._count_excluded("max_depth")
                else:
                    kept.append(name)
            dirnames[:] = kept

            root_meta = [
                name
                for name in sorted(filenames)
                if name.lower() in JIANYING_ROOT_FILES and not (current / name).is_symlink()
            ]
            if root_meta:
                self.register_jianying_project(current, root, label)
                dirnames[:] = []  # never descend into Resources / subdraft
                continue

            if label == "draft":
                continue
            for name in sorted(filenames):
                self.classify_file(current / name, root, origin=label)


def _referenced_media_paths(payload, directory, meta_name):
    """Yield explicitly referenced media paths from root-level Jianying metadata."""
    candidates = []
    materials = payload.get("materials")
    if isinstance(materials, dict):
        for kind in ("videos", "audios", "images"):
            items = materials.get(kind)
            if isinstance(items, list):
                for item in items:
                    if (
                        isinstance(item, dict)
                        and isinstance(item.get("path"), str)
                        and item["path"].strip()
                    ):
                        candidates.append(item["path"].strip())
    if meta_name.lower() == "draft_meta_info.json":
        cover = payload.get("draft_cover")
        if isinstance(cover, str) and cover.strip():
            candidates.append(cover.strip())
    for raw in candidates:
        path = Path(raw).expanduser()
        yield path if path.is_absolute() else (directory / path)


def scan(reference_roots=None, draft_roots=(), excludes=(), max_depth=8):
    """Build a manifest from explicit roots; returns a plain JSON-ready dict."""
    roots = default_reference_roots() if reference_roots is None else reference_roots
    refs = [Path(p).expanduser() for p in roots]
    drafts = [Path(p).expanduser() for p in draft_roots]
    builder = ManifestBuilder([], excludes)
    return builder.build(refs, drafts, excludes, max_depth)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Read-only manifest of whitelisted reference inputs and Jianying root metadata"
    )
    parser.add_argument(
        "--reference-root",
        action="append",
        default=None,
        help="Whitelist root (repeatable; replaces the default whitelist when given)",
    )
    parser.add_argument(
        "--draft-root",
        action="append",
        default=[],
        help="Additional root to search for Jianying project roots (repeatable)",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Extra case-insensitive exclusion substring (repeatable)",
    )
    parser.add_argument("--output", type=Path, help="Write manifest JSON here instead of stdout")
    parser.add_argument(
        "--max-depth", type=int, default=8, help="Maximum directory depth per root (default: 8)"
    )
    args = parser.parse_args(argv)
    try:
        manifest = scan(args.reference_root, args.draft_root, args.exclude, args.max_depth)
        text = json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False)
        if args.output:
            output = Path(args.output).expanduser()
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
    except (OSError, ValueError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
