# Context Restart · 交接与干净重启

上下文污染、版本不明、保护项丢失、越权修改、重复漏规则、用户改变整期目标或跨阶段切换时，停止批量操作，保存状态并开启 fresh-context。缺素材或工具故障只阻塞，不重启。增加阶段卡本身不会清空当前聊天，必须真正触发 fresh-context。

## 状态落盘

每个阶段边界和重要返修后更新 `project_state.json`。这叫状态落盘，不代表当前 Harness 已删除旧聊天。不要把“写了状态”当成“上下文已清洁”。用 `scripts/prepare_restart.py` 生成带状态哈希的 `restart_record.json`。

## 交接包

`restart_record.json` 只保留 `trigger`、`reason`、`source_session`、`project_state_hash`、`phase`、`approved`、`protected`、`authorization`、`open_risks`、`next_action`、`allowed_reads` 和 `drop_context`。不复制完整聊天、旧分析、否决方案或重复工具输出。

## 恢复顺序

**触发责任属于助手，不要求 yuan 手动创建。** 交接包通过 `scripts/check_restart.py` 后，助手在 T3 Code 中对当前线程调用 `t3_thread_send` 的 `freshContext=true`，并把项目路径、交接包路径、状态路径和 `next_action` 放进新上下文的首条消息。这个动作清空当前模型上下文但保留同一线程和工作区。只有项目或目标需要独立讨论时，才由 yuan 或助手新建顶层线程。

新上下文先读交接包和项目状态，校验哈希、版本、保护项、授权范围和下一步，再按 `allowed_reads` 读取当前阶段卡与风险证据。任一不一致就 `blocked`，不能继续制作。跨阶段重启是计划内动作，故障重启必须记录触发器和失败证据。
