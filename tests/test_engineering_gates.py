import json
import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.check_audience_text import inspect as inspect_text
from scripts.check_delivery_consistency import check as check_consistency
from scripts.check_timeline_assets import check as check_assets
from scripts.check_transparency import inspect as inspect_alpha
from scripts.compare_review_runs import compare
from scripts.validate_state import check_gate, verify_engineering_checks
from tests.creative_fixtures import make_project


ROOT = Path(__file__).resolve().parents[1]


class EngineeringGateTests(unittest.TestCase):
    def _rgba_movie(self, root, premultiply):
        from PIL import Image
        source = root / ("premul.png" if premultiply else "straight.png")
        Image.new("RGBA", (2, 1), (255, 85, 34, 15)).save(source)
        movie = root / ("premul.mov" if premultiply else "straight.mov")
        vf = "format=rgba,premultiply=inplace=1" if premultiply else "format=rgba"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", str(source),
                        "-frames:v", "1", "-vf", vf, "-c:v", "prores_ks", "-profile:v", "4444",
                        "-pix_fmt", "yuva444p10le", str(movie)], check=True)
        return movie

    def test_prores_premultiplied_alpha_gate(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertEqual(inspect_alpha(self._rgba_movie(root, False))["result"], "fail")
            self.assertEqual(inspect_alpha(self._rgba_movie(root, True))["result"], "pass")

    def test_placeholder_and_frame_truncation_gate(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            white, black = root / "white.mp4", root / "black.mp4"
            for color, path in (("white", white), ("black", black)):
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                                f"color={color}:size=16x16:rate=10:duration=1", "-c:v", "libx264", str(path)], check=True)
            good = check_assets({"clips": [{"id": "S01", "path": str(white), "target_frames": 10}]})
            self.assertEqual(good["result"], "pass")
            bad = check_assets({"clips": [
                {"id": "S01", "path": str(black), "target_frames": 10},
                {"id": "S02", "path": str(white), "target_frames": 2},
            ]})
            self.assertEqual(bad["result"], "fail")
            codes = {f["code"] for item in bad["clips"] for f in item.get("findings", [])}
            self.assertIn("unexpected_dark_material", codes)
            self.assertIn("frame_count_mismatch", codes)

    def test_audience_text_gate_rejects_internal_words_and_binds_report(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "visible.json"
            source.write_text(json.dumps({"text": "00 痛点破题"}, ensure_ascii=False))
            report = inspect_text(source)
            self.assertEqual(report["result"], "fail")
            source.write_text(json.dumps({"text": "00 找到合适达人"}, ensure_ascii=False))
            clean = inspect_text(source)
            self.assertEqual(clean["result"], "pass")
            self.assertNotEqual(clean["source_sha256"], report["source_sha256"])
            source.write_text(json.dumps({"text": "实测真实界面"}, ensure_ascii=False))
            self.assertEqual(inspect_text(source)["result"], "pass")

    def test_mp4_jianying_consistency_needs_same_source_and_same_frames(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            a, b = root / "a.png", root / "b.png"
            Image.new("RGBA", (2, 2), (5, 10, 15, 255)).save(a)
            Image.new("RGBA", (2, 2), (5, 10, 15, 255)).save(b)
            mp4 = root / "mp4.json"
            draft = root / "draft.json"
            source = "a" * 64
            mp4.write_text(json.dumps({"result": "pass", "sha256": "b" * 64, "render_source_sha256": source}))
            draft.write_text(json.dumps({"result": "pass", "mp4_sha256": "b" * 64, "render_source_sha256": source}))
            report = check_consistency(mp4, draft, [{"frame": 0, "mp4": str(a), "jianying": str(b)}])
            self.assertEqual(report["result"], "pass")
            draft.write_text(json.dumps({"result": "pass", "mp4_sha256": "b" * 64, "render_source_sha256": "c" * 64}))
            self.assertEqual(check_consistency(mp4, draft, [{"frame": 0, "mp4": str(a), "jianying": str(b)}])["result"], "fail")

    def test_delivery_consistency_can_simulate_premultiplied_overlay(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            background = root / "background.png"
            overlay = root / "overlay.png"
            expected = root / "expected.png"
            Image.new("RGB", (1, 1), (100, 100, 100)).save(background)
            Image.new("RGBA", (1, 1), (20, 10, 0, 128)).save(overlay)
            Image.new("RGBA", (1, 1), (70, 60, 50, 255)).save(expected)
            source = "a" * 64
            mp4 = root / "mp4.json"
            draft = root / "draft.json"
            mp4.write_text(json.dumps({"result": "pass", "sha256": "b" * 64, "render_source_sha256": source}))
            draft.write_text(json.dumps({"result": "pass", "mp4_sha256": "b" * 64, "render_source_sha256": source}))
            report = check_consistency(mp4, draft, [{"frame": 0, "mp4": str(expected), "overlay": str(overlay),
                                                     "background": str(background), "mode": "premultiplied"}], threshold=1.0)
            self.assertEqual(report["result"], "pass")

    def test_review_ab_reports_measurement_without_claiming_causality(self):
        before = {"status": "pass", "ranges": [{"status": "pending"}],
                  "checks": {"narrative": {"status": "pending"}}}
        after = {"status": "pass", "ranges": [{"status": "pass"}],
                 "checks": {"narrative": {"status": "pass"}}}
        report = compare(before, after)
        self.assertEqual(report["result"], "measured")
        self.assertIn("不证明创意质量因果", report["interpretation"])

    def test_production_gate_requires_engineering_and_audience_receipts(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "state.json"
            state = {
                "phase": "edit", "version": "test-v1", "approved": [], "protected": [],
                "authorization": {"editable": [], "forbidden": []}, "open_risks": [],
                "next_action": ["render"], "gates": {
                    "style_confirmed": {"confirmed": True, "evidence": "ok", "artifact": "style"},
                    "storyboard_confirmed": {"confirmed": True, "evidence": "ok", "artifact": "story"},
                    "keyframe_sample_confirmed": {"confirmed": True, "evidence": "ok", "artifact": "key"},
                },
            }
            make_project(path, state)
            state["gates"].pop("engineering_confirmed")
            path.write_text(json.dumps(state))
            report = check_gate(state, "batch_production", path)
            self.assertIn("engineering_confirmed", {x["gate"] for x in report["missing_gates"]})

    def test_engineering_report_hash_cannot_be_reused_after_replacement(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report_path = root / "alpha.json"
            asset = root / "asset.mov"
            asset.write_bytes(b"asset")
            report_path.write_text(json.dumps({"result": "pass", "assets": [{
                "path": str(asset), "result": "pass", "sha256": hashlib.sha256(b"asset").hexdigest(),
                "low_alpha_pixels": 100}]}))
            state = {"engineering_checks": {"alpha": {
                "applicable": True,
                "report": "alpha.json",
                "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
            }, **{name: {"applicable": False, "reason": "standalone test video"} for name in ("timeline_assets", "jianying", "delivery_consistency")}}}
            self.assertEqual(verify_engineering_checks(state, root)["alpha"], "pass")
            asset.write_bytes(b"replacement")
            with self.assertRaisesRegex(ValueError, "stale alpha"):
                verify_engineering_checks(state, root)
            report_path.write_text(json.dumps({"result": "fail"}))
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                verify_engineering_checks(state, root)

    def test_planned_slots_require_independent_length_and_dark_reason(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "clip.mp4"
            path.write_bytes(b"content")
            row = {"id": "shot", "path": str(path)}
            with self.assertRaisesRegex(ValueError, "target_frames"):
                check_assets({"clips": [row]})
            row.update(target_frames=10, allow_dark=True)
            with self.assertRaisesRegex(ValueError, "dark_reason"):
                check_assets({"clips": [row]})
            row["dark_reason"] = "black background under type"
            draft = dict(fps=10, materials={"videos": [dict(id="m", path=str(path))]},
                         tracks=[dict(type="video", segments=[dict(material_id="m",
                            source_timerange=dict(start=0, duration=1000000),
                            target_timerange=dict(start=0, duration=800000))])])
            with patch("scripts.check_timeline_assets._measure", return_value=[0.0]*10):
                wrong = check_assets({"clips": [row]}, draft)
                self.assertEqual(wrong["clips"][0]["findings"][0]["code"], "slot_range_mismatch")
                draft["tracks"][0]["segments"][0]["target_timerange"]["duration"] = 1000000
                self.assertEqual(check_assets({"clips": [row]}, draft)["result"], "pass")
                row["expected_sha256"] = "0" * 64
                self.assertEqual(check_assets({"clips": [row]}, draft)["result"], "fail")

    def test_template_terms_and_timeline_annotations_are_distinct(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "template.html"
            source.write_text("// 第三步揭晓\n<!--录屏脱敏-->\n<span>概念示意</span>")
            self.assertEqual(inspect_text(source)["result"], "pass")
            source.write_text("<div>概念示意 · 第三步揭晓 · 脱敏公开邮箱</div>")
            self.assertEqual(len(inspect_text(source)["matches"]), 2)
            source = Path(td) / "draft.json"
            source.write_text(json.dumps({"time_marks":{"title":"痛点破题"}, "texts":[
                {"content":json.dumps({"text":"实测结果"}, ensure_ascii=False)}]}))
            self.assertEqual(inspect_text(source)["result"], "pass")

    def test_comparing_pixels_without_historical_build_hash_stays_pending(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            a, b = root / "a.png", root / "b.png"
            for path in (a,b):
                Image.new("RGB",(3,3),(1,1,1)).save(path)
            media, snap = root / "media.json", root / "snap.json"
            for path in (media,snap):
                path.write_text(json.dumps({"result":"pass"}))
            pair = [{"frame": 0, "mp4":str(a), "jianying":str(b)}]
            report = check_consistency(media,snap,pair)
            self.assertEqual(report["result"], "pending")
            self.assertEqual(report["frames"][0]["mae"], 0)
            Image.new("RGB",(3,3),(4,4,4)).save(b)
            self.assertEqual(check_consistency(media,snap,pair)["result"], "fail")

    def test_dual_delivery_checks_real_draft_media_and_screened_mp4(self):
        from PIL import Image
        from scripts.snapshot_jianying import snapshot
        from scripts.validate_state import file_sha
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            clip = root / "clip.mp4"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "color=white:size=16x16:rate=10:duration=1", "-c:v", "libx264", str(clip)], check=True)
            alpha = self._rgba_movie(root, True)
            frames = dict(start=0, duration=1000000)
            draft = dict(fps=10, tracks=[
                dict(id=k,name=k,type="video",segments=[
                    dict(id=k+"-slot", material_id=k, source_timerange=frames, target_timerange=frames)])
                for k in ("V1","V2")],
                materials=dict(videos=[dict(id="V1",path=str(clip)),dict(id="V2",path=str(alpha))]))
            manifest = dict(clips=[dict(id="first",path=str(clip),target_frames=10)])
            def save(name, data):
                path = root / (name + ".json")
                path.write_text(json.dumps(data))
                return path
            draft_path = save("draft",draft)
            manifest_path = save("manifest",manifest)
            slots = check_assets(manifest,draft)
            slots.update(manifest=str(manifest_path),manifest_sha256=file_sha(manifest_path),
                         draft_sha256=file_sha(draft_path))
            source = "a"*64
            media = save("media",dict(result="pass",sha256=file_sha(clip),render_source_sha256=source))
            reports = dict(jianying=save("snapshot",snapshot(draft,source,file_sha(clip))),
                           alpha=save("alpha",dict(result="pass",assets=[inspect_alpha(alpha)])),
                           timeline_assets=save("timeline",slots))
            left, right = root/"left.png", root/"right.png"
            for path in (left,right):
                Image.new("RGB",(2,2),"white").save(path)
            pair = [dict(frame=0,mp4=str(left),jianying=str(right))]
            reports["delivery_consistency"] = save("pair",check_consistency(media,reports["jianying"],pair))
            state = dict(jianying_draft=str(draft_path),creative_review=dict(video=str(clip)),
                         engineering_checks={name:dict(applicable=True, report=str(path), report_sha256=file_sha(path))
                                             for name,path in reports.items()})
            self.assertEqual(set(verify_engineering_checks(state,root).values()), {"pass"})
            state["creative_review"]["video"] = str(alpha)
            with self.assertRaisesRegex(ValueError,"screened movie"):
                verify_engineering_checks(state,root)
            alpha.write_bytes(b"new revision")
            with self.assertRaisesRegex(ValueError,"linked media changed"):
                verify_engineering_checks(state,root)
