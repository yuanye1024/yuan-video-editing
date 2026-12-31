import unittest
from pathlib import Path
ROOT = Path(__file__).parents[1]
class EntrypointTests(unittest.TestCase):
    def test_minimal_entrypoint_exists(self):
        text = (ROOT / 'references/00-执行入口.md').read_text()
        for phrase in ('常驻五步', '上下文规则', '复盘分类', '导演'):
            self.assertIn(phrase, text)
    def test_skill_points_to_entrypoint(self):
        self.assertIn('00-执行入口', (ROOT / 'SKILL.md').read_text())
    def test_lifecycle_is_not_only_append(self):
        text = next((ROOT / 'references').glob('05-*')).read_text()
        for phrase in ('合并表达', '决定归宿', '淘汰', '正例和一个反例'):
            self.assertIn(phrase, text)

    def test_rough_manifest_includes_rough_rules_only_when_needed(self):
        from scripts.context_manifest import build
        def paths(phase):
            return {Path(item['path']).relative_to(ROOT).as_posix()
                    for item in build(phase)['modules']}

        self.assertIn('references/01-粗剪规则.md', paths('rough'))
        self.assertNotIn('references/01-粗剪规则.md', paths('director'))
        self.assertNotIn('cards/review.md', paths('rough'))

    def test_state_selects_context_for_current_workflow(self):
        from tempfile import TemporaryDirectory
        from scripts.context_manifest import build
        with TemporaryDirectory() as folder:
            state = Path(folder) / "state.json"
            for version in (1, 2):
                state.write_text('{"workflow_version": %d}' % version)
                for phase in ("rough", "director", "packaging", "engineering"):
                    modules = {Path(x["path"]).name for x in build(phase, state)["modules"]}
                    self.assertEqual("context_health.md" in modules, version == 1)
                    self.assertIn(state.name, modules)
                    self.assertNotIn("creative_review.md", modules)
                with self.assertRaises(ValueError):
                    build("creative_review", state)

    def test_context_manifest_uses_phase_allowlist(self):
        from scripts.context_manifest import build
        result = build('director')
        self.assertEqual(result['policy'], 'phase_allowlist_only')
        self.assertIn('cards/director.md', '\n'.join(x['path'] for x in result['modules']))
        self.assertIn('cards/context_health.md', '\n'.join(x['path'] for x in result['modules']))
        self.assertIn('cards/evidence_retrieval.md', '\n'.join(x['path'] for x in result['modules']))
        self.assertNotIn('references/07-历史案例.md', '\n'.join(x['path'] for x in result['modules']))
