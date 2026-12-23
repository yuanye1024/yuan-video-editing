---
name: yuan-video-editing
description: 用于 yuan 的口播视频粗剪、分镜、B-roll 选材、实操录屏、MG 动效、字幕与混音，以及剪辑审片、返修和交付。
---

# yuan 口播视频剪辑与 MG 动画

> 2026-12-20 · 规则只在本目录维护。[旧入口](<~/YuanWork/ys/yuan/01_自媒体/04_工作流&skill/剪辑与MG动画方案.md>) 仅供导航。

## 必读红线

### 先查上次哪里出错

开工、续做、扩片、返修、换工具时，先读 [05 执行顺序](references/05-执行与交付规则.md#0-按阶段核对规则落实) 和 [06 阶段检查](references/06-验收清单.md#按阶段核对规则落实)。把本期最新要求、定样和历次退回原因对到当前工程与逐镜表，按[本轮任务](#按任务阶段加载)补读专项规则。

### 开工先确认本期要求

- **以 yuan 最新明确要求为准。** [核对底片、分镜和实录字幕](references/05-执行与交付规则.md#1-开工核对)，[先找真实素材](references/02-精剪与剪辑规则.md#先确定叙事与素材)，缺证据的镜头不得当实证。
- **视觉任务先查图鉴。** 分镜、MG、视觉返修走[图鉴流程](references/05-执行与交付规则.md#视觉图鉴执行)。只在具体缺口处回看历史参考片。纯粗剪、纯音频和非视觉返修免走这一步。
- **先定样，再审开头。** 风格、完整逐镜脚本、关键帧定样未经 yuan 全部确认，[禁止批量制作 MG、并行渲染和大规模装轨](references/05-执行与交付规则.md#3-三未定禁开工硬闸门风格脚本与关键帧定样2026-12-16-t067-最高红线)。[开头样片](references/05-执行与交付规则.md#开头样片确认再扩全片)获准后再扩全片。

### 从定样到全片，重点查三件事

1. [逐句有画面证据](references/02-精剪与剪辑规则.md#先确定叙事与素材)，[MG 去字能懂](references/03-MG动画规则.md#动工顺序)，原速能读完。
2. [已确认素材和动作](references/05-执行与交付规则.md#定样继承检查)能追到原件，新增镜头与[定样和风格](references/04-风格库外链索引.md#一选定定样与返修)一致。
3. [在最终合成里看听](references/05-执行与交付规则.md#4-装轨与完整自审)。发现一处就[全片查同类](references/06-验收清单.md#同类错误复查)，按授权改。再犯先停用旧做法，追查漏检原因。

### 进入下一步前检查

按[本版验收记录](references/06-验收清单.md#记录验收依据)推进。缺证据、未通过或复验未完，禁止宣称通过或定版。默认[只交工程](references/05-执行与交付规则.md#交付范围)，明确要求才导出。

### 发布前过审检查（2026-12-20 yuan 指定）

成片需要发布前/过审检查（含导出成片后、发布前预检）时，**必须同时使用 `xhs-check` 和 `guoshen` 两个 skill**，不能只用其一，也不再用 redfox `xiaohongshu-prohibited-word` 代替。

- **xhs-check**：`~/.orca/bots/bot-7/skills/xhs-check`（上游 `oil-oil/xhs-check`）。**每次使用前先更新到最新**：`git -C ~/.orca/bots/bot-7/skills/xhs-check pull --ff-only`；更新失败就用当前版本，并在报告注明版本/commit。按该目录 `SKILL.md` 流程：先 `python3 scripts/setup.py doctor`，再跑 `preflight_check.py` 取证，然后按 `references/semantic-review-rubric.md` 做 AI 语义复核并按 `references/report-template.md` 交付。命令模板与必填项见[发布前过审检查](references/05-执行与交付规则.md#发布前过审检查2026-12-20-yuan-指定)。
- **guoshen**：`~/.codex/skills/guoshen`。按该 skill `SKILL.md` 流程：`build_review_context.py` 选平台/日期规则 → `extract_video.py` 提取音轨/字幕/全画面文字 → `scan_candidates.py` 召回线索 → AI 按 `docs/ai-review.md` 输出证据表、覆盖与来源缺口。
- **两个结果都要给 yuan**：脚本取证与 AI 语义复核分开写；结论分「明确风险 / 需复核 / 按你的要求修改 / 未发现明显问题 / 未检查」。缺标题、封面、简介、发布设置等材料时标「未检查」，不要用平台预检替代平台裁决或保证通过。

## 按任务阶段加载

按任务读适用章节。整片精剪、样片扩全片和视觉返修合读 02–06。纯审片按同一标准核对指定版本。07 按需查反例。

| 当前任务 | 直接读取 |
| --- | --- |
| 粗剪、两版择优、真实 SRT | [01 粗剪](references/01-粗剪规则.md) |
| 分镜、实操、人物、节奏、字幕、声音 | [02 精剪](references/02-精剪与剪辑规则.md) · [逐镜表](references/05-执行与交付规则.md#2-逐镜分镜与素材) |
| MG 设计、选风格、做样片 | [视觉图鉴](../yuan-visual-library/SKILL.md#每期执行) · [03 动画](references/03-MG动画规则.md) · [04 风格](references/04-风格库外链索引.md) · [渲染前检查](references/06-验收清单.md#渲染前预检) |
| 装轨、返修、交付 | [05 执行与交付](references/05-执行与交付规则.md) · [改前改后回读](references/05-执行与交付规则.md#改前与改后验收) |
| 自审、定版、导出 | [06 验收清单](references/06-验收清单.md#定版前验收清单) · [技术验收](references/06-验收清单.md#色彩运动与导出技术验收) · [剪映专项](references/06-验收清单.md#剪映草稿验收) |
| 查同类反例、复盘归档 | [07 历史案例](references/07-历史案例.md) · [规则更新](references/05-执行与交付规则.md#五确认与复盘入库) |
