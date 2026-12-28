# Context Checkpoint · 运行时最小协议

只在进入阶段、补完一组风险证据、用户改变目标或授权范围、规则或回读失败、阶段切换和交付前检查。不要每次工具调用或每个镜头都检查。

模型只输出短 JSON，不写评分解释，不粘贴证据正文：

```json
{"version":"T071-S05-v2","phase":"director","action":"continue","state_ref":"8f31a2c1","evidence_refs":["PROJECT_STATE.md","qa/frame_122.png"],"pending":[],"blockers":[],"hard_triggers":[],"next_action":"read timing evidence"}
```

规则只有三条：

1. `state_ref`、`evidence_refs` 和 `next_action` 必须可核对。关键证据缺失时写入 `pending`，不得写成完成。
2. `blockers` 只表示缺素材、工具不可用或等待用户决定，动作是 `blocked`，补齐后可继续。
3. `hard_triggers` 非空时动作必须是 `restart`。版本冲突、保护项丢失、越权修改、重复漏规则、状态不可恢复和回读矛盾由脚本补入，模型不能清除。

五项评分和成本统计只在离线实验、复盘和 A/B 报告中使用，不作为制作常驻上下文。切换时传 next_phase。运行 `scripts/context_gate.py`，退出码 0 继续、1 阻塞、2 重启。
