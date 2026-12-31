# 阶段交接与 fresh-context

## 状态落盘
旧版阶段交接、目标变更、版本冲突、保护项丢失、越权、重复漏规则或回读矛盾时，停止批量操作，保存 `project_state.json`。缺素材、工具或决定时先阻塞。写状态、生成交接包和收到重启请求都不能证明上下文已切换。

## 交接包
仅 v1 包装与工程用 `python3 scripts/phase_handoff.py prepare STATE packaging` 或 `engineering`。助手把返回的 handoff 加当前 threadId 排队。接收方执行其中的 accept 命令，只读返回清单。包装只拿导演原件、选中的素材和参考，工程只拿已冻结的包装方案与所需工程输入。实际读取保存在各自交接目录的 `loaded.json`，进入下一阶段前验证。不得把旧聊天或全量状态附给接收方。

v2 精剪切阶段只换输入，不换会话。确需恢复时运行 `prepare_restart.py` 和 `check_restart.py`，新会话用 `accept_restart.py accept RESTART STATE RESUME` 接收。工程或返修转独立审片，运行 `python3 scripts/check_creative_review.py prepare STATE`，由脚本限定可读范围，使用新的审片目录。交接只传本轮任务、入口路径和命令。不要附上聊天、方案或排错结果。

## 恢复顺序
助手负责在 T3 当前线程以 `t3_thread_send` 的 `freshContext=true` 排队启动，确认已入队后结束旧轮，不要求 yuan 新建会话。普通阶段核验版本、授权、保护项和读取清单。独立审片使用 prepare 返回的 handoff 参数，只补当前 threadId，按卡先盲看。脚本读取运行时标识并核对接收。标识缺失或未变化时保持阻塞，不能手填 ID 或用线程名替代。审片失败时返回具体问题，按新版本重新交接。

脚本负责阻断未隔离的放行，不能从 Python 调用 T3 或证明模型真的没有历史记忆。会话变化是隔离信号，实际读了什么还需核对读取记录。
