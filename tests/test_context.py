import unittest
from pathlib import Path
from scripts.check_context import check
class ContextTests(unittest.TestCase):
    def test_prepare_restart_builds_hash_bound_fresh_context_handoff(self):
        import json, subprocess, sys, tempfile
        from scripts.prepare_restart import build
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / 'state.json'
            state.write_text(json.dumps({
                'phase': 'director', 'version': 'T100-v1', 'approved': [], 'protected': [],
                'authorization': {'editable': [], 'forbidden': []}, 'open_risks': [],
                'next_action': ['write plan'],
            }))
            record = build(state, 'phase_change', 'director plan frozen', 'thread-current',
                           ['read handoff'], ['cards/edit.md'], [])
            self.assertTrue(record['fresh_context_required'])
            self.assertEqual(record['drop_context'], ['prior conversation history', 'unneeded tool output'])
            handoff = Path(d) / 'restart.json'
            handoff.write_text(json.dumps(record))
            result = subprocess.run([sys.executable, 'scripts/check_restart.py', str(handoff), str(state)])
            self.assertEqual(result.returncode, 0)

    def test_extra_file_is_violation(self):
        m={'modules':['/tmp/a.md'],'logical_modules':[]}
        self.assertEqual(check(m, {'loaded_files':['/tmp/a.md']})['result'], 'pass')
        r=check(m, {'loaded_files':['/tmp/a.md','/tmp/b.md']})
        self.assertEqual(r['result'], 'context_violation'); self.assertIn(str(Path('/tmp/b.md').resolve()), r['extra'])

    def test_restart_record_requires_matching_state_hash(self):
        import hashlib, json, subprocess, sys, tempfile
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / 'state.json'; state.write_text('{}')
            h = hashlib.sha256(state.read_bytes()).hexdigest()
            record = {'trigger':'rule_violation','reason':'missed protection','source_session':'s1','project_state_hash':h,'phase':'revision','approved':[],'protected':[],'authorization':{'editable':[],'forbidden':[]},'open_risks':['x'],'next_action':['resume check'],'allowed_reads':['cards/revision.md'],'drop_context':['old chat']}
            handoff = Path(d) / 'handoff.json'; handoff.write_text(json.dumps(record))
            ok = subprocess.run([sys.executable,'scripts/check_restart.py',str(handoff),str(state)])
            self.assertEqual(ok.returncode, 0)
            record['project_state_hash'] = 'bad'; handoff.write_text(json.dumps(record))
            self.assertNotEqual(subprocess.run([sys.executable,'scripts/check_restart.py',str(handoff),str(state)]).returncode, 0)
            record['project_state_hash'] = h; record['trigger'] = 'protected_item_lost'; handoff.write_text(json.dumps(record))
            self.assertEqual(subprocess.run([sys.executable,'scripts/check_restart.py',str(handoff),str(state)]).returncode, 0)

    def test_context_health_decisions_are_provider_independent(self):
        from scripts.score_context import score
        receipt = {'phase':'director','version':'v2','state_integrity':2,'instruction_adherence':2,'evidence_grounding':1,'version_consistency':2,'recovery_clarity':2,'hard_triggers':[],'context_risk':[],'blockers':[],'completed':[],'pending':['source frame'], 'next_action':'read timing evidence','evidence':{'version':'state'}}
        self.assertEqual(score(receipt)['action'], 'continue')
        receipt['evidence_grounding'] = 0
        self.assertEqual(score(receipt)['action'], 'compress_and_rescore')
        receipt['hard_triggers'] = ['protected_item_lost']
        self.assertEqual(score(receipt)['action'], 'restart')
    def test_context_health_rejects_unknown_trigger(self):
        from scripts.score_context import score
        receipt = {'phase':'director','version':'v2','state_integrity':2,'instruction_adherence':2,'evidence_grounding':2,'version_consistency':2,'recovery_clarity':2,'hard_triggers':['window_low'],'context_risk':[],'blockers':[],'completed':[],'pending':[], 'next_action':'continue','evidence':{}}
        self.assertEqual(score(receipt)['result'], 'blocked')

    def test_machine_checks_cannot_be_overridden_by_receipt(self):
        from scripts.score_context import score
        receipt = {'phase':'revision','version':'v2','state_integrity':2,'instruction_adherence':2,'evidence_grounding':2,'version_consistency':2,'recovery_clarity':2,'hard_triggers':[],'context_risk':[],'blockers':[],'completed':[],'pending':[], 'next_action':'continue','evidence':{}}
        result = score(receipt, {'version_match': False})
        self.assertEqual(result['action'], 'restart')
        self.assertIn('version_conflict', result['hard_triggers'])

    def test_missing_source_is_blocked_without_forcing_restart(self):
        from scripts.score_context import score
        receipt = {'phase':'director','version':'v2','state_integrity':2,'instruction_adherence':2,'evidence_grounding':0,'version_consistency':2,'recovery_clarity':0,'hard_triggers':[],'context_risk':[],'blockers':['missing_source_media'],'completed':[],'pending':['source frame'], 'next_action':'obtain source frame','evidence':{'source':'not available'}}
        self.assertEqual(score(receipt)['action'], 'blocked_pending_fix')

    def test_context_risk_forces_restart_at_low_score(self):
        from scripts.score_context import score
        receipt = {'phase':'director','version':'v2','state_integrity':1,'instruction_adherence':1,'evidence_grounding':1,'version_consistency':1,'recovery_clarity':1,'hard_triggers':[],'context_risk':['stale_context'],'blockers':[],'completed':[],'pending':[], 'next_action':'write handoff','evidence':{}}
        self.assertEqual(score(receipt)['action'], 'restart')

    def test_incomplete_receipt_is_unsafe(self):
        from scripts.score_context import score
        result = score({'phase':'director'})
        self.assertEqual(result['result'], 'blocked')
        self.assertEqual(result['action'], 'restart')

    def test_runtime_checkpoint_gate_maps_machine_failure(self):
        from scripts.context_gate import decide
        receipt = {'version':'v2','phase':'revision','action':'continue','state_ref':'abc12345','evidence_refs':['after.json'],'pending':[],'blockers':[],'hard_triggers':[],'next_action':'review'}
        result = decide(receipt, {'revision_result':'fail'})
        self.assertEqual(result['action'], 'restart')
        self.assertIn('unauthorized_change', result['hard_triggers'])

    def test_runtime_checkpoint_distinguishes_blocker(self):
        from scripts.context_gate import decide
        receipt = {'version':'v2','phase':'director','action':'continue','state_ref':'abc12345','evidence_refs':['state.json'],'pending':['source frame'],'blockers':['missing_source_media'],'hard_triggers':[],'next_action':'obtain source'}
        result = decide(receipt, {})
        self.assertEqual(result['action'], 'blocked')

    def test_runtime_checkpoint_requires_evidence_and_state_reference(self):
        from scripts.context_gate import decide
        receipt = {'version':'v2','phase':'director','action':'continue','state_ref':'','evidence_refs':[],'pending':[],'blockers':[],'hard_triggers':[],'next_action':'continue'}
        self.assertEqual(decide(receipt, {})['action'], 'blocked')

    def test_context_checks_bridge_reports(self):
        from scripts.context_checks import collect
        checks = collect({'result':'valid'}, {'result':'pass'}, {'result':'pending'})
        self.assertTrue(checks['state_valid'])
        self.assertEqual(checks['revision_result'], 'pass')
        self.assertEqual(checks['review_result'], 'pending')

    def test_review_failure_is_blocked_without_forcing_restart(self):
        from scripts.context_gate import decide
        receipt = {'version':'v2','phase':'review','action':'continue','state_ref':'abc12345','evidence_refs':['review.json'],'pending':[],'blockers':[],'hard_triggers':[],'next_action':'fix review'}
        self.assertEqual(decide(receipt, {'review_result':'fail'})['action'], 'blocked')

    def test_oversized_receipt_is_compressed_before_continue(self):
        from scripts.score_context import score
        receipt = {'phase':'director','version':'v2','state_integrity':2,'instruction_adherence':2,'evidence_grounding':2,'version_consistency':2,'recovery_clarity':2,'hard_triggers':[],'context_risk':[],'blockers':[],'completed':['x'*1400],'pending':[], 'next_action':'continue','evidence':{}}
        result = score(receipt)
        self.assertTrue(result['over_budget'])
        self.assertEqual(result['action'], 'compress_and_rescore')
