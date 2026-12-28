import tempfile
import unittest
from pathlib import Path

from scripts.check_motion_evidence import check
from scripts.snapshot_jianying import circle_aspect_gate


class MotionEvidenceTests(unittest.TestCase):
    def test_undeclared_motion_does_not_force_a_template(self):
        report = check({"shots": [{"id": "S00", "intent": "让观众看懂真实结果"}]})
        self.assertEqual(report["result"], "pass")
        self.assertEqual(report["checks"][0]["status"], "not_declared")

    def test_static_shot_does_not_need_four_frames(self):
        report = check({"shots": [{"id": "S01", "intent": "让观众读清结果", "visual_mode": "static_reading", "motion": {"required": False}}]})
        self.assertEqual(report["result"], "pass")

    def test_declared_motion_requires_four_distinct_files(self):
        with tempfile.TemporaryDirectory() as td:
            paths = []
            for i in range(4):
                p = Path(td) / f"f{i}.bin"
                p.write_bytes(bytes([i, i + 1]))
                paths.append(str(p))
            report = check({"shots": [{"id": "S02", "intent": "把注意力带到按钮", "visual_mode": "camera_motion", "motion": {"required": True, "purpose": "把视线从页面标题带到按钮", "frames": paths}}]})
            self.assertEqual(report["result"], "pass")
            bad = check({"shots": [{"id": "S02", "intent": "把注意力带到按钮", "visual_mode": "camera_motion", "motion": {"required": True, "purpose": "把视线从页面标题带到按钮", "frames": paths[:3]}}]})
            self.assertEqual(bad["result"], "fail")

    def test_declared_motion_requires_a_viewing_purpose(self):
        report = check({
            "shots": [{
                "id": "S02",
                "intent": "把注意力带到按钮",
                "visual_mode": "camera_motion",
                "motion": {"required": True, "frames": ["a", "b", "c", "d"]},
            }]
        })
        self.assertEqual(report["result"], "fail")
        self.assertEqual(report["violations"][0]["code"], "motion_purpose_missing")

    def test_crisp_ui_zoompan_requires_subpixel_or_supersampled_render(self):
        unsafe = check({
            "shots": [{
                "id": "S03",
                "intent": "让观众读清页面结果",
                "implementation": {"source_class": "crisp_ui", "render_method": "ffmpeg_zoompan"},
            }]
        })
        self.assertEqual(unsafe["result"], "fail")
        self.assertEqual(unsafe["violations"][0]["code"], "crisp_ui_zoompan_unsafe")

        safe = check({
            "shots": [{
                "id": "S03",
                "intent": "让观众读清页面结果",
                "implementation": {"source_class": "crisp_ui", "render_method": "supersampled", "supersampled": True},
            }]
        })
        self.assertEqual(safe["result"], "pass")

    def test_repeated_container_is_a_review_warning_not_a_forced_rotation(self):
        report = check({
            "shots": [
                {"id": "S04", "intent": "建立问题", "container_id": "spotlight-cutout"},
                {"id": "S05", "intent": "推进问题", "container_id": "spotlight-cutout"},
            ]
        })
        self.assertEqual(report["result"], "pass")
        self.assertEqual(report["warnings"][0]["code"], "repetition_review")


class CircleAspectTests(unittest.TestCase):
    def test_round_mask_on_square_crop_passes(self):
        draft = {"materials": {"videos": [{"id": "v1", "crop": {"width": 1440, "height": 1440}}]}, "tracks": [{"segments": [{"material_id": "v1", "common_mask": {"roundCorner": 1}}]}]}
        violations, pending = circle_aspect_gate(draft)
        self.assertEqual(violations, [])
        self.assertEqual(pending, [])

    def test_round_mask_on_four_three_crop_fails(self):
        draft = {"materials": {"videos": [{"id": "v1", "crop": {"width": 1920, "height": 1440}}]}, "tracks": [{"segments": [{"material_id": "v1", "common_mask": {"roundCorner": 1}}]}]}
        violations, pending = circle_aspect_gate(draft)
        self.assertEqual(len(violations), 1)
        self.assertEqual(pending, [])
