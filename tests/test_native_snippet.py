"""Regression tests for scripts/native_snippet.py (offline structural validation)."""

import copy
import inspect
import json
import plistlib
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


def _make_plate():
    """Existing 4:3 blank plate with explicit empty target tracks + one untouched track."""
    plate = ns.blank_4x3_json(duration_us=3_000_000, target_version="137.0.0")
    plate["id"] = _uuid(700)
    plate["tracks"] = [
        {"id": _uuid(701), "type": "video", "segments": []},
        {"id": _uuid(702), "type": "text", "segments": []},
        {
            "id": _uuid(703),
            "type": "audio",
            "segments": [_seg(_uuid(704), _uuid(705), 0, 1_000_000)],
        },
        {"id": _uuid(709), "type": "extra", "segments": []},
    ]
    # Deliberately reuse an ID present in the snippet source to test collision avoidance.
    plate["materials"] = {
        "audios": [{"id": _uuid(705), "type": "audio", "path": ""}],
        "images": [{"id": _uuid(60), "type": "image", "path": "", "material_name": "底板贴图"}],
    }
    return plate


def _evidence(
    runtime="11.6.13358@11.7.0-beta6",
    src_sha="a" * 64,
    test_id="app-test-001",
    video_sha="b" * 64,
):
    return {
        "independent_app_test_id": test_id,
        "test_kind": "independent_application_import_render",
        "runtime_version": runtime,
        "source_sha256": src_sha,
        "video_source": {
            "kind": "application_capture_video",
            "path": "capture/render.mp4",
            "sha256": video_sha,
            "duration_us": 1_500_000,
            "fps": 30,
            "frame_count": 45,
        },
        "application_verified": True,
    }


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

    def test_inject_into_existing_plate_target_track_positive_and_negative(self):
        doc = _make_template()
        ex = ns.extract_window(
            doc, (0, 1_500_000), source_ref="demo", source_sha256="abc", strict=True
        )
        slots = ns.mine_slots(ex)
        plate = _make_plate()
        plate_ids = {_uuid(700), _uuid(701), _uuid(702), _uuid(703), _uuid(704), _uuid(705), _uuid(709), _uuid(60)}
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "reused_4x3.json"
            res = ns.reuse_snippet_to_plate(
                ex, plate, {"video": 0, "text": 1}, out_path=out_path, slots=slots
            )
            out = res["injected"]
            self.assertTrue(res["readback"]["ok"], res["readback"]["errors"])
            self.assertEqual(out["canvas_config"], {"width": 1440, "height": 1080})
            self.assertEqual(out["id"], _uuid(700))
            self.assertEqual(out["injection_mode"], "existing_4x3_plate_target_track")
            self.assertEqual(
                out["target_tracks"],
                {"text": {"index": 1, "type": "text"}, "video": {"index": 0, "type": "video"}},
            )
            self.assertEqual(out["duration_us"], 3_000_000)
            self.assertEqual(out["tracks"][2]["segments"], plate["tracks"][2]["segments"])
            self.assertTrue(out["tracks"][0]["segments"])
            self.assertTrue(out["tracks"][1]["segments"])
            self.assertEqual(out["validation_level"], "structural_only")
            self.assertFalse(out["application_verified"])
            old_ids = set(ex["dependencies"]["referenced_material_ids"]) - plate_ids
            dumped = json.dumps(out, ensure_ascii=False)
            self.assertTrue(old_ids)
            for old in old_ids:
                self.assertNotIn(old, dumped)
            self.assertNotEqual(res["id_map"][_uuid(60)], _uuid(60))
            self.assertEqual(out["materials"]["drafts"][0]["id"], res["id_map"][_uuid(60)])
            for s in out["slots"]:
                self.assertIn(s["material_id"].upper(), {str(m["id"]).upper() for items in out["materials"].values() for m in items})
            # CLI reuse positive
            _touch(Path(tmp) / "extracted.json", ex)
            _touch(Path(tmp) / "plate.json", plate)
            _touch(Path(tmp) / "slots.json", slots)
            self.assertEqual(
                ns.main(
                    [
                        "reuse",
                        "--extracted", str(Path(tmp) / "extracted.json"),
                        "--plate", str(Path(tmp) / "plate.json"),
                        "--target-track", '{"video":0,"text":1}',
                        "--slots", str(Path(tmp) / "slots.json"),
                        "--out", str(Path(tmp) / "cli_reused.json"),
                    ]
                ),
                0,
            )
            self.assertTrue(json.loads((Path(tmp) / "cli_reused_readback.json").read_text())["ok"])

        bad_canvas = _make_plate()
        bad_canvas["canvas_config"]["width"] = 1920
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.inject_into_plate(ex, bad_canvas, {"video": 0, "text": 1})
        self.assertEqual(ctx.exception.code, "plate_not_4x3")
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.inject_into_plate(ex, _make_plate(), None)
        self.assertEqual(ctx.exception.code, "target_track_required")
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.inject_into_plate(ex, _make_plate(), 0)
        self.assertEqual(ctx.exception.code, "mixed_track_types_for_single_target")
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.inject_into_plate(ex, _make_plate(), {"video": 2, "text": 1})
        self.assertEqual(ctx.exception.code, "target_track_type_mismatch")
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.inject_into_plate(ex, _make_plate(), {"video": 99, "text": 1})
        self.assertEqual(ctx.exception.code, "target_track_not_found")
        nonblank = _make_plate()
        nonblank["tracks"][0]["segments"] = [_seg(_uuid(710), _uuid(705), 0, 500_000)]
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.inject_into_plate(ex, nonblank, {"video": 0, "text": 1})
        self.assertEqual(ctx.exception.code, "target_track_not_blank")
        claimed = _make_plate()
        claimed["application_verified"] = True
        with self.assertRaises(ns.UnsafeSnippetError) as ctx:
            ns.inject_into_plate(ex, claimed, {"video": 0, "text": 1})
        self.assertEqual(ctx.exception.code, "unsupported_application_claim")

    def test_runtime_version_and_staleness_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "Fake.app"
            plist = bundle / "Contents" / "Info.plist"
            plist.parent.mkdir(parents=True)
            with plist.open("wb") as f:
                plistlib.dump(
                    {
                        "CFBundleShortVersionString": "11.6.13358",
                        "CFBundleVersion": "11.7.0-beta6",
                        "CFBundleIdentifier": "com.lemon.lvpro",
                    },
                    f,
                )
            rt = ns.read_runtime_app_version(bundle)
            self.assertTrue(rt["available"])
            self.assertEqual(rt["runtime_version"], "11.6.13358@11.7.0-beta6")
            self.assertFalse(rt["application_launched"])
            self.assertFalse(rt["foreground_access"])
            self.assertEqual(rt["read_mode"], "background_readonly_plist")
            absent = ns.read_runtime_app_version(Path(tmp) / "Missing.app")
            self.assertFalse(absent["available"])
            self.assertIsNone(absent["runtime_version"])
            src = Path(tmp) / "template.json"
            _touch(src, _make_template())
            digest = ns.sha256_plaintext_original(src)
            self.assertEqual(digest, ns._sha256_bytes(src.read_bytes()))
            enc = Path(tmp) / "draft_content.json"
            enc.write_bytes(b"ciphertext-no-decrypt")
            with self.assertRaises(ns.PlaintextRequiredError) as ctx:
                ns.sha256_plaintext_original(enc)
            self.assertEqual(ctx.exception.code, "non_plaintext_reference_only")

        runtime = "11.6.13358@11.7.0-beta6"
        sha = "a" * 64
        ev = _evidence(runtime=runtime, src_sha=sha)
        record = {"source_sha256": sha, "application_verified": True, "application_evidence": ev}
        current = ns.check_staleness(
            record, runtime_version=runtime, current_source_sha256=sha,
            structural_readback={"ok": True},
        )
        self.assertEqual(current["status"], "current")
        self.assertFalse(current["retest_required"])
        self.assertEqual(current["validation_level"], "structural_only")
        self.assertFalse(current["application_verified"])
        upgraded = ns.check_staleness(
            record, runtime_version="11.8.0@11.8.0", current_source_sha256=sha
        )
        self.assertEqual(upgraded["status"], "stale_runtime_upgrade")
        self.assertTrue(upgraded["retest_required"])
        changed = ns.check_staleness(
            record, runtime_version=runtime, current_source_sha256="c" * 64
        )
        self.assertEqual(changed["status"], "stale_source_digest")
        self.assertTrue(changed["retest_required"])
        unverified = ns.check_staleness(
            {"source_sha256": sha, "application_verified": False, "validation_level": "structural_only"},
            runtime_version=runtime, current_source_sha256=sha,
            structural_readback={"ok": True},
        )
        self.assertEqual(unverified["status"], "unverified_structural_only")
        self.assertTrue(unverified["retest_required"])
        self.assertFalse(unverified["structural"]["application_verified"])
        self_fake = ns.check_staleness(
            {"source_sha256": sha, "application_verified": True},
            runtime_version=runtime, current_source_sha256=sha,
        )
        self.assertEqual(self_fake["status"], "unverified_structural_only")
        self.assertIn("missing_independent_app_test_id", self_fake["application"]["evidence_reasons"])
        batch = ns.staleness_report(
            [("current_case", record), ("upgraded_case", record)],
            runtime_version=runtime,
            source_digests={"current_case": sha, "upgraded_case": sha},
        )
        self.assertEqual(batch["retest_required_count"], 0)
        self.assertEqual(batch["status_counts"], {"current": 2})
        if (Path(ns.APP_BUNDLE_DEFAULT) / "Contents" / "Info.plist").is_file():
            real = ns.read_runtime_app_version()
            self.assertTrue(real["available"])
            self.assertFalse(real["application_launched"])
            self.assertFalse(real["foreground_access"])

    def test_application_evidence_and_same_frame_comparison(self):
        runtime = "11.6.13358@11.7.0-beta6"
        sha = "a" * 64
        vsha = "b" * 64
        fsha = "d" * 64
        ev = _evidence(runtime=runtime, src_sha=sha, video_sha=vsha)
        positive = ns.validate_application_evidence(
            ev, expected_source_sha256=sha, expected_runtime_version=runtime
        )
        self.assertTrue(positive["valid"])
        self.assertTrue(positive["application_verified"])
        cmp = {
            "comparison_kind": "application_video_frame",
            "independent_app_test_id": "app-test-001",
            "video_source_sha256": vsha,
            "frame_time_us": 500_000,
            "expected_frame_sha256": fsha,
            "observed_frame_sha256": fsha,
            "runtime_version": runtime,
        }
        matched = ns.verify_same_frame_comparison(
            cmp, ev, expected_runtime_version=runtime, expected_source_sha256=sha
        )
        self.assertEqual(matched["status"], "verified_match")
        self.assertTrue(matched["same_frame"])
        self.assertTrue(matched["application_verified"])
        different = dict(cmp, observed_frame_sha256="e" * 64)
        self.assertEqual(
            ns.verify_same_frame_comparison(different, ev)["status"], "verified_mismatch"
        )
        # Negative: structural-only comparison with matching frame hashes is refused.
        structural = {
            "comparison_kind": "structural",
            "expected_frame_sha256": fsha,
            "observed_frame_sha256": fsha,
        }
        rejected = ns.verify_same_frame_comparison(structural)
        self.assertEqual(rejected["status"], "rejected_evidence_incomplete")
        self.assertIsNone(rejected["same_frame"])
        self.assertFalse(rejected["application_verified"])
        self.assertIn("requires_independent_application_video_frame_comparison", rejected["reasons"])
        self.assertIn("missing_independent_app_test_id", rejected["reasons"])
        self.assertIn("missing_video_source_sha256", rejected["reasons"])
        # Negative: screenshot-only source is not a video source.
        shot = copy.deepcopy(ev)
        shot["video_source"] = {
            "kind": "screenshot",
            "path": "frame.png",
            "sha256": vsha,
            "frame_count": 1,
        }
        shot_res = ns.validate_application_evidence(shot)
        self.assertFalse(shot_res["valid"])
        self.assertIn("missing_or_invalid_video_source", shot_res["reasons"])
        self.assertIn("self_declared_application_verified_rejected", shot_res["reasons"])
        self.assertEqual(
            ns.verify_same_frame_comparison(cmp, shot)["status"], "rejected_evidence_incomplete"
        )
        # Negative: mismatched video source / test id / runtime.
        for override, expected_reason in (
            ({"video_source_sha256": "f" * 64}, "video_source_sha256_mismatch_with_evidence"),
            ({"independent_app_test_id": "other-test"}, "test_id_mismatch_with_evidence"),
            ({"runtime_version": "9.9.9@9.9.9"}, "runtime_version_differs_from_actual"),
        ):
            r = ns.verify_same_frame_comparison(
                dict(cmp, **override), ev, expected_runtime_version=runtime
            )
            self.assertEqual(r["status"], "rejected_evidence_incomplete")
            self.assertIn(expected_reason, r["reasons"])

    def test_cli_staleness_and_native_trial_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = {
                "source_sha256": "a" * 64,
                "application_verified": False,
                "validation_level": "structural_only",
            }
            rec_path = _touch(Path(tmp) / "injected_4x3.json", record)
            out_path = Path(tmp) / "stale.json"
            self.assertEqual(
                ns.main(
                    [
                        "staleness",
                        "--record", str(rec_path),
                        "--runtime-version", "11.9.0@11.9.0",
                        "--source-digest", "a" * 64,
                        "--out", str(out_path),
                    ]
                ),
                0,
            )
            stale = json.loads(out_path.read_text())
            self.assertEqual(stale["status"], "unverified_structural_only")
            self.assertTrue(stale["retest_required"])
            self.assertFalse(stale["application_verified"])
            trial = Path(tmp) / "trial"
            _touch(trial / "cases" / "case_01" / "injected_4x3.json", record)
            audit = ns.audit_native_trial(trial, runtime_version="11.9.0@11.9.0")
            self.assertEqual(audit["case_count"], 1)
            self.assertEqual(audit["results"][0]["status"], "unverified_structural_only")
            self.assertFalse(audit["application_verified"])


if __name__ == "__main__":
    unittest.main()
