"""Positive and negative unit tests for scripts/shot_geometry.py using synthetic fixtures."""

from __future__ import annotations

import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from scripts.shot_geometry import check

ROOT = Path(__file__).resolve().parents[1]


def _codes(errors: list[str]) -> set[str]:
    return {line.split("]", 1)[0][2:] for line in errors}


def _make_timeline():
    """Before/after integer-frame fixtures for a 12-frame breath inserted at final frame 60."""
    point, shift = 60, 12
    anchors = [
        {"id": "A1", "quote": "先点这里", "source_frame": 10, "sample_frame": 5, "final_frame": 5},
        {
            "id": "A2",
            "quote": "现在停一下",
            "source_frame": 70,
            "sample_frame": 65,
            "final_frame": point,
        },
        {"id": "A3", "quote": "看结果", "source_frame": 130, "sample_frame": 125, "final_frame": 130},
    ]

    def version(final_shift: int):
        def sf(frame: int) -> int:
            return frame + final_shift if frame >= point else frame

        vers_anchors = [dict(a, final_frame=sf(a["final_frame"])) for a in anchors]
        cues = []
        for a in vers_anchors:
            for tb in ("source", "sample", "final"):
                f = a[f"{tb}_frame"]
                cues.append(
                    {"timebase": tb, "start_frame": f - 2, "end_frame": f + 8, "text": a["quote"]}
                )

        def event(eid: str, start: int, end: int):
            return {"id": eid, "start_frame": sf(start), "end_frame": sf(end)}

        tracks = [
            {
                "id": "sub_a",
                "kind": "subtitle",
                "timebase": "final",
                "events": [event("s1", 5, 50), event("s2", 70, 110), event("s3", 130, 170)],
            },
            {"id": "sub_b", "kind": "subtitle", "timebase": "final", "events": [event("s4", 60, 65)]},
            {
                "id": "sfx_a",
                "kind": "sfx",
                "timebase": "final",
                "events": [event("x1", 40, 55), event("x2", 75, 85)],
            },
            {"id": "sfx_b", "kind": "sfx", "timebase": "final", "events": [event("x3", 90, 100)]},
            {
                "id": "voice",
                "kind": "voice",
                "timebase": "final",
                "events": [{"id": "v1", "start_frame": 70, "end_frame": 110}],
            },
        ]

        def clip(cid: str, start: int, end: int, keyframes):
            delta = final_shift if start >= point else 0
            return {
                "id": cid,
                "timebase": "final",
                "start_frame": start + delta,
                "end_frame": end + delta,
                "source_start_frame": start,
                "source_end_frame": end,
                "local_keyframes": keyframes,
            }

        clips = [
            clip(
                "C1",
                0,
                60,
                [
                    {"id": "k1", "local_frame": 10, "value": {"alpha": 1}},
                    {"id": "k2", "local_frame": 40, "value": {"alpha": 0.5}},
                ],
            ),
            clip("C2", 60, 130, [{"id": "k3", "local_frame": 5, "value": {"zoom": 1.1}}]),
            clip("C3", 130, 200, [{"id": "k4", "local_frame": 20, "value": {"zoom": 1.2}}]),
        ]
        return {"anchors": vers_anchors, "cues": cues, "tracks": tracks, "clips": clips}

    before, after = version(0), version(shift)
    return {
        "timeline": {
            "timebases": {
                "source": {"fps": 30, "frames": 400},
                "sample": {"fps": 30, "frames": 300},
                "final": {"fps": 30, "frames": 320},
            },
            "anchors": before["anchors"],
            "cues": before["cues"],
            "operation": {
                "kind": "insert_breath",
                "at_anchor": "A2",
                "frames": shift,
                "timebase": "final",
            },
            "before": before,
            "after": after,
        }
    }


def _make_geometry():
    """4:3 cover view from 2560x1440 to 1920x1440, with per-frame moving target/mask."""

    def shot_frames():
        out = []
        for f in range(3):
            dx = 20 * f
            tx = 380 + dx
            out.append(
                {
                    "frame": f,
                    "targets": [
                        {
                            "id": "qr",
                            "source_box": [700 + dx, 300, 800 + dx, 400],
                            "canvas_box": [tx, 300, tx + 100, 400],
                        }
                    ],
                    "masks": [
                        {
                            "id": "m1",
                            "source_box": [690 + dx, 290, 810 + dx, 410],
                            "canvas_box": [tx - 10, 290, tx + 110, 410],
                        }
                    ],
                    "annotations": [
                        {
                            "id": "a1",
                            "source_box": [700 + dx, 300, 800 + dx, 400],
                            "canvas_box": [tx, 300, tx + 100, 400],
                        }
                    ],
                    "trajectory": [tx - 10, 290, tx + 110, 410],
                }
            )
        return out

    def version():
        return {
            "shots": [
                {
                    "id": "S01",
                    "timebase": "final",
                    "start_frame": 0,
                    "end_frame": 3,
                    "protected": [{"id": "face", "canvas_box": [600, 200, 700, 300]}],
                    "frames": shot_frames(),
                }
            ]
        }

    return {
        "geometry": {
            "canvas": [0, 0, 1920, 1440],
            "source": [0, 0, 2560, 1440],
            "view": {"scale": 1.0, "offset_x": -320, "offset_y": 0},
            "shots": version()["shots"],
            "previous": version(),
        }
    }


def _make_recording(root: Path):
    """Synthetic 16x12 screen recording with changes in a cropped strip and subtitle band."""
    w, h = 16, 12
    pngs = []
    for i in range(6):
        arr = np.full((h, w), 30, dtype=np.uint8)
        if i >= 2:
            arr[:, 0:2] = 200  # cropped-away left strip changes from frame 2 onward
        if i >= 4:
            arr[8:9, 4:8] = 200  # subtitle-band region changes from frame 4 onward
        path = root / f"rec_{i:03d}.png"
        Image.fromarray(arr, mode="L").save(path)
        pngs.append(path)
    video = root / "recording.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-nostdin",
            "-loglevel",
            "error",
            "-framerate",
            "5",
            "-i",
            str(root / "rec_%03d.png"),
            "-c:v",
            "ffv1",
            "-pix_fmt",
            "gray",
            str(video),
        ],
        check=True,
    )
    return video, pngs


def _comparison_pair(root: Path, name: str, before_arr: np.ndarray, after_arr: np.ndarray):
    a = root / f"{name}_before.png"
    b = root / f"{name}_after.png"
    Image.fromarray(before_arr.astype(np.uint8), mode="RGB").save(a)
    Image.fromarray(after_arr.astype(np.uint8), mode="RGB").save(b)
    return str(a), str(b)


class ShotGeometryTests(unittest.TestCase):
    def test_timeline_breath_group_shift_pass(self):
        spec = _make_timeline()
        self.assertEqual(check(spec), [])

    def test_timeline_requires_three_integer_frame_timebases_and_quote_evidence(self):
        spec = _make_timeline()
        del spec["timeline"]["timebases"]["sample"]
        self.assertIn("TIMEBASE_MISSING", _codes(check(spec)))

        spec = _make_timeline()
        spec["timeline"]["anchors"][0]["final_frame"] = 5.0
        self.assertIn("INTEGER_FRAME_REQUIRED", _codes(check(spec)))

        spec = _make_timeline()
        spec["timeline"]["cues"] = [c for c in spec["timeline"]["cues"] if c["timebase"] != "final"]
        errors = check(spec)
        self.assertIn("MISSING_QUOTE_EVIDENCE", _codes(errors))
        self.assertIn("MISSING_QUOTE_EVIDENCE", _codes(check({"timeline": spec["timeline"]})))

        spec = _make_timeline()
        spec["timeline"]["before"]["cues"] = []
        self.assertTrue(_codes(check(spec)) & {"MISSING_EVIDENCE", "MISSING_QUOTE_EVIDENCE"})

    def test_timeline_rejects_anchor_quote_without_matching_cue(self):
        spec = _make_timeline()
        spec["timeline"]["anchors"][1]["quote"] = "不存在的台词"
        errors = check(spec)
        self.assertIn("MISSING_QUOTE_EVIDENCE", _codes(errors))
        self.assertTrue(any("A2" in e for e in errors))

    def test_timeline_rejects_inconsistent_group_shift(self):
        spec = _make_timeline()
        for track in spec["timeline"]["after"]["tracks"]:
            if track["id"] == "sfx_b":
                track["events"][0]["start_frame"] += 11
                track["events"][0]["end_frame"] += 11
        errors = check(spec)
        self.assertIn("GROUP_SHIFT_INCONSISTENT", _codes(errors))

        spec = _make_timeline()
        spec["timeline"]["after"]["tracks"][-1]["events"][0]["start_frame"] += 12
        self.assertIn("UNEXPECTED_EVENT_CHANGE", _codes(check(spec)))  # voice must not shift

    def test_timeline_rejects_local_keyframe_change(self):
        spec = _make_timeline()
        spec["timeline"]["after"]["clips"][1]["local_keyframes"][0]["value"]["zoom"] = 1.9
        errors = check(spec)
        self.assertIn("LOCAL_KEYFRAME_CHANGED", _codes(errors))
        self.assertTrue(any("C2" in e for e in errors))

    def test_timeline_rejects_silent_cross_boundary_cut(self):
        spec = _make_timeline()
        # Clip spanning the insertion point silently shortened and kept under the same id.
        spec["timeline"]["before"]["clips"][0]["end_frame"] = 80
        spec["timeline"]["before"]["clips"][0]["source_end_frame"] = 80
        spec["timeline"]["after"]["clips"][0]["end_frame"] = 80
        self.assertIn("CROSS_BOUNDARY_CLIP_TRUNCATED", _codes(check(spec)))

        spec = _make_timeline()
        spec["timeline"]["before"]["tracks"][1]["events"].append(
            {"id": "s_cross", "start_frame": 50, "end_frame": 70}
        )
        self.assertIn("CROSS_BOUNDARY_EVENT", _codes(check(spec)))

    def test_timeline_explicit_split_preserves_source_frames_and_keyframes(self):
        spec = _make_timeline()
        tl = spec["timeline"]
        tl["operation"]["boundary_policy"] = "split"
        # Merge C1+C2 into one clip crossing the insertion point.
        tl["before"]["clips"] = [
            {
                "id": "C_cross",
                "timebase": "final",
                "start_frame": 0,
                "end_frame": 130,
                "source_start_frame": 0,
                "source_end_frame": 130,
                "local_keyframes": [{"id": "k1", "local_frame": 10, "value": {"alpha": 1}}],
            },
            copy.deepcopy(next(c for c in tl["before"]["clips"] if c["id"] == "C3")),
        ]
        tl["after"]["clips"] = [
            {
                "id": "C_cross#left",
                "timebase": "final",
                "start_frame": 0,
                "end_frame": 60,
                "source_start_frame": 0,
                "source_end_frame": 60,
                "local_keyframes": [{"id": "k1", "local_frame": 10, "value": {"alpha": 1}}],
            },
            {
                "id": "C_cross#right",
                "timebase": "final",
                "start_frame": 72,
                "end_frame": 142,
                "source_start_frame": 60,
                "source_end_frame": 130,
                "local_keyframes": [],
            },
            copy.deepcopy(
                next(c for c in _make_timeline()["timeline"]["after"]["clips"] if c["id"] == "C3")
            ),
        ]
        # Add a subtitle event crossing the insertion point with both explicit halves.
        tl["before"]["tracks"][1]["events"].append(
            {"id": "s_cross", "start_frame": 50, "end_frame": 70}
        )
        tl["after"]["tracks"][1]["events"].extend(
            [
                {"id": "s_cross#left", "start_frame": 50, "end_frame": 60},
                {"id": "s_cross#right", "start_frame": 72, "end_frame": 82},
            ]
        )
        self.assertEqual(check(spec), [])
        # Losing one source frame in the right half must fail.
        tl["after"]["clips"][1]["source_start_frame"] = 61
        self.assertIn("CROSS_BOUNDARY_EVENT_DAMAGED", _codes(check(spec)))

    def test_timeline_rejects_after_anchor_shift_mismatch(self):
        spec = _make_timeline()
        spec["timeline"]["after"]["anchors"][2]["final_frame"] = 130  # should be 142
        self.assertIn("ANCHOR_SHIFT_MISMATCH", _codes(check(spec)))

    def test_geometry_shared_view_coverage_and_protected_pass(self):
        self.assertEqual(check(_make_geometry()), [])

    def test_geometry_rejects_non_uniform_scale_and_uncovered_canvas(self):
        spec = _make_geometry()
        spec["geometry"]["view"] = {"scale_x": 1.0, "scale_y": 0.75, "offset_x": -320, "offset_y": 0}
        self.assertIn("NON_UNIFORM_SCALE", _codes(check(spec)))

        spec = _make_geometry()
        spec["geometry"]["view"] = {"scale": 0.5, "offset_x": 0, "offset_y": 0}
        self.assertIn("CANVAS_NOT_FULLY_COVERED", _codes(check(spec)))

        spec = _make_geometry()
        spec["geometry"]["canvas"] = [0, 0, 1920, 1080]
        self.assertIn("CANVAS_NOT_4_3", _codes(check(spec)))

    def test_geometry_rejects_mapping_mismatch_for_annotation_or_mask(self):
        spec = _make_geometry()
        spec["geometry"]["shots"][0]["frames"][1]["annotations"][0]["canvas_box"] = [405, 300, 505, 400]
        self.assertIn("MAPPING_MISMATCH", _codes(check(spec)))

        spec = _make_geometry()
        spec["geometry"]["shots"][0]["frames"][0]["masks"][0]["source_box"] = [0, 290, 810, 410]
        self.assertIn("MAPPING_MISMATCH", _codes(check(spec)))

    def test_geometry_requires_full_target_coverage_and_allows_mask_union(self):
        spec = _make_geometry()
        geo = spec["geometry"]
        geo["shots"][0]["frames"][0]["masks"] = [
            {"id": "m1", "source_box": [690, 290, 750, 410], "canvas_box": [370, 290, 430, 410]},
            {"id": "m2", "source_box": [750, 290, 810, 410], "canvas_box": [430, 290, 490, 410]},
        ]
        geo["shots"][0]["frames"][0]["trajectory"] = [370, 290, 490, 410]
        geo["previous"]["shots"][0]["frames"] = copy.deepcopy(geo["shots"][0]["frames"])
        self.assertEqual(check(spec), [])

        geo["shots"][0]["frames"][0]["masks"][1]["canvas_box"] = [440, 290, 490, 410]
        geo["shots"][0]["frames"][0]["masks"][1]["source_box"] = [760, 290, 810, 410]
        self.assertIn("TARGET_NOT_FULLY_COVERED", _codes(check(spec)))

    def test_geometry_forbids_mask_overlapping_protected_area(self):
        spec = _make_geometry()
        spec["geometry"]["shots"][0]["protected"][0]["canvas_box"] = [400, 300, 500, 400]
        errors = check(spec)
        self.assertIn("MASK_COVERS_PROTECTED_AREA", _codes(errors))
        self.assertIn("TARGET_IN_PROTECTED_AREA", _codes(errors))

    def test_geometry_rejects_missing_frame_evidence(self):
        spec = _make_geometry()
        del spec["geometry"]["shots"][0]["frames"][1]
        self.assertIn("MISSING_FRAME_EVIDENCE", _codes(check(spec)))

    def test_geometry_compares_actual_trajectory_per_frame_not_max(self):
        spec = _make_geometry()
        geo = spec["geometry"]
        frame = geo["previous"]["shots"][0]["frames"][1]
        frame["masks"][0]["canvas_box"][0] += 10
        frame["masks"][0]["canvas_box"][2] += 10
        frame["masks"][0]["source_box"][0] += 10
        frame["masks"][0]["source_box"][2] += 10
        frame["trajectory"][0] += 10
        frame["trajectory"][2] += 10
        geo["previous"]["declared_max_delta"] = 10  # max matches, but frame 1 changed
        errors = check(spec)
        self.assertIn("TRAJECTORY_FRAME_CHANGED", _codes(errors))
        self.assertNotIn("DECLARED_MAX_DELTA_MISMATCH", _codes(errors))
        self.assertTrue(any("shot S01 frame 1" in e for e in errors))

        spec = _make_geometry()
        spec["geometry"]["previous"] = {"shots": [{"id": "S01", "max_delta": 0}]}
        self.assertIn("SUMMARY_ONLY_TRAJECTORY_FORBIDDEN", _codes(check(spec)))

    def test_geometry_pixel_evidence_pass_and_protected_diff_fail(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            canvas = (12, 9)
            base = np.full((canvas[1], canvas[0], 3), 20, dtype=np.uint8)
            rendered = base.copy()
            rendered[2:4, 2:4] = (180, 20, 20)  # target region visibly changed
            baseline_png = root / "baseline.png"
            rendered_png = root / "rendered.png"
            Image.fromarray(base, mode="RGB").save(baseline_png)
            Image.fromarray(rendered, mode="RGB").save(rendered_png)

            spec = {
                "geometry": {
                    "canvas": [0, 0, 12, 9],
                    "source": [0, 0, 16, 12],
                    "view": {"scale": 1.0, "offset_x": -2, "offset_y": -1.5},
                    "shots": [
                        {
                            "id": "S01",
                            "timebase": "final",
                            "start_frame": 0,
                            "end_frame": 1,
                            "protected": [{"id": "face", "canvas_box": [8, 6, 10, 8]}],
                            "frames": [
                                {
                                    "frame": 0,
                                    "targets": [
                                        {
                                            "id": "qr",
                                            "source_box": [4, 3, 6, 5],
                                            "canvas_box": [2, 1.5, 4, 3.5],
                                        }
                                    ],
                                    "masks": [
                                        {
                                            "id": "m1",
                                            "source_box": [3.5, 2.5, 6.5, 5.5],
                                            "canvas_box": [1.5, 1, 4.5, 4],
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                    "pixel_evidence": {
                        "frames": [
                            {"frame": 0, "baseline": str(baseline_png), "rendered": str(rendered_png)}
                        ]
                    },
                }
            }
            self.assertEqual(check(spec), [])

            bad = rendered.copy()
            bad[7, 9] = (200, 20, 20)  # protected area changed
            bad_png = root / "bad.png"
            Image.fromarray(bad, mode="RGB").save(bad_png)
            spec["geometry"]["pixel_evidence"]["frames"][0]["rendered"] = str(bad_png)
            self.assertIn("PROTECTED_PIXEL_CHANGED", _codes(check(spec)))

            untouched = root / "untouched.png"
            Image.fromarray(base, mode="RGB").save(untouched)
            spec["geometry"]["pixel_evidence"]["frames"][0]["rendered"] = str(untouched)
            self.assertIn("TARGET_PIXEL_UNCHANGED", _codes(check(spec)))

    def test_recording_full_diff_requires_comparison_or_intentional_reason(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            video, pngs = _make_recording(root)

            def spec():
                return {
                    "source_recording": {
                        "video": str(video),
                        "canvas": [0, 0, 12, 9],
                        "view": {"scale": 1.0, "offset_x": -2, "offset_y": -1.5},
                        "subtitle_band": [0, 6, 12, 8],
                        "frames": 6,
                        "comparisons": [],
                        "intentional_crops": [],
                    }
                }

            base_spec = spec()
            errors = check(base_spec)
            self.assertIn("MISSING_COMPARISON_IMAGE", _codes(errors))
            self.assertTrue(any("frame 2" in e and "cropped" in e for e in errors))
            self.assertTrue(any("frame 4" in e and "subtitle_band" in e for e in errors))

            # Intentional crop reason explains only the cropped strip, not the subtitle band.
            base_spec["source_recording"]["intentional_crops"] = [
                {
                    "region": [0, 0, 2, 12],
                    "start_frame": 0,
                    "end_frame": 6,
                    "reason": "有意裁掉录屏左侧系统菜单栏",
                }
            ]
            errors = check(base_spec)
            self.assertIn("MISSING_COMPARISON_IMAGE", _codes(errors))
            self.assertFalse(any("cropped" in e for e in errors))
            self.assertTrue(any("subtitle_band" in e for e in errors))

            # Retained before/after comparison images satisfy both flagged regions.
            full = spec()
            before_rgb = np.repeat(np.asarray(Image.open(pngs[0]).convert("RGB"))[:, :, :1], 3, axis=2)
            after_rgb = np.repeat(np.asarray(Image.open(pngs[2]).convert("RGB"))[:, :, :1], 3, axis=2)
            crop_before, crop_after = _comparison_pair(root, "crop", before_rgb, after_rgb)
            band_before = np.full((4, 8, 3), 30, dtype=np.uint8)
            band_after = band_before.copy()
            band_after[:, :4] = (200, 30, 30)
            band_b, band_a = _comparison_pair(root, "band", band_before, band_after)
            full["source_recording"]["comparisons"] = [
                {
                    "frame": 2,
                    "kind": "cropped",
                    "region": [0, 0, 2, 12],
                    "before": crop_before,
                    "after": crop_after,
                },
                {
                    "frame": 4,
                    "kind": "subtitle_band",
                    "region": [4, 8, 8, 9],
                    "before": band_b,
                    "after": band_a,
                },
            ]
            self.assertEqual(check(full), [])

            # Identical comparison images are not accepted as evidence.
            full["source_recording"]["comparisons"][1]["after"] = band_b
            self.assertIn("IDENTICAL_COMPARISON_IMAGES", _codes(check(full)))

            # Declared frame count must match the whole decoded recording.
            full = spec()
            full["source_recording"]["frames"] = 5
            full["source_recording"]["intentional_crops"] = [
                {"region": [0, 0, 16, 12], "start_frame": 0, "end_frame": 6, "reason": "有意裁掉"},
            ]
            full["source_recording"]["comparisons"] = [
                {
                    "frame": 4,
                    "kind": "subtitle_band",
                    "region": [4, 8, 8, 9],
                    "before": band_b,
                    "after": band_a,
                }
            ]
            self.assertIn("FRAME_COUNT_MISMATCH", _codes(check(full)))

    def test_missing_basis_and_malformed_spec_never_raise(self):
        self.assertEqual(check(None), ["E[SPEC_TYPE] check(spec) expects a dict"])
        self.assertIn("NO_BASIS", _codes(check({})))
        self.assertIn("UNKNOWN_SECTION", _codes(check({"unknown": 1})))
        self.assertIn("NO_BASIS", _codes(check({"timeline": {}})))
        self.assertIn("SPEC_TYPE", _codes(check({"geometry": "not-an-object"})))
        self.assertIn(
            "MISSING_VIDEO",
            _codes(
                check(
                    {
                        "source_recording": {
                            "video": "/nonexistent/recording.mkv",
                            "canvas": [0, 0, 12, 9],
                            "frames": 1,
                            "subtitle_band": [0, 6, 12, 8],
                            "view": {"scale": 1, "offset_x": -2, "offset_y": -1.5},
                            "comparisons": [],
                            "intentional_crops": [],
                        }
                    }
                )
            ),
        )

    def test_cli_reads_json_spec(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "spec.json"
            path.write_text(json.dumps(_make_geometry(), ensure_ascii=False), encoding="utf-8")
            result = subprocess.run(
                [
                    str(Path.home() / ".agent-reach-venv/bin/python"),
                    str(ROOT / "scripts/shot_geometry.py"),
                    str(path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(json.loads(result.stdout), {"result": "pass", "errors": []})


if __name__ == "__main__":
    unittest.main()
