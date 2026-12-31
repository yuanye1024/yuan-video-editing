"""Regression tests for the read-only reference scanner and card lifecycle ledger."""

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from scripts import library_lifecycle, scan_reference_inputs

REPO = Path(__file__).resolve().parents[1]
MANIFEST_SCHEMA = REPO / "schemas" / "scan_manifest.schema.json"
LIFECYCLE_SCHEMA = REPO / "schemas" / "library_lifecycle.schema.json"


def _validate(schema, data, root_schema=None):
    """Minimal draft-07 validator covering the constructs used by our schemas."""
    root_schema = root_schema or schema
    if "$ref" in schema:
        ref = schema["$ref"]
        assert ref.startswith("#/definitions/")
        node = root_schema
        for key in ref[2:].split("/"):
            node = node[key]
        return _validate(node, data, root_schema)
    if "oneOf" in schema:
        hits = sum(1 for branch in schema["oneOf"] if _validate(branch, data, root_schema))
        return hits == 1
    types = schema.get("type")
    if types is not None:
        allowed = [types] if isinstance(types, str) else types
        py_types = {
            "object": dict,
            "array": list,
            "string": str,
            "integer": int,
            "boolean": bool,
            "null": type(None),
        }
        if not any(isinstance(data, py_types[t]) for t in allowed):
            return False
        if "integer" in allowed and isinstance(data, bool):
            return False
    if "const" in schema and data != schema["const"]:
        return False
    if "enum" in schema and data not in schema["enum"]:
        return False
    if isinstance(data, str) and "minLength" in schema and len(data) < schema["minLength"]:
        return False
    if isinstance(data, int) and not isinstance(data, bool) and "minimum" in schema:
        if data < schema["minimum"]:
            return False
    if isinstance(data, dict):
        for key in schema.get("required", []):
            if key not in data:
                return False
        props = schema.get("properties", {})
        patterns = schema.get("patternProperties", {})
        for key, value in data.items():
            if key in props:
                if not _validate(props[key], value, root_schema):
                    return False
            elif any(_validate(sub, value, root_schema) for sub in patterns.values()):
                continue
            elif schema.get("additionalProperties") is False:
                return False
            elif isinstance(schema.get("additionalProperties"), dict):
                if not _validate(schema["additionalProperties"], value, root_schema):
                    return False
    if isinstance(data, list) and "items" in schema:
        if len(data) < schema.get("minItems", 0):
            return False
        return all(_validate(schema["items"], item, root_schema) for item in data)
    return True


def _touch(path, text="data"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ScanManifestTests(unittest.TestCase):
    def test_default_whitelist_prioritizes_five_roots(self):
        roots = scan_reference_inputs.default_reference_roots(home=Path("/fake/home"))
        tails = [p.relative_to("/fake/home/YuanWork/自媒体工作夹/公共素材").as_posix() for p in roots]
        self.assertEqual(
            tails,
            [
                "低粉高赞对标作品拆解",
                "风格研究/TzFilm",
                "风格研究/废话老洪",
                "视觉素材库/evidence/flova-koda",
                "视觉素材库/evidence/opus55-ai-editing",
            ],
        )

    def test_whitelist_classifies_and_dedupes_by_realpath_without_writing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "公共素材" / "低粉高赞对标作品拆解"
            clip = _touch(root / "reference.mp4", "video")
            _touch(root / "frames" / "sheet.jpg", "image")
            _touch(root / "source.json", "{}")
            _touch(root / "analysis" / "review.tsv", "a\tb")
            _touch(root / "AGENT.md", "notes")
            link = root / "alias.mp4"
            link.symlink_to(clip)
            before = {p: _sha(p) for p in root.rglob("*") if p.is_file()}

            manifest = scan_reference_inputs.scan([root])
            self.assertTrue(_validate(json.loads(MANIFEST_SCHEMA.read_text()), manifest))
            self.assertTrue(manifest["read_only"])
            realpaths = [entry["realpath"] for entry in manifest["entries"]]
            self.assertEqual(len(realpaths), len(set(realpaths)))
            self.assertEqual(manifest["duplicate_realpaths"], 1)
            self.assertEqual(manifest["source_class_counts"]["reference_media"], 2)
            self.assertEqual(manifest["source_class_counts"]["reference_evidence"], 2)
            self.assertEqual(manifest["source_class_counts"]["reference_document"], 1)
            self.assertEqual({p: _sha(p) for p in root.rglob("*") if p.is_file()}, before)

    def test_hard_excludes_own_finished_paths_skip_dirs_and_archives(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "公共素材" / "风格研究" / "TzFilm"
            _touch(root / "reference.mp4")
            _touch(root / "T072-口播成片.mp4")
            _touch(root / "发布" / "weekly.mp4")
            _touch(root / "导出" / "weekly.mp4")
            _touch(root / "成片" / "weekly.mp4")
            _touch(root / "小袁方不方-片尾.mp4")
            _touch(root / "my_yuan_video.mp4")
            _touch(root / ".ssh" / "id_rsa")
            _touch(root / "bundle.zip")
            _touch(root / "Resources" / "clip.mp4")
            _touch(root / "cache" / "clip.mp4")
            _touch(root / "subdraft" / "draft_content.json")
            _touch(root / "skipme" / "private_note.mp4")

            manifest = scan_reference_inputs.scan([root], excludes=["skipme"])
            self.assertEqual([e["relative_path"] for e in manifest["entries"]], ["reference.mp4"])
            self.assertEqual(manifest["ambiguous"], [])
            reasons = manifest["excluded_by_reason"]
            self.assertEqual(reasons.get("own_episode"), 1)
            self.assertGreaterEqual(reasons.get("own_finished", 0), 5)
            self.assertEqual(reasons.get("sensitive_dir"), 1)
            self.assertEqual(reasons.get("skip_extension"), 1)
            self.assertEqual(reasons.get("user_exclude"), 1)
            self.assertGreaterEqual(manifest["excluded_count"], 10)
            self.assertEqual(manifest["excluded_count"], sum(reasons.values()))

    def test_ambiguous_items_are_listed_without_source_class(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "公共素材" / "风格研究" / "废话老洪"
            _touch(root / "reference.mp4")
            _touch(root / "demo-v2" / "final.mp4")
            _touch(root / "复刻参考.mp4")

            manifest = scan_reference_inputs.scan([root])
            self.assertTrue(_validate(json.loads(MANIFEST_SCHEMA.read_text()), manifest))
            self.assertEqual([e["relative_path"] for e in manifest["entries"]], ["reference.mp4"])
            rels = {item["relative_path"] for item in manifest["ambiguous"]}
            self.assertEqual(rels, {"demo-v2/final.mp4", "复刻参考.mp4"})
            for item in manifest["ambiguous"]:
                self.assertNotIn("source_class", item)
                self.assertTrue(item["reasons"])

    def test_jianying_root_registers_only_root_metadata_and_named_media(self):
        with tempfile.TemporaryDirectory() as td:
            draft_root = Path(td) / "draft_space"
            project = draft_root / "JianyingProject" / "参考工程"
            outside = _touch(Path(td) / "outside" / "clip.mp4", "video")
            approved = _touch(draft_root / "approved" / "clip.mp4", "video")
            resource = _touch(project / "Resources" / "inside.mp4", "video")
            _touch(project / "subdraft" / "draft_content.json", "{}")
            _touch(project / "cache" / "cached.mp4")
            _touch(
                project / "draft_content.json",
                json.dumps(
                    {
                        "materials": {
                            "videos": [
                                {"path": str(approved)},
                                {"path": str(resource)},
                                {"path": str(outside)},
                            ],
                            "texts": [{"path": str(approved)}],
                        }
                    }
                ),
            )
            _touch(project / "draft_meta_info.json", json.dumps({"draft_cover": str(approved)}))
            _touch(project / "draft_info.json", "{}")

            manifest = scan_reference_inputs.scan([], draft_roots=[draft_root])
            self.assertTrue(_validate(json.loads(MANIFEST_SCHEMA.read_text()), manifest))
            by_class = manifest["source_class_counts"]
            self.assertEqual(by_class["jianying_project_root"], 1)
            self.assertEqual(by_class["jianying_metadata"], 3)
            self.assertEqual(by_class["jianying_media"], 1)
            media = [e for e in manifest["entries"] if e["source_class"] == "jianying_media"]
            self.assertEqual(Path(media[0]["realpath"]), approved.resolve())
            self.assertEqual(media[0]["referenced_by"], "draft_content.json")
            all_paths = [e["realpath"] for e in manifest["entries"]] + [
                a["realpath"] for a in manifest["ambiguous"]
            ]
            self.assertNotIn(str(resource.resolve()), all_paths)
            self.assertNotIn(str((project / "subdraft" / "draft_content.json").resolve()), all_paths)
            self.assertIn(str(outside.resolve()), [a["realpath"] for a in manifest["ambiguous"]])
            self.assertIn(
                "media_reference_outside_allowed_roots",
                [a for a in manifest["ambiguous"] if a["realpath"] == str(outside.resolve())][0][
                    "reasons"
                ],
            )

    def test_cli_writes_manifest_with_output_and_exclude(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "公共素材" / "opus55-ai-editing"
            _touch(root / "keep.jpg")
            _touch(root / "drop.mp4")
            out = Path(td) / "out" / "manifest.json"
            code = scan_reference_inputs.main(
                [
                    "--reference-root",
                    str(root),
                    "--exclude",
                    "drop.mp4",
                    "--output",
                    str(out),
                ]
            )
            self.assertEqual(code, 0)
            manifest = json.loads(out.read_text())
            self.assertEqual([e["relative_path"] for e in manifest["entries"]], ["keep.jpg"])
            self.assertGreater(manifest["excluded_count"], 0)


class LibraryLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.schema = json.loads(LIFECYCLE_SCHEMA.read_text())

    def test_only_explicit_use_episode_evidence_counts(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "ledger.json"
            events = [
                {"use": False, "card": "K1", "episode": "T070", "evidence": "not-final"},
                {"use": True, "card": "K1", "episode": "T070", "evidence": ""},
                {"use": True, "card": "K1", "episode": "", "evidence": "draft.json"},
                {"card": "K1", "episode": "T070", "evidence": "missing-use-flag"},
            ]
            report = library_lifecycle.record(ledger, events)
            self.assertTrue(_validate(self.schema, report))
            self.assertEqual(report["events_applied"], 0)
            self.assertEqual(report["ignored_events"], 4)
            self.assertEqual(report["cards"], {})

            report = library_lifecycle.record(
                ledger,
                [{"use": True, "card": "K1", "episode": "T070", "evidence": "final-cut-shot.json"}],
            )
            self.assertTrue(_validate(self.schema, report))
            self.assertEqual(report["events_applied"], 1)
            card = report["cards"]["K1"]
            self.assertEqual(card["status"], "active")
            self.assertEqual(card["unused_consecutive_episodes"], 0)
            saved = json.loads(ledger.read_text())
            self.assertTrue(_validate(self.schema, saved))

    def test_seven_distinct_unused_episodes_turn_cold_and_keep_record(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "ledger.json"
            order = ["T070", "T071", "T072", "T073", "T074", "T075", "T076", "T077"]
            library_lifecycle.record(
                ledger,
                [{"use": True, "card": "K1", "episode": "T070", "evidence": "final-T070"}],
                order,
            )
            report = library_lifecycle.status(ledger, order)
            self.assertTrue(_validate(self.schema, report))
            self.assertEqual(report["cards"]["K1"]["unused_consecutive_episodes"], 7)
            self.assertEqual(report["cards"]["K1"]["status"], "cold")
            self.assertEqual(report["files_deleted"], 0)
            self.assertFalse(report["scanned_own_videos"])
            self.assertTrue(ledger.exists())
            saved = json.loads(ledger.read_text())
            self.assertIn("K1", saved["cards"])
            self.assertEqual(saved["cards"]["K1"]["status"], "cold")

    def test_duplicate_same_episode_does_not_increase_gap(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "ledger.json"
            order = ["T070", "T071", "T072", "T073", "T074", "T075", "T076", "T077"]
            library_lifecycle.record(
                ledger,
                [
                    {"use": True, "card": "K1", "episode": "T070", "evidence": "evidence-A"},
                    {"use": True, "card": "K1", "episode": "T070", "evidence": "evidence-B"},
                ],
                order,
            )
            report = library_lifecycle.status(ledger, order)
            self.assertEqual(report["cards"]["K1"]["unused_consecutive_episodes"], 7)
            self.assertEqual(len(report["cards"]["K1"]["uses"]), 2)

    def test_use_after_cold_returns_to_active(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "ledger.json"
            order = ["T070", "T071", "T072", "T073", "T074", "T075", "T076", "T077"]
            library_lifecycle.record(
                ledger,
                [{"use": True, "card": "K1", "episode": "T070", "evidence": "final-T070"}],
                order,
            )
            self.assertEqual(library_lifecycle.status(ledger, order)["cards"]["K1"]["status"], "cold")
            report = library_lifecycle.record(
                ledger,
                [{"use": True, "card": "K1", "episode": "T077", "evidence": "final-T077"}],
                order,
            )
            self.assertEqual(report["cards"]["K1"]["status"], "active")
            self.assertEqual(report["cards"]["K1"]["unused_consecutive_episodes"], 0)
            self.assertEqual(report["cards"]["K1"]["last_used_episode"], "T077")

    def test_cli_record_and_status_with_episode_order_files(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "ledger.json"
            order = Path(td) / "episodes.txt"
            _touch(order, "\n".join("T0%d" % n for n in range(70, 78)) + "\n")
            out = io.StringIO()
            with redirect_stdout(out):
                code = library_lifecycle.main(
                    [
                        "--ledger",
                        str(ledger),
                        "--record",
                        "--use",
                        "--card",
                        "K1",
                        "--episode",
                        "T070",
                        "--evidence",
                        "nonexistent-evidence-path-is-not-opened.json",
                        "--episode-order",
                        str(order),
                    ]
                )
            self.assertEqual(code, 0)
            recorded = json.loads(out.getvalue())
            self.assertEqual(recorded["cards"]["K1"]["status"], "cold")

            out = io.StringIO()
            with redirect_stdout(out):
                code = library_lifecycle.main(["--ledger", str(ledger), "--status"])
            self.assertEqual(code, 0)
            reported = json.loads(out.getvalue())
            self.assertEqual(reported["cards"]["K1"]["status"], "cold")
            self.assertTrue(_validate(self.schema, reported))

            order_json = Path(td) / "episodes.json"
            _touch(order_json, json.dumps(["T070", "T071"]))
            self.assertEqual(library_lifecycle.parse_episode_order(str(order_json)), ["T070", "T071"])
            self.assertEqual(library_lifecycle.parse_episode_order("T070,T071,T070"), ["T070", "T071"])

    def test_status_does_not_create_ledger_and_never_scans_own_videos(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "missing.json"
            _touch(Path(td) / "T072" / "成片" / "小袁成片.mp4", "own video")
            report = library_lifecycle.status(ledger, ["T070", "T071"])
            self.assertFalse(ledger.exists())
            self.assertEqual(report["cards"], {})
            self.assertFalse(report["scanned_own_videos"])
            self.assertEqual(report["files_deleted"], 0)

    def test_incomplete_single_use_cli_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "ledger.json"
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                with self.assertRaises(SystemExit) as ctx:
                    library_lifecycle.main(
                        [
                            "--ledger",
                            str(ledger),
                            "--record",
                            "--card",
                            "K1",
                            "--episode",
                            "T070",
                        ]
                    )
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn("--use --episode --evidence", err.getvalue())
            self.assertFalse(ledger.exists())


if __name__ == "__main__":
    unittest.main()
