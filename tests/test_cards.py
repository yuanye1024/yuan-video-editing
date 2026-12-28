import json
import subprocess
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).parents[1]
class CardTests(unittest.TestCase):
    def test_cards_have_contract_sections(self):
        for name in ('director', 'edit', 'revision', 'review'):
            text = (ROOT / 'cards' / f'{name}.md').read_text()
            for section in ('## 输入', '## 必须完成', '## 输出', '## 放行条件', '## 停止条件'):
                self.assertIn(section, text)
    def test_valid_state_and_invalid_state(self):
        good = {'phase':'director','version':'x','approved':[],'protected':[],'authorization':{'editable':[],'forbidden':[]},'open_risks':[],'next_action':['write plan']}
        p = ROOT / 'tests' / '.state.json'; p.write_text(json.dumps(good))
        try:
            self.assertEqual(subprocess.run([sys.executable,'scripts/validate_state.py','state',str(p)]).returncode, 0)
            bad = dict(good); del bad['protected']; p.write_text(json.dumps(bad))
            self.assertNotEqual(subprocess.run([sys.executable,'scripts/validate_state.py','state',str(p)]).returncode, 0)
        finally: p.unlink()
    def test_skill_is_orchestrator(self):
        text = (ROOT / 'SKILL.md').read_text()
        self.assertIn('本入口只负责调度', text)
        self.assertIn('cards/director.md', text)
        self.assertLess(len(text.splitlines()), 30)

    def test_restart_card_has_clean_context_protocol(self):
        text = (ROOT / 'cards/context_restart.md').read_text()
        for phrase in ('fresh-context', '状态落盘', '恢复顺序', 'project_state.json'):
            self.assertIn(phrase, text)

    def test_context_health_has_bounded_checkpoints(self):
        text = (ROOT / 'cards/context_health.md').read_text()
        self.assertIn('不要每次工具调用', text)
        self.assertIn('用户改变目标', text)

    def test_context_health_is_runtime_protocol(self):
        text = (ROOT / 'cards/context_health.md').read_text()
        for phrase in ('state_ref', 'evidence_refs', 'hard_triggers', 'blockers', '离线'):
            self.assertIn(phrase, text)

    def test_restart_card_keeps_state_flush_without_fake_compaction(self):
        text = (ROOT / 'cards/context_restart.md').read_text()
        self.assertIn('状态落盘', text)
        self.assertNotIn('丢弃无关聊天', text)

    def test_ledger_does_not_fabricate_usage(self):
        from scripts.run_ledger import build
        class Args: pass
        a = Args(); a.loaded = [ROOT / 'cards/director.md']; a.output_chars = 10
        a.model = 'test'; a.reasoning = 'high'; a.mode = 'restart'; a.condition = 'optimized'; a.provider_usage = None
        self.assertIsNone(build(a)['provider_usage'])
        self.assertEqual(build(a)['usage_status'], 'unavailable')
        a.receipt = ROOT / 'cards/context_health.md'
        self.assertIn('receipt_chars', build(a))

    def test_entrypoint_director_link_is_current(self):
        text = (ROOT / 'references/00-执行入口.md').read_text()
        self.assertIn('cards/director.md', text)
        self.assertNotIn('02-精剪规则.md', text)

    def test_director_card_declares_read_boundary(self):
        text = (ROOT / 'cards/director.md').read_text()
        self.assertIn('读取边界', text)
        self.assertIn('禁止无风险理由的目录泛读', text)

    def test_director_edit_handoff_balances_richness_override_and_truth(self):
        director = (ROOT / 'cards/director.md').read_text()
        edit = (ROOT / 'cards/edit.md').read_text()
        handoff = (ROOT / 'references/05-执行与交付规则.md').read_text()
        standalone = (ROOT / 'yuan-director/SKILL.md').read_text()
        self.assertIn('丰富呈现口播中的实体', director)
        self.assertIn('分拍递进', director)
        self.assertIn('不得用打勾或完成提示冒充实际结果', director)
        self.assertIn('替换弱镜头', edit)
        self.assertIn('不静默替换已确认定样', edit)
        self.assertIn('不补加无依据的完成提示', edit)
        self.assertIn('素材纠偏权', handoff)
        self.assertIn('不补加无依据的完成提示', standalone)
        self.assertLess(len(director), 1000)
        self.assertLess(len(edit), 600)

    def test_three_skills_boundaries_and_anti_shackle_rules(self):
        director_card = (ROOT / 'cards/director.md').read_text()
        standalone = (ROOT / 'yuan-director/SKILL.md').read_text()
        skill_root = (ROOT / 'SKILL.md').read_text()
        entrypoint = (ROOT / 'references/00-执行入口.md').read_text()
        rough = (ROOT / 'references/01-粗剪规则.md').read_text()
        fine = (ROOT / 'references/02-精剪与剪辑规则.md').read_text()
        styles = (ROOT / 'references/04-风格库外链索引.md').read_text()
        for phrase in ('前 5 秒最强画面钩子', '粗剪建议', '声音情绪/留白意图', '不写死套路', '优先原创', '由 yuan 亲审'):
            self.assertIn(phrase, director_card)
        for phrase in ('防枷锁原则', '前 5 秒最强画面钩子', '粗剪结构与节奏建议', '声音与音乐的导演意图', '一次同交', '不代替 yuan'):
            self.assertIn(phrase, standalone)
        self.assertIn('职责分工', skill_root)
        self.assertIn('进化路由卡', skill_root)
        self.assertIn('cards/evolve.md', skill_root)
        self.assertIn('跨 Skill 沉淀分流', entrypoint)
        self.assertIn('模型脚手架', entrypoint)
        self.assertIn('承接导演粗剪建议', rough)
        self.assertIn('Botanica_v5.zip', fine)
        self.assertIn('light-editorial/kit/README.md', styles)
