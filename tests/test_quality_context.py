import unittest
from pathlib import Path
ROOT = Path(__file__).parents[1]
class QualityContextTests(unittest.TestCase):
    def test_evidence_retrieval_is_adaptive(self):
        text = (ROOT / 'cards/evidence_retrieval.md').read_text()
        self.assertIn('风险驱动', text)
        self.assertIn('质量放行', text)
        self.assertIn('读取少但缺关键证据，质量仍然不通过', text)
    def test_director_allows_bounded_evidence(self):
        text = (ROOT / 'cards/director.md').read_text()
        self.assertIn('补读必要证据包', text)
        self.assertIn('不能为了减少字符而跳过', text)
