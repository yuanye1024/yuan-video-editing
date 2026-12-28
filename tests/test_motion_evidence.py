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
            report = check({"shots": [{"id": "S02", "intent": "把注意力带到按钮", "visual_mode": "camera_motion", "motion": {"required": True, "frames": paths}}]})
            self.assertEqual(report["result"], "pass")
            bad = check({"shots": [{"id": "S02", "intent": "把注意力带到按钮", "visual_mode": "camera_motion", "motion": {"required": True, "frames": paths[:3]}}]})
            self.assertEqual(bad["result"], "fail")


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
