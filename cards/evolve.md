# Evolve Card · 自我迭代与智能路由

## 输入
- 触发来源：实剪不满意/返修复盘（含 yuan 原话与工程/成片证据）或新样片拆解成果
- 相关角色当前规范、`project_state.json`、`schemas/retro.schema.json`

## 读取边界
先读本卡、`SKILL.md`、`references/00-执行入口.md` 与本次问题/拆片证据，再仅读取命中角色对应的目标模块。禁止无依据泛读全库或直接改写入口。

## 必须完成
严禁一味把新问题追加到 Skill 末尾。必须先做「根因 × 角色」双维诊断，再按角色原地融合：
1. **判根因并拦截盲目追加**：
   - `execution_miss`（已有规则未执行）→ **严禁追加文字口号**；必须升级为 `scripts/` 机器门禁、阶段卡必填槽位或修复 `context_manifest` 读取路径。
   - `new_thinking_dimension`（新的审美/钩子/节奏/叙事思考盲区）→ 路由给 `yuan-director`（文案弧线类路由给 `yuan-scriptwriting`），只融合进现有思考问题，不写死套路。
   - `concrete_pattern_asset`（具体镜头/转场/隐喻招式、风格皮肤、单样本节奏数据）→ 路由给 `yuan-visual-library`（风格卡/`kit/`/招式卡/剪辑法卡），作为可选参考不锁死原创。
   - `engineering_guard_or_material`（客观工程新防坑或实听验证原料池）→ 路由给 `yuan-video-editing`（更新原料表或合并工程门禁）。
   - `one_off_or_scaffold`（单期特例或当前弱模型脚手架）→ 留 `project_state` 或 `07-历史案例`，并顺手核查可淘汰的旧脚手架。
2. **原地融合（Merge-in-Place）**：先定位已有条款做合并改写，尽量保持各角色条目总量只合不增；每提一条新增，先自问能否用机检替代或淘汰一条过时脚手架。
3. **结构化校验**：生成 `retro.json` 并运行 `python3 scripts/validate_state.py retro retro.json`（脚本自动拦阻对 `execution_miss` 或盲目追加文字规则的违规提案）。
4. **提案交 yuan 拍板**：输出一张简洁「进化提案卡」（来源｜根因｜路由角色｜吸收方式｜改动点｜可淘汰旧条），经 yuan 确认后再改对应模块、跑单测并提交 Git。

## 输出
- 通过校验的 `retro.json`
- 进化提案卡（待 yuan 确认；获准后落地改动与测试结果）

## 放行条件
根因与角色归属清晰、无盲目追加文字禁令、`validate_state.py retro` 通过且已获 yuan 拍板。

## 停止条件
缺少复盘/拆片实证、把已存在规则的漏执行写成文字口号，或未经 yuan 确认直接改常驻 Skill。
