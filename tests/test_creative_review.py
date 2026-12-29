import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jsonschema

from scripts.check_context import check
from scripts.check_creative_review import run
from scripts.context_checks import collect
from scripts.context_gate import decide
from scripts.context_manifest import build
from scripts.validate_state import check_gate
from tests.creative_fixtures import fill, make_project, observe, save, screen, session

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text())


class CreativeReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "state.json"
        self.qa = self.root / "qa"
        self.state = dict(phase="edit", version="test-v1", approved=["style"], protected=["logo"],
                          authorization={"editable": ["S02"], "forbidden": ["logo"]},
                          next_action=["render"], open_risks=["secret debugging notes"],
                          gates={k: dict(confirmed=True, evidence="test", artifact=k) for k in
                                 ("style_confirmed", "storyboard_confirmed", "keyframe_sample_confirmed")})
        make_project(self.path, self.state)

    def gate(self, target="batch_production"):
        return check_gate(self.state, target, self.path)

    def dispatch(self):
        with session("maker"):
            request = run("prepare", self.path)["handoff"]
            self.assertTrue(request["freshContext"])
            self.assertEqual(request["mode"], "queue")
            self.assertIn("accept", request["message"])
            self.assertIn(str(self.path), request["message"])
            self.assertNotIn("隐藏的导演意图", request["message"])
            self.assertNotIn("debugging", request["message"])

    def test_preflight_separates_sample_from_production_and_detects_implicit_change(self):
        self.state["gates"]["storyboard_confirmed"]["confirmed"] = False
        self.assertEqual(self.gate("sample")["result"], "pass")
        self.assertEqual(self.gate()["result"], "fail")
        for key in self.state["plan_basis"]:
            with self.subTest(changed=key):
                old = self.state["plan_basis"][key]
                self.state["plan_basis"][key] = "new"
                self.assertEqual(self.gate("sample")["missing_gates"][0]["next_phase"], "director")
                self.state["plan_basis"][key] = old
        self.state["gates"]["style_confirmed"]["artifact"] = "another"
        self.assertEqual(self.gate("sample")["result"], "fail")

    def test_stale_source_gap_resolution(self):
        self.state.update(source_gaps=["S02", "S03"])
        self.state["gates"]["source_gap_resolved"] = dict(confirmed=True, evidence="done",
                                                        artifact="image", basis=["S02"])
        self.assertEqual(self.gate("sample")["result"], "fail")

    def test_no_session_no_receipt_and_same_runtime_cannot_self_review(self):
        with session(""):
            with self.assertRaisesRegex(ValueError, "session unavailable"):
                run("prepare", self.path)
        self.dispatch()
        with session("maker"), self.assertRaisesRegex(ValueError, "unchanged"):
            run("accept", self.path)
        with session(""), self.assertRaisesRegex(ValueError, "session"):
            run("accept", self.path)
        self.assertFalse((self.qa / "resume.json").exists())
        self.assertEqual(self.gate()["result"], "fail")

    def test_blind_stage_hides_answers_and_reveal_locks_observation(self):
        self.dispatch()
        with session("reviewer"):
            blind = Path(run("accept", self.path)["blind"])
            self.assertEqual(set(read(blind)[0]), {"number", "sheet", "observed"})
            self.assertNotIn("隐藏的导演意图", blind.read_text())
            self.assertNotIn("debugging", blind.read_text())
            with self.assertRaisesRegex(ValueError, "incomplete blind"):
                run("reveal", self.path)
            observe(self.path)
            report = Path(run("reveal", self.path)["report"])
            self.assertEqual(read(report)["ranges"][0]["expected"], "隐藏的导演意图")
            self.assertEqual(self.gate()["result"], "fail")
            schema = read(ROOT / "schemas/creative_review.schema.json")
            jsonschema.validate(read(report), schema)
            jsonschema.validate(fill(self.path), schema)
            changed = read(blind)
            changed[0]["observed"] = "retroactive change"
            save(blind, changed)
            with self.assertRaisesRegex(ValueError, "blind lock"):
                run("seal", self.path)

    def test_unreviewed_or_wrong_session_cannot_seal(self):
        self.dispatch()
        with session("reviewer"):
            run("accept", self.path)
            observe(self.path)
            run("reveal", self.path)
            with self.assertRaisesRegex(ValueError, "unsuccessful check"):
                run("seal", self.path)
            fill(self.path)
        with session("maker"), self.assertRaisesRegex(ValueError, "unchanged"):
            run("seal", self.path)
        with session("unrelated"), self.assertRaisesRegex(ValueError, "mismatch"):
            run("seal", self.path)
        self.assertFalse((self.qa / "seal.json").exists())

    def test_no_partial_scope_no_technical_logs_no_overriding_failed_evidence(self):
        self.dispatch()
        with session("reviewer"):
            run("accept", self.path)
            observe(self.path)
            run("reveal", self.path)
            for mutate in [
                lambda d: d["ranges"].pop(),
                lambda d: d["ranges"].reverse(),
                lambda d: d["ranges"][0].update(start=-1),
                lambda d: d["ranges"][0].update(expected="other"),
                lambda d: d["ranges"][0].update(status="fail"),
                lambda d: d["ranges"][0].update(evidence="  "),
                lambda d: d["checks"]["silent_visual"].update(status="pending"),
                lambda d: d["checks"]["playback"].update(evidence=""),
                lambda d: d["checks"]["playback"].update(continuous=False),
                lambda d: d["checks"]["playback"].update(speed=2),
                lambda d: d["checks"]["playback"].update(speed=True),
                lambda d: d.update(project_version="old"),
                lambda d: d.update(resume_sha256="invalid"),
                lambda d: d["loaded_files"].append("ffmpeg.log"),
                lambda d: d["loaded_files"].pop(),
            ]:
                data = fill(self.path)
                mutate(data)
                save(self.qa / "review.json", data)
                with self.subTest(change=mutate), self.assertRaises(ValueError):
                    run("seal", self.path)
                self.assertFalse((self.qa / "seal.json").exists())

    def test_modified_handoff_cannot_open_review(self):
        self.dispatch()
        handoff = read(self.qa / "restart.json")
        handoff["allowed_reads"].append("work/debug.log")
        save(self.qa / "restart.json", handoff)
        with session("reviewer"), self.assertRaisesRegex(ValueError, "allowed reads"):
            run("accept", self.path)

    def test_handoff_session_cannot_be_replaced_before_acceptance(self):
        self.dispatch()
        handoff = read(self.qa / "restart.json")
        handoff["source_runtime_session"] = "0" * 64
        save(self.qa / "restart.json", handoff)
        with session("maker"), self.assertRaisesRegex(ValueError, "basis or evidence"):
            run("accept", self.path)

    def test_old_image_before_handoff_is_blocked_even_when_movie_matches(self):
        (self.root / "pack/001_overview.jpg").write_bytes((self.root / "pack/002_overview.jpg").read_bytes())
        with session("maker"), self.assertRaisesRegex(ValueError, "regenerate pack"):
            run("prepare", self.path)
        self.assertFalse(self.qa.exists())

    def test_same_name_new_bytes_and_mutated_receipts_invalidate_approval(self):
        screen(self.path)
        self.assertEqual(self.gate()["result"], "pass")
        self.state["approved"].append("sample")
        self.state["phase"] = "review"
        self.assertEqual(self.gate()["result"], "pass")
        self.state["protected"].append("extra")
        self.assertEqual(self.gate()["result"], "fail")
        self.state["protected"].pop()
        for name in ("clip.mp4", "plan.json", "pack/manifest.json", "pack/001_overview.jpg",
                     "qa/blind.json", "qa/resume.json", "qa/restart.json", "qa/review.json"):
            with self.subTest(changed=name):
                file = self.root / name
                original = file.read_bytes()
                file.write_bytes(original + b" ")
                self.assertEqual(self.gate()["result"], "fail")
                file.write_bytes(original)
        self.assertEqual(self.gate()["result"], "pass")
        self.assertEqual(self.gate("delivery")["result"], "fail")

    def test_sample_cannot_impersonate_final_and_playback_record_is_required(self):
        self.state["gates"]["opening_sample_confirmed"] = dict(confirmed=True, evidence="test", range="all")
        screen(self.path)
        self.assertEqual(self.gate("full_expansion")["result"], "pass")
        self.assertEqual(self.gate("delivery")["result"], "fail")
        self.state["creative_review"].update(kind="final", bundle="qa-final")
        save(self.path, self.state)
        self.assertEqual(self.gate("delivery")["result"], "fail")
        # The final has its own isolated screening and separate continuous playback evidence.
        screen(self.path)
        self.assertEqual(self.gate("delivery")["result"], "fail")
        path = self.root / "pack/review_record.json"
        data = read(path)
        data["review_scope"].update(pending=0, **{"pass": 2})
        for r in data["ranges"]:
            r.update(silent_description="test", match="pass", detail_evidence="test frames",
                     observed=dict(object="box", action="move", result="moved"),
                     evidence=[dict(start=r["start"], end=r["end"], source="test playback", continuous=True)])
        for item in data["passes"].values():
            item.update(status="pass", evidence="test")
        data["passes"]["playback"]["audio_verified"] = True
        save(path, data)
        self.assertEqual(self.gate("delivery")["result"], "pass")
        data["video_sha256"] = "wrong"
        save(path, data)
        self.assertEqual(self.gate("delivery")["result"], "fail")


class AttentionTests(unittest.TestCase):
    def test_manifest_accepts_actual_modules_and_blocks_missing_files(self):
        for phase in ("bootstrap", "creative_review", "director", "packaging", "engineering", "acceptance"):
            m = build(phase)
            paths = [e["path"] for e in m["modules"]]
            self.assertEqual(check(m, {"loaded_files": paths})["result"], "pass")
            self.assertEqual(check(m, {"loaded_files": paths[1:]})["result"], "context_violation")
        self.assertEqual([Path(e["path"]).name for e in build("creative_review")["modules"]],
                         ["creative_review.md"])
        with self.assertRaises(ValueError):
            build("creative_review", ROOT / "SKILL.md")

    def test_phase_change_and_explicit_blockers_are_nonzero(self):
        receipt = dict(phase="edit", version="v2", action="continue", state_ref="v2",
                       evidence_refs=["media"], pending=[], blockers=[], hard_triggers=[], next_action="screen")
        self.assertEqual(decide(receipt, {"plan_basis_match": False})["action"], "restart")
        stale = collect(review={"result": "fail", "missing_gates": [{"gate": "plan_basis"}]})
        self.assertIn("goal_change", decide(receipt, stale)["hard_triggers"])
        for reason in ("blocked", "pending", "fail", "context_violation"):
            checks = collect(review={"result": reason})
            self.assertEqual(decide(dict(receipt, next_phase="creative_review"), checks)["action"], "blocked")
        with tempfile.TemporaryDirectory() as td:
            file = Path(td) / "receipt.json"
            for change, code in [({}, 0), (dict(action="blocked"), 1),
                                 (dict(next_phase="creative_review"), 2), (dict(action="restart"), 2)]:
                save(file, dict(receipt, **change))
                result = subprocess.run([sys.executable, str(ROOT / "scripts/context_gate.py"), str(file)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stdout)
