"""统一视觉候选入口的回归测试。

表达意图和具象隐喻从同一条查询返回，来源仍保留在各自候选的 provenance，
避免把历史项目误报成外部作者，也避免逼导演先决定卡片分类。
"""

import json
import unittest
from pathlib import Path

from scripts.arrange import query


INDEX = Path.home() / "YuanWork/自媒体工作夹/公共素材/视觉素材库/编排库/index.json"


class VisualBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not INDEX.is_file():
            raise unittest.SkipTest("编排库索引未生成")
        cls.data = json.loads(INDEX.read_text(encoding="utf-8"))

    def test_expression_and_metaphor_share_one_candidate_entry(self):
        report = query(self.data, "面团加水会越来越稀")
        options = report["choices"][0]["options"]
        kinds = {item["kind"] for item in options}
        self.assertIn("expressions", kinds)
        self.assertIn("metaphor", kinds)
        self.assertTrue(all(item.get("asset_tags") for item in options))

    def test_provenance_keeps_origin_and_evidence_separate(self):
        report = query(self.data, "人工传话筒")
        item = next(x for x in report["choices"][0]["options"] if x["id"] == "human-relay-megaphone")
        self.assertEqual(item["provenance"][0]["origin"], "历史项目")
        self.assertIn("T060", item["provenance"][0]["episode_or_source"])
        self.assertIn("T060", item["provenance"][0]["evidence"])


if __name__ == "__main__":
    unittest.main()
