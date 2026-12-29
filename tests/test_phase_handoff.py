import tempfile
import unittest
from pathlib import Path

from scripts import phase_handoff
from scripts.check_creative_review import run
from scripts.check_revision import read
from scripts.compare_review_runs import measure
from tests.creative_fixtures import make_project, save, screen, session


def project(path, version):
    path.parent.mkdir(exist_ok=True)
    state = dict(phase="director", project_id="test", version=version,
                 approved=[], protected=["title"], open_risks=["debugging"],
                 next_action=["design"], authorization=dict(editable=[], forbidden=[]),
                 gates=dict(style_confirmed=dict(confirmed=True, evidence="test", artifact="theme")))
    make_project(path, state)
    return state


class PhaseHandoffTests(unittest.TestCase):
    def test_chain_rejects_same_session_added_read_and_stale_packaging(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            path = root / "state.json"
            state = project(path, "v1")
            state.update(visual_execution_plan="visual.json", phase_handoffs={
                phase: dict(bundle=phase) for phase in ("packaging", "engineering")})
            save(path, state)
            with session("director"):
                request = phase_handoff.prepare(path, "packaging")["handoff"]
                self.assertTrue(request["freshContext"])
                self.assertNotIn("debugging", request["message"])
                with self.assertRaisesRegex(ValueError, "unchanged"):
                    phase_handoff.accept(root / "packaging")
            with session("designer"):
                a = phase_handoff.accept(root / "packaging")
                self.assertNotIn(str(path), a["allowed_reads"])
                self.assertIn(str(root/"plan.json"), a["allowed_reads"])
                save(Path(a["loaded_record"]), dict(loaded_files=a["allowed_reads"] + ["old.log"]))
                state["phase"] = "packaging"
                save(path, state)
                save(root/"visual.json", read(root/"plan.json"))
                with self.assertRaisesRegex(ValueError, "reads invalid"):
                    phase_handoff.prepare(path, "engineering")
                save(Path(a["loaded_record"]), dict(loaded_files=a["allowed_reads"]))
                phase_handoff.prepare(path, "engineering")
            with session("engineer"):
                b = phase_handoff.accept(root/"engineering")
                self.assertNotIn(str(root/"plan.json"), b["allowed_reads"])
                self.assertIn(str(root/"visual.json"), b["allowed_reads"])
                save(Path(b["loaded_record"]), dict(loaded_files=b["allowed_reads"]))
                state["phase"] = "engineering"
                save(path, state)
                phase_handoff.verify(state, root, live=True)
                run("prepare", path)
                (root/"visual.json").write_text((root/"visual.json").read_text() + " ")
                with self.assertRaisesRegex(ValueError, "scope changed"):
                    phase_handoff.verify(state, root)

    def test_two_version_comparison_tracks_confirmed_misses_and_rejects_reuse(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            a, b = [root/v/"state.json" for v in ("v1", "v2")]
            for path in (a,b):
                state = project(path, path.parent.name)
                state.update(phase="engineering")
                save(path,state)
                screen(path)
            with self.assertRaisesRegex(ValueError, "reused"):
                measure(a,a)
            outcome = measure(a,b, {"before": {"confirmed_issues":["S1"], "missed_issues":["S1"]}})
            self.assertEqual(outcome["result"], "measured")
            self.assertEqual(outcome["feedback"]["before"]["miss_rate"], 1)
            self.assertIsNone(outcome["feedback"]["after"]["miss_rate"])
            self.assertEqual(len(outcome["by_shot"]), 2)
