# 结构化状态

`project_state.schema.json` 是跨轮唯一状态。`retro.schema.json` 是复盘候选，不得直接改常驻入口。通过两个正反例和跨项目复现后，才可把复盘提升到阶段卡或调度入口。
`context_checkpoint.schema.json` 是制作运行时的短回执契约。`context_health.schema.json` 保留五项评分格式，只用于离线实验和复盘，不作为常驻上下文。

`creative_review.schema.json` 是独立审片的对照记录，可保存待查草稿。生产使用 `validate_state.py gate` 读取实际文件并验证交接、观察、版本、范围和结果。状态与 [审片步骤](../scripts/README.md#独立创意审片) 对照。条件确认的 `basis` 分别复制本次 plan_basis 或 source_gaps，旧确认不能放行新问题。

新项目用 workflow_version 2。director_plan.schema.json 检查导演按段交接，visual_execution_plan.schema.json 检查精剪分镜。跨文件一致性、实操状态和实际工程回读见 [v2 命令](../scripts/README.md)。旧项目保留旧格式。
