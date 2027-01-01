"""Positive and negative synthetic CLI tests for scripts/revise_timeline.py."""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "revise_timeline.py"
FPS = 30


def us(frame: int) -> int:
    return int(round(frame * 1_000_000 / FPS))


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def save(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def codes(report: dict) -> set[str]:
    return {line.split("]", 1)[0][2:] for line in report["errors"]}


class ReviseTimelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.out = self.root / "out"
        self._build()

    def _build(self):
        materials = {
            "videos": [
                {"id": mid, "path": f"/synthetic/{mid}.mp4", "duration_us": us(120)}
                for mid in ("m_v1", "m_v2", "m_v3", "m_mask", "m_sub", "m_hl")
            ],
            "audios": [
                {"id": "m_a2", "path": "/synthetic/a2.wav", "duration_us": us(40)},
                {"id": "m_a2_alt", "path": "/synthetic/a2_alt.wav", "duration_us": us(40)},
                {"id": "m_a2_short", "path": "/synthetic/a2_short.wav", "duration_us": us(20)},
                {"id": "m_bgm", "path": "/synthetic/bgm.wav", "duration_us": us(120)},
                {"id": "rt_room", "path": "/synthetic/room_tone.wav", "duration_us": us(400)},
            ],
        }

        def seg(seg_id, mid, start, end, shot_id=None, **extra):
            row = {
                "id": seg_id,
                "material_id": mid,
                "target_timerange": {"start": us(start), "duration": us(end - start)},
                "source_timerange": {"start": us(start + 10), "duration": us(end - start)},
                "keyframes": [{"local_frame": 3, "value": {"scale": 1.2}}],
            }
            if shot_id is not None:
                row["shot_id"] = shot_id
            row.update(extra)
            return row

        self.draft = {
            "version": "v7-draft",
            "duration": us(720),
            "materials": materials,
            "tracks": [
                {
                    "id": "V1", "type": "video",
                    "segments": [
                        seg("v1", "m_v1", 600, 640, "S01"),
                        seg("v2", "m_v2", 640, 680, "S02"),
                        seg("v3", "m_v3", 680, 720, "S03"),
                    ],
                },
                {"id": "M1", "type": "mask", "segments": [seg("m2", "m_mask", 640, 680, "S02")]},
                {"id": "A1", "type": "audio", "segments": [seg("a2", "m_a2", 640, 680, "S02")]},
                {"id": "T1", "type": "subtitle", "segments": [seg("s2", "m_sub", 640, 680, "S02")]},
                {"id": "H1", "type": "highlight", "segments": [seg("h2", "m_hl", 640, 680, "S02")]},
                {"id": "BG", "type": "audio", "segments": [seg("bg1", "m_bgm", 0, 640, spanning=True)]},
            ],
        }
        self.execution = {
            "version": "v7",
            "shots": [
                {"id": "S01", "segment_id": "A", "word": "开始", "start_frame": 0, "end_frame": 40,
                 "placements": [{"id": "v1", "material_id": "m_v1", "frames": [0, 40]}]},
                {"id": "S02", "segment_id": "B", "word": "确认", "start_frame": 40, "end_frame": 80,
                 "placements": [
                     {"id": "v2", "material_id": "m_v2", "frames": [40, 80]},
                     {"id": "a2", "material_id": "m_a2", "frames": [40, 80]},
                 ]},
                {"id": "S03", "segment_id": "C", "word": "完成", "start_frame": 80, "end_frame": 120,
                 "placements": [{"id": "v3", "material_id": "m_v3", "frames": [80, 120]}]},
            ],
        }
        self.mapping = {
            "version": "v7",
            "fps": FPS,
            "sample": {"start_frame": 0, "end_frame": 120},
            "full": {"start_frame": 600, "end_frame": 720},
            "room_tone": {
                "material_id": "rt_room",
                "source_frame": 300,
                "frames": 12,
                "verified_in_original_recording": True,
                "evidence": "原录音实测房间底噪 300-312 帧",
            },
        }
        self.request = {
            "version": "v7",
            "sample_frame": 60,
            "word": "确认",
            "segment_id": "B",
            "shot_id": "S02",
            "mode": "variable_length",
            "at_sample_frame": 40,
            "insert_frames": 12,
            "manual_adjusted": True,
            "gap_fill": {"kind": "room_tone"},
            "required_track_kinds": ["video", "mask", "audio", "subtitle", "highlight"],
        }
        self.paths = {}
        self._save_all(pin_baseline=True)

    def _save_all(self, pin_baseline=False):
        for name, data in (("draft.json", self.draft), ("execution.json", self.execution),
                           ("mapping.json", self.mapping), ("request.json", self.request)):
            path = self.root / name
            save(path, data)
            self.paths[name] = path
        self.draft_sha = hashlib.sha256(self.paths["draft.json"].read_bytes()).hexdigest()
        if pin_baseline:
            self.execution["draft_sha256"] = self.draft_sha
            self.request["draft_sha256"] = self.draft_sha
            save(self.paths["execution.json"], self.execution)
            save(self.paths["request.json"], self.request)

    def run_cli(self, out=None):
        target = out or self.out
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT),
             "--execution", str(self.paths["execution.json"]),
             "--draft", str(self.paths["draft.json"]),
             "--mapping", str(self.paths["mapping.json"]),
             "--request", str(self.paths["request.json"]),
             "--out", str(target)],
            capture_output=True, text=True,
        )

    def report(self, out=None):
        proc = self.run_cli(out)
        try:
            return proc.returncode, json.loads(proc.stdout)
        except ValueError:
            self.fail(f"non-JSON CLI output: {proc.returncode} {proc.stdout} {proc.stderr}")

    def _segment(self, sid):
        for track in self.draft["tracks"]:
            for seg in track["segments"]:
                if seg["id"] == sid:
                    return seg
        raise KeyError(sid)

    def test_variable_length_shifts_all_subtracks_with_room_tone(self):
        code, report = self.report()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["result"], "pass")
        self.assertEqual(set(report["artifacts"]), {"patch.json", "report.json"})
        self.assertEqual(hashlib.sha256(self.paths["draft.json"].read_bytes()).hexdigest(), self.draft_sha)
        patch = json.loads((self.out / "patch.json").read_text())
        self.assertEqual(patch["insertion_frame"], 640)
        self.assertEqual(patch["insert_frames"], 12)
        all_entries = {row["id"]: row for row in patch["shifted_segments"]}
        shifts = {sid: row for sid, row in all_entries.items() if row["after_frames"] != row["before_frames"]}
        self.assertEqual(set(shifts), {"v2", "m2", "a2", "s2", "h2", "v3"})
        for sid, row in shifts.items():
            before, after = row["before_frames"], row["after_frames"]
            self.assertEqual(after[0] - before[0], 12, sid)
            self.assertEqual(after[1] - before[1], 12, sid)
            self.assertEqual(after[1] - after[0], before[1] - before[0], sid)
            self.assertEqual(row["after_timerange"]["duration"], row["before_timerange"]["duration"], sid)
            original = copy.deepcopy(self._segment(sid))
            original.pop("target_timerange")
            self.assertEqual(row["invariant_digest"], digest(original), sid)
        self.assertEqual(all_entries["v1"]["before_frames"], all_entries["v1"]["after_frames"])
        self.assertEqual(all_entries["bg1"]["before_frames"], all_entries["bg1"]["after_frames"])
        self.assertEqual(set(patch["target_group_ids"]), {"v2", "m2", "a2", "s2", "h2"})
        self.assertEqual(patch["gap_fill"]["target_frames"], [640, 652])
        self.assertEqual(patch["gap_fill"]["source_frames"], [300, 312])
        self.assertTrue(patch["gap_fill"]["verified_in_original_recording"])
        self.assertFalse(patch["gap_fill"]["synthesized"])
        self.assertEqual({row["role"] for row in patch["layered_materials"]}, {"shifted", "gap_fill"})
        self.assertEqual(report["covered_kinds"], ["audio", "highlight", "mask", "subtitle", "video"])

    def test_equal_length_delivers_only_backup_and_equal_frame_replacement(self):
        self.request.update(mode="equal_length", insert_frames=0,
                            replacements=[{"id": "a2", "material_id": "m_a2_alt"}],
                            gap_fill=None, required_track_kinds=[])
        self._save_all()
        code, report = self.report()
        self.assertEqual(code, 0, report)
        self.assertEqual(set(report["artifacts"]), {"backup.json", "replacement.json", "report.json"})
        self.assertEqual((self.out / "backup.json").read_bytes(), self.paths["draft.json"].read_bytes())
        replacement = json.loads((self.out / "replacement.json").read_text())
        self.assertEqual(len(replacement["replacements"]), 1)
        row = replacement["replacements"][0]
        self.assertEqual(row["before_frames"], row["after_frames"], [640, 680])
        self.assertEqual(row["before_material_id"], "m_a2")
        self.assertEqual(row["after_material_id"], "m_a2_alt")
        self.assertFalse(replacement["unchanged"])
        self.assertEqual(hashlib.sha256(self.paths["draft.json"].read_bytes()).hexdigest(), self.draft_sha)

    def test_manual_adjustment_requires_reread_and_never_full_rewrite(self):
        self.execution["draft_sha256"] = "stale-baseline"
        self._save_all()
        code, report = self.report()
        self.assertEqual(code, 2)
        self.assertIn("STALE_VERSION", codes(report))
        self.assertFalse(self.out.exists())
        self.request.update(re_read_confirmed=True)
        self._save_all()
        code, report = self.report()
        self.assertEqual(code, 0, report)
        self.assertEqual(set(report["artifacts"]), {"patch.json", "report.json"})
        self.request["full_rewrite"] = True
        self._save_all()
        code, report = self.report(out=self.root / "overwrite_out")
        self.assertEqual(code, 1)
        self.assertIn("OVERWRITE_TARGET", codes(report))
        self.assertFalse((self.root / "overwrite_out").exists())

    def test_rejections_leave_no_artifacts(self):
        cases = []

        def case(name, mutate, expected, exit_code=1):
            saved = (copy.deepcopy(self.execution), copy.deepcopy(self.draft),
                     copy.deepcopy(self.mapping), copy.deepcopy(self.request))
            mutate()
            self._save_all(pin_baseline=True)
            out = self.root / ("out_" + name)
            code, report = self.report(out)
            self.assertIn(expected, codes(report), (name, report))
            self.assertEqual(code, exit_code, (name, report))
            self.assertFalse(out.exists(), name)
            self.execution, self.draft, self.mapping, self.request = saved
            self._save_all()

        case("stale_version", lambda: self.request.update(version="v6"), "STALE_VERSION", 2)
        case("ambiguous_shot", lambda: (
            self.request.pop("sample_frame"),
            self.request.pop("shot_id"),
            self.execution["shots"].append(copy.deepcopy(self.execution["shots"][1])),
        ), "AMBIGUOUS_SHOT", 1)
        case("missing_segment", lambda: self.draft["tracks"][2]["segments"].clear(), "MISSING_SEGMENT", 2)
        case("unlinked_segment", lambda: self._segment("s2").pop("shot_id"), "UNLINKED_SEGMENT", 2)
        case("incomplete_group", lambda: self.request.update(required_track_kinds=["video", "transition"]), "INCOMPLETE_SHIFT_GROUP", 2)
        case("cross_boundary", lambda: self.request.update(at_sample_frame=60), "CROSS_BOUNDARY")
        case("placement_drift", lambda: self._segment("v2")["target_timerange"].update(start=us(641)), "PLACEMENT_DRIFT")
        case("no_room_tone", lambda: self.mapping.pop("room_tone"), "NO_ROOM_TONE_EVIDENCE", 2)
        case("equal_length_mismatch", lambda: (
            self.request.update(mode="equal_length", insert_frames=0, gap_fill=None,
                                replacements=[{"id": "a2", "material_id": "m_a2_short"}],
                                required_track_kinds=[]),
        ), "EQUAL_LENGTH_REQUIRED")
        case("missing_material", lambda: (
            self.request.update(mode="equal_length", insert_frames=0, gap_fill=None,
                                replacements=[{"id": "a2", "material_id": "m_missing"}],
                                required_track_kinds=[]),
        ), "MISSING_MATERIAL", 2)

    def test_overwrite_target_collision(self):
        # A draft named patch.json inside the output directory must never be overwritten.
        colliding = self.root / "collide"
        colliding.mkdir()
        (colliding / "patch.json").write_bytes(self.paths["draft.json"].read_bytes())
        source = colliding / "patch.json"
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPT),
             "--execution", str(self.paths["execution.json"]),
             "--draft", str(source),
             "--mapping", str(self.paths["mapping.json"]),
             "--request", str(self.paths["request.json"]),
             "--out", str(colliding)],
            capture_output=True, text=True,
        )
        report = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("OVERWRITE_TARGET", codes(report))
        self.assertEqual(source.read_bytes(), self.paths["draft.json"].read_bytes())


if __name__ == "__main__":
    unittest.main()
