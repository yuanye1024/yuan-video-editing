---
name: yuan-video-editing
description: 协调 yuan 的口播片，从拍摄提示、粗剪时间基准、导演方案到精剪、剪映、返修与验收。
---

# yuan-video-editing

本入口只负责调度。首次看 [00-执行入口](references/00-执行入口.md)。按任务进入当前阶段，独立盲审只接收本次审片包。

## 职责分工

1. 主会话用 [yuan-director](yuan-director/SKILL.md) 负责全片。定稿先出拍摄提示，实录后按[导演卡](cards/director.md)一次交五行总纲和分段声画方案。与 yuan 确认和取舍都在这里。
2. 有原始口播才派一次性粗剪 `video-editor`，见 [01](references/01-粗剪规则.md)。已有手调版就跳过剪切，以手调版重新对时。
3. 需要灵感才查 `yuan-visual-library`。招管画面、剪接与声音如何配合，皮管整体质感，料来自本期。无匹配可原创。
4. 一个独立精剪会话按[包装](cards/packaging.md)、[装轨](cards/edit.md)和[返修](cards/revision.md)完成样片到工程。每段按需取件，不把排错过程传给导演。
5. `scripts/verify_build.py` 按本版交付物检查。定版前由新会话[独立盲审](cards/creative_review.md)，导演裁决，yuan 终审。默认交可编辑剪映工程，MP4 按需。
6. [进化路由卡](cards/evolve.md)只吸收有依据的通用结论。详见[重构分工与验收](references/08-招皮料与全局机制.md)。
