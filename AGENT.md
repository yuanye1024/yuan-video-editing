# yuan-video-editing 维护约定

- 仓库根目录放 SKILL.md，references/ 放对应的专项规则与案例。assets/ 保留仓库图标。
- yuan-director/ 是独立试用的导演 Skill。SKILL.md 定义从口播到分镜的决策，references/ 只放按需使用的难句示例，agents/ 放调用信息。试验使用脱离个人工程的通用例句，真实素材与试验反馈留在仓库外。仓库主剪按需试用难镜规则，沿用 05 的一张逐镜表。独立调用保留五列输出。试用不等于独立安装或全片定样。
- 先保存原版基线。改规则前核对实际返工记录，把当期要求与长期偏好分开。经 yuan 确认后再改对应模块。
- 发布前核对改动范围、入口和引用，排除私人路径、凭证、原始对话与未授权素材。外部素材库和配套 Skill 独立维护。
- 模型称呼以 yuan 的口径为准：
  - 「DeepSeek」指 DeepSeek Harness 下的 **Magpie · DeepSeek V4.1 Flash · WorkBuddy**（推理档位 Max），不是 deepseek-official / deepseek-account 官方通道。委派跨模型测试时若未特别说明，默认用此模型。
  - 「hy 模型」指 DeepSeek Harness 中唯一的 hy 模型 **Magpie · Hy4.1 flash · WorkBuddy**（`magpie/workbuddy/hy4.1-flash`，推理档位 high）。
- DeepSeek Harness 默认模型为 `magpie/workbuddy/hy4.1-flash` + `reasoning_effort: high`（hy4.1 flash high）；需要 Max 推理档时显式指定 DeepSeek V4.1 Flash · WorkBuddy。

- scripts/ 放只读返修比对与媒体检查工具，tests/ 放脱敏回归用例。真实工程副本、报告和媒体留在仓库外。

## 当前优化优先级

- P0 是规则可执行性、Token 与上下文管理，以及视觉自审。每次复盘先判断规则属于常驻入口、阶段模块、项目状态或一次性案例，再决定保留、合并、降级或淘汰，禁止把“不可做什么”直接无限追加到常驻 Skill。
- 导演 Skill 负责统一整期的镜头设计、镜头语言和视觉镜头脚本。普通镜头可以不逐镜调用导演方法，但不能绕过整体导演方案。主剪负责把导演方案落实到素材、时间线、工程回读与验收。
- 导演对照实验只使用 Gemini xhigh 与 6.3 Astra high。DeepSeek 试验是历史探索，不作为目标制片模型。

## 2026-12-25 P0 规则执行首轮
新增 00 最小执行入口、规则生命周期和 context_manifest.py。每次任务按阶段白名单读取，复盘先分类再决定归宿。15 项测试通过。

## 执行层重构

`cards/` 是模型实际执行的最小阶段卡，`references/` 是经验库。根 `SKILL.md` 只做调度。项目状态和复盘记录按 `schemas/` 校验，禁止把未经验证的单次失误直接写进常驻入口。

- 当前执行层重构尚未通过真实模型 A/B。测试通过只说明结构和校验器可用，不证明模型会自动遵守阶段卡。

## 跨 Harness 上下文健康与重启

- 不用某个 Harness 的上下文百分比或内部 Token 状态做统一判断。每个检查点都输出 `cards/context_health.md` 规定的短回执，再由 `scripts/context_gate.py` 结合机器检查决定动作。五项评分只用于离线复盘。
- 版本冲突、保护项丢失、越权改动、重复漏规则、状态缺失和矛盾证据由工程检查合并为硬触发，直接 L3 新会话。模型不能用自报分数清除硬触发。
- 运行时动作只有继续、阻塞和 fresh-context 重启。阶段边界和重要返修要状态落盘，但不承诺模型能删除当前 Harness 的旧历史。缺素材或工具故障先阻塞，不把换会话当万能修复。
- 上下文大小、provider usage、缓存和人工介入单独写入台账，用于成本与效率比较。上下文健康只是执行安全信号，不能替代导演质量、视觉因果和最终观看验收。
