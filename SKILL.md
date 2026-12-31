---
name: yuan-video-editing
description: Use when yuan 的口播视频需要统筹导演方案落地、粗剪、素材与 MG 制作、混音装轨、返修保护或工程技术验收交付。
---

# yuan-video-editing

本入口只负责调度。首次接手读 [00 最小执行入口](references/00-执行入口.md)。阶段恢复按清单直达当前卡。独立审片只读[审片卡](cards/creative_review.md)及授权审片证据。

## 职责分工（不越界、不堆砌）

- **导演**（`yuan-director` / [导演卡](cards/director.md)）：先判断叙事结构，再设计前 5 秒钩子、粗剪结构/留白/L-Cut 建议、全片创意与节奏、每镜传递给观众的内容与情绪、A-roll/全屏调度动机、声音情绪意图、逐镜词锚。缺少关键真实素材时负责标记 `source_gap` 并停线，风格或节奏前提改变时负责触发重做导演方案。
- **剪辑**（本 Skill）：粗剪、视觉包装、工程落地、混音、装轨、返修快照保护、条件式工程门禁与技术/合规验收交付（成片创意由 yuan 亲审）。视觉包装和工程落地使用不同阶段上下文，剪辑不以工程便利替代导演的叙事判断。
- **视觉图鉴**（`yuan-visual-library`）：风格、动效白模、隐喻与招式检索（仅作灵感参考，不锁死原创）、定样页校验与拆片复盘资产入库。
- **场景剪辑法库**（`动画风格库/cards/editing`）：根据故事角色、口播意图、素材形态和信息密度检索可迁移的剪辑方法，再把方法卡引用的视觉组件交给包装和剪映工程阶段。方法卡记录选择理由，不按来源视频名称直接套用。

## 调度顺序

1. 恢复 `project_state.json`，确认版本、已确认项、保护项、授权范围和下一步。
2. 整期先执行 [导演卡](cards/director.md)，一次产出「导演总纲 + 主剪九列表」，主剪不得绕过整体导演方案。先最小读取，再按 [证据检索卡](cards/evidence_retrieval.md) 补齐必要证据。
3. 按阶段选择 [导演卡](cards/director.md)、[导演方案执行交接卡](cards/motion_design.md)、[视觉包装卡](cards/packaging.md)、[主剪卡](cards/edit.md)、[返修卡](cards/revision.md) 或 [验收卡](cards/review.md)；阶段输出不完整或触发停止条件时不得推进。
4. 工程交片须[独立审片](cards/creative_review.md)，放行走 `scripts/validate_state.py gate`。实剪不满意或拆解新样片时，走 [进化路由卡](cards/evolve.md) 按角色原地融合或升格机检，严禁一味追加文字条款。

## 经验库

`references/01–07` 保存工程规则与历史案例，仅按阶段卡要求读取。私人素材路径、状态与报告留在当前工程或私有验证目录。
