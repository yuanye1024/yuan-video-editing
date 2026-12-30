import json
import math
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

from tests.creative_fixtures import make_project, screen

ROOT = Path(__file__).parents[1]
SCRIPTS = ROOT / "scripts"


def _write_sine_wav(path, freq_hz, amp=0.5, duration=0.25, sr=48000):
    n = int(sr * duration)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            val = int(max(-1.0, min(1.0, amp * math.sin(2.0 * math.pi * freq_hz * i / sr))) * 32767)
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


class AudioRedlineGateTests(unittest.TestCase):
    def test_warm_sfx_passes_and_landing_not_false_positive(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "landing_pop.wav"
            _write_sine_wav(p, freq_hz=1000.0, amp=0.4)
            manifest = Path(td) / "sfx.json"
            manifest.write_text(json.dumps({"duration_sec": 60.0, "events": [{"time": 2.0, "shot": "S01", "file": str(p)}]}))
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_audio_redlines.py"), "--media", str(p), "--sfx-manifest", str(manifest)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["result"], "pass")
            self.assertLess(out["checks"]["sfx_files"][0]["centroid_hz"], 1500.0)

    def test_forbidden_ding_and_high_frequency_centroid_fail(self):
        with tempfile.TemporaryDirectory() as td:
            ding = Path(td) / "ding_500ms.wav"
            harsh = Path(td) / "innocent_tone.wav"
            _write_sine_wav(ding, freq_hz=1200.0, amp=0.3)
            _write_sine_wav(harsh, freq_hz=6500.0, amp=0.3)
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_audio_redlines.py"), "--sfx-files", str(ding), str(harsh)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            out = json.loads(proc.stdout)
            codes = {v["code"] for v in out["violations"]}
            self.assertIn("forbidden_sfx_name", codes)
            self.assertIn("harsh_high_frequency_sfx", codes)

    def test_density_and_true_peak_violations_fail(self):
        with tempfile.TemporaryDirectory() as td:
            hot = Path(td) / "hot_mix.wav"
            _write_sine_wav(hot, freq_hz=900.0, amp=0.99, duration=0.4)
            events = [{"time": i * 2.0, "shot": f"S{i:02d}", "file": str(hot)} for i in range(1, 16)]
            manifest = Path(td) / "dense.json"
            manifest.write_text(json.dumps({"duration_sec": 30.0, "events": events}))
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_audio_redlines.py"), "--media", str(hot), "--sfx-manifest", str(manifest), "--density-policy", "fail"],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            out = json.loads(proc.stdout)
            codes = {v["code"] for v in out["violations"]}
            self.assertIn("sfx_density_exceeded", codes)
            self.assertIn("true_peak_exceeded", codes)

    def test_density_warns_by_default_and_clusters_action_layers(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "warm.wav"
            _write_sine_wav(p, freq_hz=900.0, amp=0.2)
            events = [
                {"time": 1.00, "shot": "S01", "event_group": "tap", "file": str(p)},
                {"time": 1.08, "shot": "S01", "event_group": "tap", "file": str(p)},
                {"time": 1.12, "shot": "S01", "event_group": "tap", "file": str(p)},
            ]
            manifest = Path(td) / "clustered.json"
            manifest.write_text(json.dumps({"duration_sec": 1.0, "events": events}))
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_audio_redlines.py"), "--sfx-manifest", str(manifest)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["checks"]["sfx_density_units"], 1)
            self.assertEqual(out["checks"]["sfx_density_policy"], "warn")


class SubtitleRedlineGateTests(unittest.TestCase):
    def test_valid_verbatim_and_safe_band_pass(self):
        with tempfile.TemporaryDirectory() as td:
            ref = Path(td) / "voice.srt"
            ref.write_text(
                "1\n00:00:00,200 --> 00:00:01,800\n今天聊聊导演和剪辑怎么分工。\n\n"
                "2\n00:00:02,000 --> 00:00:03,600\n先把前五秒钩子做扎实。\n",
                encoding="utf-8",
            )
            render = Path(td) / "render.json"
            render.write_text(json.dumps({
                "canvas": [1920, 1440],
                "items": [
                    {"index": 1, "start": 0.2, "end": 1.8, "text": "今天聊聊导演和剪辑怎么分工", "y_top": 1173, "y_bottom": 1257, "width_px": 760, "x_left": 580, "x_right": 1340},
                    {"index": 2, "start": 2.0, "end": 3.6, "text": "先把前五秒钩子做扎实", "y_top": 1173, "y_bottom": 1257, "width_px": 620, "x_left": 650, "x_right": 1270},
                ],
            }, ensure_ascii=False))
            clear = Path(td) / "clear.json"
            clear.write_text(json.dumps([{"start": 4.0, "end": 6.5, "label": "look_segment"}]))
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_subtitles.py"), "--render", str(render), "--ref-srt", str(ref), "--clear-ranges", str(clear)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["result"], "pass")

    def test_verbatim_drift_unsafe_y_wrap_and_clear_intrusion_fail(self):
        with tempfile.TemporaryDirectory() as td:
            ref = Path(td) / "voice.srt"
            ref.write_text("1\n00:00:00,000 --> 00:00:02,000\n其实这个功能真的非常实用啊\n", encoding="utf-8")
            render = Path(td) / "bad.json"
            render.write_text(json.dumps({
                "canvas": [1920, 1440],
                "items": [
                    {"index": 1, "start": 0.0, "end": 2.0, "text": "这个功能\n非常实用", "y_top": 1268, "y_bottom": 1352, "width_px": 1220},
                ],
            }, ensure_ascii=False))
            clear = Path(td) / "clear.json"
            clear.write_text(json.dumps([{"start": 1.5, "end": 3.0, "label": "look_segment"}]))
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_subtitles.py"), "--render", str(render), "--ref-srt", str(ref), "--clear-ranges", str(clear)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            codes = {v["code"] for v in json.loads(proc.stdout)["violations"]}
            self.assertIn("verbatim_mismatch", codes)
            self.assertIn("multiline_wrap_forbidden", codes)
            self.assertIn("outside_safe_band_y", codes)
            self.assertIn("line_too_wide_px", codes)
            self.assertIn("clear_zone_intrusion", codes)


class ProductionGateAndEvolveTests(unittest.TestCase):
    def _base_state(self):
        return {
            "phase": "edit",
            "version": "T099-v1",
            "approved": ["style:light-editorial"],
            "protected": ["S01"],
            "authorization": {"editable": ["S02"], "forbidden": ["S01"]},
            "open_risks": [],
            "next_action": ["render"],
            "gates": {
                "style_confirmed": {"confirmed": True, "evidence": "yuan: 用浅色杂志风", "artifact": "style:light-editorial"},
                "storyboard_confirmed": {"confirmed": True, "evidence": "yuan: 分镜过", "artifact": "STORYBOARD.md"},
                "keyframe_sample_confirmed": {"confirmed": True, "evidence": "yuan: 定样确认", "artifact": "board_v1.html"},
            },
        }

    def test_three_unconfirmed_and_opening_sample_gates(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            state = self._base_state()
            make_project(p, state)
            state["gates"]["creative_review_confirmed"] = {"confirmed": False, "evidence": "", "artifact": ""}
            p.write_text(json.dumps(state, ensure_ascii=False))
            # Creative review is a separate gate from technical keyframe confirmation.
            r1 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "gate", str(p), "--target", "batch_production"], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 1, r1.stdout + r1.stderr)
            self.assertEqual(json.loads(r1.stdout)["missing_gates"][0]["gate"], "creative_review_confirmed")
            state["gates"]["creative_review_confirmed"] = {"confirmed": True, "evidence": "yuan: 去字反证通过", "artifact": "creative_review_v1.json"}
            p.write_text(json.dumps(state, ensure_ascii=False))
            forged = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "gate", str(p)],
                                    capture_output=True, text=True)
            self.assertEqual(forged.returncode, 1)
            self.assertIn("creative_review_confirmed", forged.stdout)
            state["gates"].pop("creative_review_confirmed")
            p.write_text(json.dumps(state, ensure_ascii=False))
            screen(p)
            r1b = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "gate", str(p), "--target", "batch_production"], capture_output=True, text=True)
            self.assertEqual(r1b.returncode, 0, r1b.stdout + r1b.stderr)
            # Full expansion blocks without opening_sample_confirmed
            r2 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "gate", str(p), "--target", "full_expansion"], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
            self.assertEqual(json.loads(r2.stdout)["missing_gates"][0]["gate"], "opening_sample_confirmed")
            # Missing evidence blocks batch production
            state["gates"]["keyframe_sample_confirmed"]["evidence"] = ""
            p.write_text(json.dumps(state, ensure_ascii=False))
            r3 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "gate", str(p), "--target", "batch_production"], capture_output=True, text=True)
            self.assertEqual(r3.returncode, 1, r3.stdout + r3.stderr)
            # All 4 confirmed passes full expansion
            state["gates"]["keyframe_sample_confirmed"]["evidence"] = "yuan: 定样确认"
            state["gates"]["opening_sample_confirmed"] = {"confirmed": True, "evidence": "yuan: 开头通过可扩全片", "range": "00:00-00:31"}
            p.write_text(json.dumps(state, ensure_ascii=False))
            r4 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "gate", str(p), "--target", "full_expansion"], capture_output=True, text=True)
            self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)

    def test_creative_replan_required_blocks_until_new_director_basis_is_confirmed(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            state = self._base_state()
            make_project(p, state)
            state["creative_replan_required"] = True
            p.write_text(json.dumps(state, ensure_ascii=False))
            blocked = subprocess.run(
                [sys.executable, str(SCRIPTS / "validate_state.py"), "gate", str(p), "--target", "batch_production"],
                capture_output=True, text=True,
            )
            self.assertEqual(blocked.returncode, 1, blocked.stdout + blocked.stderr)
            report = json.loads(blocked.stdout)
            self.assertIn("creative_replan_confirmed", {item["gate"] for item in report["missing_gates"]})

            state["gates"]["creative_replan_confirmed"] = {
                "confirmed": True,
                "evidence": "yuan: 风格变化后重新确认导演方案",
                "artifact": "plan.json",
                "basis": state["plan_basis"],
            }
            p.write_text(json.dumps(state, ensure_ascii=False))
            screen(p)
            passed = subprocess.run(
                [sys.executable, str(SCRIPTS / "validate_state.py"), "gate", str(p), "--target", "batch_production"],
                capture_output=True, text=True,
            )
            self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)

    def test_source_gap_blocks_until_material_or_explicit_redesign_is_recorded(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            state = self._base_state()
            make_project(p, state)
            state["source_gaps"] = ["S03: missing real marketing-cost evidence"]
            p.write_text(json.dumps(state, ensure_ascii=False))
            blocked = subprocess.run(
                [sys.executable, str(SCRIPTS / "validate_state.py"), "gate", str(p), "--target", "batch_production"],
                capture_output=True, text=True,
            )
            self.assertEqual(blocked.returncode, 1, blocked.stdout + blocked.stderr)
            report = json.loads(blocked.stdout)
            self.assertIn("source_gap_resolved", {item["gate"] for item in report["missing_gates"]})

            state["gates"]["source_gap_resolved"] = {
                "confirmed": True,
                "evidence": "yuan: 已补真实对比素材",
                "artifact": "source_manifest_v2.json",
                "basis": state["source_gaps"],
            }
            p.write_text(json.dumps(state, ensure_ascii=False))
            screen(p)
            passed = subprocess.run(
                [sys.executable, str(SCRIPTS / "validate_state.py"), "gate", str(p), "--target", "batch_production"],
                capture_output=True, text=True,
            )
            self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)

    def test_evolve_retro_blocks_blind_append_and_enforces_routing(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "retro.json"
            # Execution miss trying to only add/merge prose must fail
            bad_miss = {
                "issue": "漏检高频刺耳音效",
                "trigger": "edit_dissatisfaction",
                "cause": "not_executed",
                "root_cause": "execution_miss",
                "target_role": "yuan-video-editing",
                "absorption_action": "merge_into_existing_clause",
                "scope": "cross_project",
                "evidence": ["T071 audio feedback"],
                "destination": "stage_card",
                "status": "proposed",
            }
            p.write_text(json.dumps(bad_miss, ensure_ascii=False))
            r1 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "retro", str(p)], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 2)

            # Promoting execution_miss to machine check passes
            good_miss = dict(bad_miss, target_role="harness_script", absorption_action="promote_to_machine_check", destination="machine_gate")
            p.write_text(json.dumps(good_miss, ensure_ascii=False))
            r2 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "retro", str(p)], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stderr)

            # Concrete breakdown pattern misrouted to director fails; routed to visual library passes
            bad_pattern = {
                "issue": "纯黑瞬切居中圆窗缩远招式",
                "trigger": "sample_breakdown",
                "cause": "tool_gap",
                "root_cause": "concrete_pattern_asset",
                "target_role": "yuan-director",
                "absorption_action": "merge_into_existing_clause",
                "scope": "cross_project",
                "evidence": ["sample2 S14"],
                "destination": "director_skill",
                "status": "proposed",
            }
            p.write_text(json.dumps(bad_pattern, ensure_ascii=False))
            r3 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "retro", str(p)], capture_output=True, text=True)
            self.assertEqual(r3.returncode, 2)

            good_pattern = dict(bad_pattern, target_role="yuan-visual-library", absorption_action="store_as_library_asset", destination="visual_library")
            p.write_text(json.dumps(good_pattern, ensure_ascii=False))
            r4 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "retro", str(p)], capture_output=True, text=True)
            self.assertEqual(r4.returncode, 0, r4.stderr)

            # 3-layer root-cause governance: execution_miss cannot use redline_or_principle,
            # but can be fixed via structure_and_workflow (redesign_workflow_or_architecture) or script_control
            bad_layer = dict(good_miss, fix_layer="redline_or_principle")
            p.write_text(json.dumps(bad_layer, ensure_ascii=False))
            r5 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "retro", str(p)], capture_output=True, text=True)
            self.assertEqual(r5.returncode, 2)

            good_struct = dict(
                bad_miss,
                fix_layer="structure_and_workflow",
                absorption_action="redesign_workflow_or_architecture",
                destination="stage_card",
            )
            p.write_text(json.dumps(good_struct, ensure_ascii=False))
            r6 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "retro", str(p)], capture_output=True, text=True)
            self.assertEqual(r6.returncode, 0, r6.stderr)

            good_script = dict(good_miss, fix_layer="script_control")
            p.write_text(json.dumps(good_script, ensure_ascii=False))
            r7 = subprocess.run([sys.executable, str(SCRIPTS / "validate_state.py"), "retro", str(p)], capture_output=True, text=True)
            self.assertEqual(r7.returncode, 0, r7.stderr)

    def test_evolve_card_and_manifest_registered(self):
        card = (ROOT / "cards/evolve.md").read_text()
        for sec in ("## 输入", "## 读取边界", "## 必须完成", "## 输出", "## 放行条件", "## 停止条件"):
            self.assertIn(sec, card)
        for phrase in ("先列完整问题账单", "结构与流程优化", "脚本控制", "最小红线或判断原则"):
            self.assertIn(phrase, card)
        from scripts.context_manifest import build
        m = build("evolve")
        self.assertIn("cards/evolve.md", "\n".join(x["path"] for x in m["modules"]))

    def test_motion_and_engineering_manifests_are_separate(self):
        from scripts.context_manifest import build
        motion = "\n".join(x["path"] for x in build("motion_design")["modules"])
        engineering = "\n".join(x["path"] for x in build("engineering")["modules"])
        self.assertIn("cards/motion_design.md", motion)
        self.assertNotIn("cards/director.md", motion)
        self.assertNotIn("scripts/README.md", engineering)
        self.assertIn("cards/edit.md", engineering)
        self.assertNotIn("cards/motion_design.md", engineering)
