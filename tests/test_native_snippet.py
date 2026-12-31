"""Regression tests for scripts/native_snippet.py (offline structural validation)."""

import copy
import inspect
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import native_snippet as ns  # noqa: E402


def _uuid(n):
    return "00000000-0000-4000-8000-%012d" % n


def _constant_uuid(n):
    return "aaaaaaaa-aaaa-5aaa-8aaa-%012d" % n


def _seg(seg_id, material_id, start, duration, refs=None, keyframes=None, source_duration=None):
    out = {
        "id": seg_id,
        "material_id": material_id,
        "target_timerange": {"start": start, "duration": duration},
        "source_timerange": {"start": 0, "duration": source_duration or duration},
        "render_timerange": {},
        "extra_material_refs": refs or [],
    }
    if keyframes:
        out["common_keyframes"] = keyframes
    return out


def _kf_group(group_id, offsets, graph_id, material_id="", ctrl_x=0, uid_base=900):
    return {
        "id": group_id,
        "material_id": material_id,
        "keyframe_list": [
            {
                "id": _uuid(uid_base + i),
                "time_offset": off,
                "graphID": graph_id,
                "values": [1.0],
                "left_control": {"x": ctrl_x, "y": 0},
                "right_control": {"x": ctrl_x, "y": 0},
            }
            for i, off in enumerate(offsets)
        ],
    }


def _make_template(embedded_compound=True):
    """Build a synthetic but structurally realistic plaintext template."""
    mask_id = _uuid(50)
    drafts = [
        {
            "id": _uuid(60),
            "combination_id": _uuid(61),
            "type": "combination",
            "draft_file_path": "subdraft/%s/draft_content.json" % _uuid(62),
        }
    ]
    if embedded_compound:
        drafts[0]["draft"] = {
            "canvas_config": {"height": 1920, "width": 1080},
            "duration": 400_000,
            "tracks": [
                {
                    "type": "text",
                    "segments": [_seg(_uuid(70), _uuid(71), 0, 400_000)],
                }
            ],
            "materials": {
                "texts": [
                    {
                        "id": _uuid(71),
                        "type": "text",
                        "content": json.dumps({"text": "复合片段文字"}, ensure_ascii=False),
                    }
                ]
            },
        }
    return {
        "id": _uuid(999),
        "version": 360000,
        "new_version": "137.0.0",
        "color_space": "",
        "duration": 4_000_000,
        "canvas_config": {"height": 1920, "width": 1080},
        "render_index_track_mode_on": True,
        "config": {},
        "keyframes": {},
        "platform": {},
        "last_modified_platform": {},
        "uneven_animation_template_info": {},
        "is_minimal_draft": True,
        "update_time": 1,
        "extra_info": {},
        "path": "",
        "keyframe_graph_list": [
            {"id": _uuid(80), "resource_name": "缓出"},
            {"id": _uuid(81), "resource_name": "缓入"},
        ],
        "tracks": [
            {
                "id": _uuid(1),
                "type": "video",
                "segments": [
                    _seg(
                        _uuid(10),
                        _uuid(100),
                        0,
                        1_500_000,
                        refs=[mask_id, _uuid(55), _uuid(201)],
                        keyframes=[
                            _kf_group(
                                _uuid(90),
                                [200_000, 1_200_000],
                                _uuid(80),
                                material_id=_constant_uuid(1),
                                uid_base=900,
                            )
                        ],
                    ),
                    _seg(
                        _uuid(11),
                        _uuid(101),
                        1_000_000,
                        2_000_000,
                        refs=[mask_id, _uuid(60)],
                        keyframes=[
                            _kf_group(_uuid(91), [0, 500_000, 1_500_000], _uuid(81), uid_base=910)
                        ],
                    ),
                    _seg(_uuid(12), _uuid(102), 3_500_000, 500_000, refs=[_uuid(55)]),
                ],
            },
            {
                "id": _uuid(2),
                "type": "text",
                "segments": [_seg(_uuid(13), _uuid(200), 0, 2_000_000)],
            },
        ],
        "materials": {
            "videos": [
                {
                    "id": _uuid(100),
                    "type": "video",
                    "path": "",
                    "material_name": "底片1",
                    "width": 1080,
                    "height": 1920,
                },
                {
                    "id": _uuid(101),
                    "type": "video",
                    "path": "",
                    "material_name": "底片2",
                    "width": 1080,
                    "height": 1920,
                },
                {
                    "id": _uuid(102),
                    "type": "video",
                    "path": "",
                    "material_name": "底片3",
                    "width": 1080,
                    "height": 1920,
                },
            ],
            "texts": [
                {
                    "id": _uuid(200),
                    "type": "text",
                    "font_path": "C:/Users/author/AppData/Local/Fonts/demo.ttf",
                    "content": json.dumps({"text": "可替换主标题"}, ensure_ascii=False),
                }
            ],
            "images": [
                {
                    "id": _uuid(201),
                    "type": "image",
                    "path": "/Users/author/Library/Caches/image.png",
                    "material_name": "贴图",
                }
            ],
            "common_mask": [
                {
                    "id": mask_id,
                    "type": "mask",
                    "name": "矩形",
                    "constant_material_id": _constant_uuid(1),
                    "resource_id": "7356934318301647410",
                    "path": "C:/Users/author/AppData/Local/JianyingPro/Cache/mask",
                }
            ],
            "speeds": [{"id": _uuid(55), "type": "speed"}],
            "drafts": drafts,
        },
    }


def _touch(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class NativeSnippetTests(unittest.TestCase):
    def test_no_hardcoded_username(self):
        source = inspect.getsource(ns)
        self.assertNotIn("/Users/a", source)
        roots = ns.default_roots(home=Path("/fake/home"))
        self.assertEqual(roots["study"], Path("/fake/home/YuanWork/自媒体工作夹/公共素材/风格研究"))
        self.assertTrue(str(roots["out"]).endswith("workshop/native-trial"))

    def test_discover_targets_filters_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            study = Path(tmp) / "风格研究"
            proj = study / "小鼎博主拆解" / "demo"
            doc = _make_template()
            _touch(proj / "template.json", doc)
            (proj / "draft_content.json").write_bytes(b"ciphertext-not-decrypted")
            (proj / "draft_meta_info.json").write_text("{}", encoding="utf-8")
            _touch(proj / "subdraft" / "draft_content.json", doc)
            _touch(proj / ".backup" / "template.json", doc)
            _touch(proj / "Resources" / "draft_info.json", doc)
            _touch(study / "小鼎博主拆解" / "成片展示" / "draft_content.json", doc)
            found = ns.discover_targets(study)
            rels = sorted(x["relative_path"] for x in found)
            self.assertEqual(
                rels,
                [
                    "小鼎博主拆解/demo/draft_content.json",
                    "小鼎博主拆解/demo/template.json",
                ],
            )

    def test_inventory_dedup_and_plaintext_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            study = Path(tmp) / "风格研究"
            doc = _make_template()
            for name in ("p1", "p2"):
                proj = study / "小鼎博主拆解" / name
                _touch(proj / "template.json", doc)
                (proj / "draft_meta_info.json").write_text("{}", encoding="utf-8")
                (proj / "draft_content.json").write_bytes(b"ENCRYPTED_BLOB_" + name.encode())
            inv = ns.build_inventory(study)
            self.assertEqual(inv["counts"]["discovered_files"], 4)
            self.assertEqual(inv["counts"]["unique_contents"], 3)
            self.assertEqual(inv["counts"]["plaintext_unique"], 1)
            self.assertEqual(inv["counts"]["reference_only_unique"], 2)
            self.assertEqual(inv["counts"]["duplicate_files"], 1)
            self.assertAlmostEqual(inv["counts"]["plaintext_readable_rate_unique"], 1 / 3, places=3)
            self.assertEqual(inv["by_filename"]["template.json"]["plaintext_unique"], 1)
            self.assertEqual(inv["by_filename"]["draft_content.json"]["plaintext_unique"], 0)
            for row in inv["unique_contents"]:
                if row["status"] == "reference_only":
                    self.assertNotIn("ENCRYPTED_BLOB", json.dumps(row))

    def test_extract_window_clamps_and_keeps_dependencies(self):
        doc = _make_template()
        ex = ns.extract_window(
            doc, (500_000, 2_000_000), source_ref="demo", source_sha256="abc", strict=True
        )
        self.assertEqual(ex["duration_us"], 1_500_000)
        segs = [s for t in ex["tracks"] for s in t["segments"]]
        self.assertEqual(len(segs), 3)
        self.assertEqual(segs[0]["target_timerange"], {"start": 0, "duration": 1_000_000})
        self.assertEqual(segs[0]["source_timerange"], {"start": 500_000, "duration": 1_000_000})
        self.assertEqual(segs[1]["target_timerange"], {"start": 500_000, "duration": 1_000_000})
        self.assertEqual(segs[2]["target_timerange"], {"start": 0, "duration": 1_500_000})
        kfs = [
            k["time_offset"]
            for k in segs[0]["common_keyframes"][0]["keyframe_list"]
            if "time_offset" in k
        ]
        self.assertEqual(kfs, [700_000])
        self.assertEqual(
            [
                k["time_offset"]
                for k in segs[1]["common_keyframes"][0]["keyframe_list"]
                if "time_offset" in k
            ],
            [0, 500_000],
        )
        self.assertIn("common_mask", ex["materials"])
        self.assertIn("drafts", ex["materials"])
        self.assertEqual(ex["dependencies"]["compound_clips"], 1)
        self.assertEqual(ex["dependencies"]["embedded_compound_ids"], [_uuid(60)])
        self.assertEqual(ex["dependencies"]["keyframe_groups"], 2)
        # Personal absolute paths must never survive into extracted output.
        self.assertNotIn("C:/Users/author", json.dumps(ex, ensure_ascii=False))
        self.assertTrue(ex["external_resources"])

    def test_extract_rejects_unsafe_cases(self):
        doc = _make_template()
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.extract_window(doc, (0, 5_000_000), strict=True)
        self.assertEqual(ctx.exception.code, "window_out_of_range")
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.extract_window(doc, (3_100_000, 3_400_000), strict=True)
        self.assertEqual(ctx.exception.code, "empty_window")

        dangling = copy.deepcopy(doc)
        dangling["tracks"][0]["segments"][0]["extra_material_refs"].append(_uuid(999))
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.extract_window(dangling, (0, 1_000_000), strict=True)
        self.assertTrue(any("dangling_material_ref" in r for r in ctx.exception.reasons))

        missing_graph = copy.deepcopy(doc)
        del missing_graph["keyframe_graph_list"][0]
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.extract_window(missing_graph, (0, 1_000_000), strict=True)
        self.assertTrue(any("missing_keyframe_graph" in r for r in ctx.exception.reasons))

        unresolved = _make_template(embedded_compound=False)
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.extract_window(unresolved, (1_500_000, 2_500_000), strict=True)
        self.assertTrue(any("unresolved_compound_subdraft" in r for r in ctx.exception.reasons))

        crossing = copy.deepcopy(doc)
        kf = crossing["tracks"][0]["segments"][0]["common_keyframes"][0]["keyframe_list"]
        # Keyframe at 1_200_000 lies after the cut, but its Bezier handle
        # reaches back into the kept [500_000, 1_000_000] span.
        kf[1]["left_control"]["x"] = -400_000
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.extract_window(crossing, (500_000, 1_000_000), strict=True)
        self.assertIn("boundary_keyframe_handle_crossing", ctx.exception.reasons)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "draft_content.json"
            p.write_bytes(b"ciphertext-do-not-decrypt")
            with self.assertRaises(ns.PlaintextRequiredError) as ctx:
                ns.read_plaintext_json(p)
            self.assertEqual(ctx.exception.code, "non_plaintext_reference_only")

    def test_mine_slots_and_inject_readback(self):
        doc = _make_template()
        ex = ns.extract_window(doc, (0, 1_500_000), strict=True)
        slots = ns.mine_slots(ex)
        self.assertEqual(slots["counts"]["text"], 1)
        self.assertEqual(slots["counts"]["image"], 1)
        self.assertEqual(slots["counts"]["footage"], 2)
        self.assertEqual(slots["counts"]["total"], 4)
        text_slot = next(s for s in slots["slots"] if s["kind"] == "text")
        self.assertEqual(text_slot["text_preview"], "可替换主标题")
        self.assertIn("content.text", text_slot["replaceable_fields"])
        old_ids = set(ex["dependencies"]["referenced_material_ids"])
        injected, id_map = ns.inject_into_blank(ex, slots)
        self.assertEqual(injected["canvas_config"], {"width": 1440, "height": 1080})
        self.assertEqual(injected["duration_us"], 1_500_000)
        self.assertEqual(injected["duration"], 1_500_000)
        self.assertEqual(len(injected["slots"]), 4)
        for old in old_ids:
            self.assertNotIn(old, json.dumps(injected))
        self.assertFalse(injected["application_verified"])
        self.assertEqual(injected["validation_level"], "structural_only")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "injected_4x3.json"
            _touch(p, injected)
            rb = ns.verify_readback(p, injected, expected_duration_us=1_500_000, old_ids=set(id_map))
            self.assertTrue(rb["ok"], rb["errors"])
            self.assertTrue(rb["checks"]["canvas_4x3"])
            self.assertTrue(rb["checks"]["dependencies_resolved"])
            self.assertTrue(rb["checks"]["no_old_ids_leaked"])
            self.assertTrue(rb["checks"]["slots_resolved"])
            self.assertTrue(rb["checks"]["no_absolute_local_paths"])

    def test_version_compatibility_batch(self):
        doc137 = _make_template()
        doc127 = copy.deepcopy(doc137)
        doc127["new_version"] = "127.0.0"
        doc127["color_space"] = "display_p3"
        doc129 = copy.deepcopy(doc137)
        doc129["new_version"] = "129.0.0"
        doc129["draft_type"] = "normal"
        profiles = ns.build_version_profiles([doc137, doc127, doc129])
        self.assertEqual(set(profiles), {"127.0.0", "129.0.0", "137.0.0"})
        _, id_map = ns.inject_into_blank(ns.extract_window(doc137, (0, 1_000_000), strict=True))
        del id_map
        injected, _ = ns.inject_into_blank(ns.extract_window(doc137, (0, 1_000_000), strict=True))
        rep = ns.batch_version_report(
            [("case_1", injected)], [doc137, doc127, doc129], versions=["127.0.0", "129.0.0", "137.0.0"]
        )
        self.assertFalse(rep["application_verified"])
        self.assertEqual(rep["validation_level"], "structural_only")
        self.assertEqual(rep["results"]["137.0.0"]["status_counts"], {"compatible": 1})
        self.assertIn("partial_extension_keys", rep["results"]["129.0.0"]["status_counts"])
        # Unsupported category in an older version is flagged incompatible.
        injected_bad = copy.deepcopy(injected)
        injected_bad["materials"]["placeholders"] = [{"id": _uuid(301)}]
        rep2 = ns.batch_version_report([("case_bad", injected_bad)], [doc127], versions=["127.0.0"])
        self.assertEqual(rep2["results"]["127.0.0"]["status_counts"], {"incompatible": 1})

    def test_cli_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            study = root / "风格研究" / "小鼎博主拆解" / "p1"
            _touch(study / "template.json", _make_template())
            (study / "draft_content.json").write_bytes(b"cipher")
            (study / "draft_meta_info.json").write_text("{}", encoding="utf-8")
            inv_out = root / "inv.json"
            self.assertEqual(
                ns.main(["inventory", "--study-root", str(root / "风格研究"), "--out", str(inv_out)]), 0
            )
            self.assertEqual(json.loads(inv_out.read_text())["counts"]["plaintext_unique"], 1)
            ext = root / "extracted.json"
            self.assertEqual(
                ns.main(
                    [
                        "extract",
                        "--source",
                        str(study / "template.json"),
                        "--window",
                        "0.0,1.0",
                        "--out",
                        str(ext),
                    ]
                ),
                0,
            )
            self.assertEqual(json.loads(ext.read_text())["duration_us"], 1_000_000)
            self.assertEqual(
                ns.main(
                    [
                        "extract",
                        "--source",
                        str(study / "draft_content.json"),
                        "--window",
                        "0.0,1.0",
                        "--out",
                        str(root / "bad.json"),
                    ]
                ),
                2,
            )
            self.assertEqual(
                ns.main(
                    [
                        "inject",
                        "--source",
                        str(study / "template.json"),
                        "--window",
                        "0.0,1.0",
                        "--out-dir",
                        str(root / "case"),
                    ]
                ),
                0,
            )
            self.assertTrue(json.loads((root / "case" / "readback.json").read_text())["ok"])

    @unittest.skipUnless(
        (ns.default_roots()["study"] / "小鼎博主拆解").is_dir()
        and ns.default_roots()["presets"].is_dir(),
        "real whitelisted third-party samples unavailable",
    )
    def test_real_samples_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = ns.run_pipeline(
                Path(tmp),
                versions=["127.0.0", "129.0.0", "137.0.0"],
                max_template_cases=2,
                max_preset_cases=2,
            )
            self.assertGreaterEqual(report["success_case_count"], 3)
            self.assertTrue(all(c["readback_ok"] for c in report["success_cases"]))
            self.assertFalse(report["application_verified"])
            self.assertEqual(report["validation_level"], "structural_only")
            self.assertIn("structural_verification", report["validation_scope"])
            self.assertIn("application_field_test", report["validation_scope"])
            self.assertGreater(report["inventory_counts"]["reference_only_unique"], 0)
            self.assertTrue(
                any(
                    r["status"] == "rejected_reference_only" and not r["decryption_attempted"]
                    for r in report["rejections"]
                )
            )
            self.assertTrue((Path(tmp) / "report.json").is_file())
            self.assertTrue((Path(tmp) / "inventory.json").is_file())
            self.assertTrue((Path(tmp) / "compat" / "compat_137.0.0.json").is_file())


if __name__ == "__main__":
    unittest.main()
