---
name: yuan-video-editing
description: Use when yuan 的口播视频需要统一导演设计、剪辑落实、返修保护或交付验收。
---

# yuan-video-editing

本入口只负责调度。执行时先读 [00 最小执行入口](references/00-执行入口.md)，再读取当前阶段卡，不整篇加载经验库。

## 调度顺序

1. 恢复 `project_state.json`，确认版本、已确认项、保护项、授权范围和下一步。
2. 整期任务先执行 [导演卡](cards/director.md)，形成统一镜头设计、镜头语言和视觉脚本。主剪不能绕过导演方案。先最小读取，再按[证据检索卡](cards/evidence_retrieval.md)补齐必要证据，不以少读代替质量。
3. 按阶段选择 [主剪卡](cards/edit.md)、[返修卡](cards/revision.md) 或 [验收卡](cards/review.md)。
4. 阶段卡输出不完整、证据缺失或触发停止条件时，不得进入下一阶段。
5. 在规定检查点输出短 JSON，运行 `scripts/context_gate.py`。按结果继续、阻塞或走新会话重启。`score_context.py` 只用于离线实验和复盘。
6. 结束时按 00 页复盘分类。一次性经验留项目状态或历史库，不直接追加到入口。

## 经验库

`references/01–07` 保存历史规则和案例。只有阶段卡明确要求的章节才读取。脚本、状态和报告必须保留在当前工程或私有验证目录，不把私人素材路径写进公开入口。
