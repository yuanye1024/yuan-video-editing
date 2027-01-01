"""neon_pilot.py 脱敏合成夹具回归用例（不访问任何真实媒体或私有路径）。"""

import importlib.util
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts" / "neon_pilot.py"
SPEC = importlib.util.spec_from_file_location("neon_pilot_under_test", SCRIPT)
np_mod = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(np_mod)


class NeonPilotUnitTests(unittest.TestCase):
    def test_timecode_and_overlap(self):
        self.assertAlmostEqual(np_mod.tc_to_s("04:22.64"), 262.64)
        self.assertAlmostEqual(np_mod.tc_to_s("00:01:02.50"), 62.5)
        self.assertAlmostEqual(np_mod.overlap_s(0.5, 3.5, 2.0, 5.0), 1.5)
        self.assertEqual(np_mod.overlap_s(0.5, 3.5, 4.0, 5.0), 0.0)

    def test_parse_transcript_md_with_explicit_section_boundary(self):
        md = """# 合成逐字稿

## 1.2 逐句建档

| 时间码 | 标签 | 逐字稿原文 |
|---|---|---|
| 00:00.00–00:04.32 | 钩子 | 合成测试句甲。 |
| 00:04.32–00:08.64 | 反差 | 合成测试句乙。 |

*00:31.12–00:33.76 章节过场动画：Part.01 准备工作（对应停顿 32.25–33.95，1.70 s）*

### 1.3 校读说明

| 时间码 | 标签 | 逐字稿原文 |
|---|---|---|
| 00:00.00–00:01.00 | 不应解析 | 越过边界的句子 |
"""
        sents, cards = np_mod.parse_transcript_md(md)
        self.assertEqual(len(sents), 2)
        self.assertEqual(sents[0]["text"], "合成测试句甲。")
        self.assertAlmostEqual(sents[1]["end_s"], 8.64)
        self.assertEqual(len(cards), 1)
        self.assertAlmostEqual(cards[0]["pause_s"][0], 32.25)
        self.assertTrue(all("不应解析" not in s["tag"] for s in sents))

    def test_extract_clip_transcript_honest_gaps(self):
        sents = [
            {"start_s": 0.0, "end_s": 4.32, "tag": "钩子", "text": "合成句甲。", "source_section": "§1.2"},
            {"start_s": 10.0, "end_s": 12.0, "tag": "方法", "text": "合成句乙。", "source_section": "§1.2"},
        ]
        cards = [
            {"start_s": 31.12, "end_s": 33.76, "text": "章节卡", "pause_s": [32.25, 33.95], "source_section": "§1.2"}
        ]
        inside = np_mod.extract_clip_transcript({"start_s": 0.5, "duration_s": 3.0}, sents, cards)
        self.assertTrue(inside["has_transcript"])
        self.assertEqual(inside["verbatim_in_window"], "合成句甲。")
        self.assertIn("逐字起止未标定", inside["gap_or_caveat"])
        gap = np_mod.extract_clip_transcript({"start_s": 5.0, "duration_s": 2.0}, sents, cards)
        self.assertFalse(gap["has_transcript"])
        self.assertIsNone(gap["verbatim_in_window"])
        self.assertIn("如实留缺口", gap["gap_or_caveat"])
        card = np_mod.extract_clip_transcript({"start_s": 31.0, "duration_s": 2.0}, sents, cards)
        self.assertIsNone(card["verbatim_in_window"])
        self.assertEqual(len(card["chapter_card_records"]), 1)

    def test_parse_shot_index_and_sfx_map_synthetic(self):
        manual = """## 维度 8：音效

### 8.2 高频微音效映射表

| 视觉动作 | 对应 SFX 类型 | 典型时间点 |
|---|---|---|
| 合成弹出 | 水滴 pop | `00:01`、`03:09` |

## 维度 9：其他

## 维度 10：逐段总索引表

| 时间码 | 章节 | 画面形态 & 核心效果 | 构图模式 |
|---|---|---|---|
| `00:00–00:04` | Hook | 合成巨字 | 全屏 MG |
| `04:22–04:55` | P2 | 合成提示词卡 | Mode B |

## 维度 11：收尾
"""
        shots = np_mod.parse_shot_index_md(manual)
        self.assertEqual(len(shots), 2)
        self.assertAlmostEqual(shots[1]["start_s"], 262.0)
        self.assertEqual(shots[0]["mode"], "全屏 MG")
        sfx = np_mod.parse_sfx_map_md(manual)
        self.assertEqual(len(sfx), 1)
        self.assertEqual(np_mod.parse_sfx_timecodes(sfx[0]["timecodes"]), [1.0, 189.0])

    def test_detect_audio_onsets_on_synthetic_bursts(self):
        rate = np_mod.AUDIO_RATE
        audio = np.zeros(rate, dtype=np.float32)
        audio[int(0.20 * rate):int(0.28 * rate)] = 0.35
        audio[int(0.60 * rate):int(0.68 * rate)] = 0.30
        onsets = np_mod.detect_audio_onsets(audio, 0.0, 1.0)
        times = [o["rel_t"] for o in onsets]
        self.assertTrue(any(abs(t - 0.20) <= 0.03 for t in times), times)
        self.assertTrue(any(abs(t - 0.60) <= 0.03 for t in times), times)
        self.assertTrue(all(o["frame_30fps"] >= 0 for o in onsets))

    def test_measure_visual_changes_on_synthetic_frames(self):
        a = np.zeros((np_mod.CLIP_H, np_mod.CLIP_W, 3), dtype=np.float32)
        b = np.full_like(a, 200.0)
        frames = np.stack([a] * 5 + [b] * 5)
        diffs = np_mod.frame_diff_series(frames)
        self.assertEqual(len(diffs), 9)
        res = np_mod.measure_visual_changes(diffs, np_mod.CLIP_FPS, 10.0)
        self.assertEqual(res["peaks_top"][0]["rel_t"], 0.5)
        self.assertGreaterEqual(res["max_diff"], 100.0)
        self.assertTrue(any(d["dwell_s"] >= 0.3 for d in res["low_change_dwell_segments"]))

    def test_build_full_film_bins_synthetic(self):
        audio = np.full(np_mod.AUDIO_RATE * 25, 0.05, dtype=np.float32)
        cuts = [2, 12, 22]
        diffs = [5.0] * 25
        bins = np_mod.build_full_film_bins(diffs, audio, 25.0, cuts, bin_s=10.0)
        self.assertEqual(len(bins), 3)
        self.assertEqual([b["cut_count"] for b in bins], [1, 1, 1])
        self.assertEqual([b["cut_density_per_min"] for b in bins], [6.0, 6.0, 12.0])
        self.assertTrue(all(math.isfinite(b["rms_mean_dbfs"]) for b in bins))

    def test_align_evidence_state_claim_boundary(self):
        clip = {"start_s": 0.5, "duration_s": 3.0}
        tr = {"speech_records": [{"start_s": 0.6, "end_s": 4.0, "text": "合成句"}]}
        visual = {"peaks_top": [{"rel_t": 0.1, "diff": 12.0}]}
        onsets = [{"rel_t": 0.12, "source_t": 0.62, "rise_db": 8.0}]
        ev = np_mod.align_evidence(clip, tr, visual, onsets)
        self.assertAlmostEqual(ev["events"][0]["nearest_onset_delta_s"], 0.02)
        self.assertIn("未做声源分离", ev["claim_boundary"])
        self.assertIn("不能判定为动作音效", ev["claim_boundary"])

    def test_render_chart_png_synthetic(self):
        audio = np.full(np_mod.AUDIO_RATE * 20, 0.05, dtype=np.float32)
        bins = np_mod.build_full_film_bins([10.0] * 20, audio, 20.0, [1, 11], bin_s=10.0)
        with tempfile.TemporaryDirectory() as td:
            np_mod.render_full_film_chart_png(Path(td), bins)
            data = (Path(td) / "full_film_charts.png").read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG"))
            self.assertGreater(len(data), 1000)

    def test_script_declares_proxy_boundary(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("禁止把代理量冒称", text)
        self.assertIn("parse_transcript_md", text)
        self.assertIn("detect_audio_onsets", text)
        self.assertNotIn("/Users/a13835548607", text)


if __name__ == "__main__":
    unittest.main()
