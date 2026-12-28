# 返修与视频检查

在 Skill 根目录执行，使用 Python 3.11+。输入输出放本期独立目录，下例省略目录前缀。退出码 0 仅表示本工具覆盖项通过，1 表示发现偏差，2 表示缺证据、参数或工具异常。保留每次报告，换版重新生成。

## 只允许已指定的属性变化

从当前工程回读两次，分别保存 before.json 和 after.json。工具只读 JSON，不连接编辑器。用同一提取方式，以稳定镜号、片段 ID 和轨道 ID 为键。保留完整工程属性、源文件内容摘要、嵌套效果、时间轴顺序、字幕和声音。不能只摘可改字段。缺字段用合成补查并记待查。外部文件只存路径无法识别同名覆盖。列表整体比较，需改列表内单项时转成稳定 ID 字典并另存顺序。

例如改前快照为 `{"S05":{"arrival":122,"effects":["trail"]},"S06":{"visible":true}}`。改前按授权写 request.json，required 列出必须存在的保护字段，edits 逐项指定标量的确切旧值和目标值。路径是逐层键名。禁止根据改后差异反推授权。

```json
{"required":[["S05","effects"],["S06","visible"]],"edits":[{"path":["S05","arrival"],"before":122,"after":116}]}
```

```sh
python3 scripts/check_revision.py --prepare before.json request.json > plan.json
# 仅当上一步成功，才在副本执行改动并重新回读
python3 scripts/check_revision.py before.json after.json plan.json > diff.json
```

未改到位看 missing_edits，越界看 changes 中 allowed 为 false 的路径和实际值。增删、改类型和列表变化默认拦截。工具只支持精确局部修改，无法推断动作是否仍可见。源代码动画可单独提取授权参数，并保留去掉该参数值后其余源码的摘要。

## 单视频、单音轨交付副本

需要 ffprobe 和 ffmpeg。用本期时间线给出目标，帧率可用分数。检查范围见输出 checks。起点差小于 20ms 是额外预警，不能代替实际内容同步。多轨、无声素材和仅交工程不套此配置。

```sh
python3 scripts/check_media.py output.mp4 --fps 30 --size 1920x1440 --frames 220 > media.json
python3 scripts/check_review.py diff.json media.json review.json > summary.json
```

第二条只用于同时有工程返修和视频交付的情况。从本版验收表导出 review.json。snapshot 取 diff.json 的 actual，video 取 media.json 的 sha256。先核对成片确实源自这个工程版本。四行分别覆盖工程回读、剩余技术项、创意、原速带声观看，填写 pass、fail 或 pending。通过须有具体证据。脚本检查版本与记录完整性，无法验证人工描述真伪或代替看听。

```json
{"snapshot":"…","video":"…","project":{"result":"pending","evidence":""},"technical":{"result":"pending","evidence":""},"creative":{"result":"pending","evidence":""},"playback":{"result":"pending","evidence":""}}
```

本地回归用 `python3 -B -m unittest discover -s tests`。

## 视觉自审记录

按 [验收卡](../cards/review.md) 使用。准备脚本需要 ffmpeg、ffprobe、Python 的 numpy 和 Pillow。只读零起点、恒定帧率成片，写入新目录。

```sh
python3 scripts/prepare_visual_review.py movie.mp4 plan.json v3 review_v3 --srt voice.srt
python3 scripts/check_visual_review.py review_v3/review_record.json v3 review_v3/manifest.json
```

plan.json 用导演计划的 shots 数组，补入最终时间线的 id、start、end（绝对秒，左闭右开）或 start_frame、end_frame（从零开始）。可用 quote、intent、visible_object、action、result、transition、required_state 和风险说明 risk。实操有词锚时加 action_at、result_at（绝对秒），有目标位置时加 roi（成片像素 x,y,w,h）。可用字幕数组 captions（start/end/text）替代 --srt。默认覆盖整片，单独验片段加 --frames 起帧 终帧，要求镜头与范围边界一致。主画面须连续且不重叠，叠层写入所在镜。版本可用 project_version 声明。

1. 只看编号 overview 图，按首中末帧写实见。烧录字幕可用 --mask Y1 Y2 指定遮挡行，初看遮挡并从变化检测中排除该带，精查原图仍含字幕，记录遮挡限制。
2. 再读 manifest.json 对照逐镜意图与跨镜字幕。普通镜核对概览和接缝，高风险镜打开对应 detail 图和原尺寸 crop 图，在记录的 detail_evidence 写帧号与所见。按动作、读屏、圈注、结果、风险提示、镜长至少 6 秒或跨至少 3 条字幕等信号升级。精查每句前后与局部变化峰。变化峰仅是候选，可能落在人物或转场。目标不在局部、看不清或普通镜有疑点时，回看原片并按需补 roi 或 risk 重取，保留旧记录。
3. review_record.json 为待填底稿，更新逐镜记录和计数，另补原速带声、工程与技术证据。保留原始 manifest 做范围与版本比对。自动生成的 v2 记录缺清单保持待查。旧的手工记录可单独校验，不能证明范围完整。

退出码 0 仅覆盖声明的审片范围，1 表示存在失败项，2 表示待查。逐镜 match 和有证据的 issues 优先于手填总评。连续区间按并集计算，额外抽帧不参与补齐。实操用 required_state 和 observed_state 对比这句话需要看到的最低进度与实际进度。output 指出现可辨的对应输出，仍需核对输出内容。工具只检查证据结构，不替代模型或人工判断画面是否符合导演意图。没有实际听音时，`playback.audio_verified` 必须为 `false`，结果保持 `pending`。

## 剪映明文草稿

仅当确认 draft_content.json 对应本次时间线时，才将其作为返修依据。先后对两份独立保存的文件运行下列命令，再按上面的流程比较。必须在改动前生成 before.json，避免同路径素材被覆盖后两次读到相同内容。

```sh
python3 -B scripts/snapshot_jianying.py path/to/draft_content.json > before.json
```

输出保留原始字段。有 ID 的数组按 items 和 order 分开，前者按 ID 查属性，后者检查顺序。片段属性路径示例为 `["draft","tracks","items","轨道ID","segments","items","片段ID","volume"]`。按片段的 material_id 对照素材表，用轨道名、时间码和词锚补回镜号。media_sha256 只覆盖 videos 和 audios 的本地绝对路径文件。快照和报告可能含私人路径与字幕，留在工程外的私有验证目录。

返回 2 时先查 pending 或标准错误。缺媒体、未知引用或子草稿不得放行，可在隔离副本继续诊断其他差异。无法确认编辑器实际读取版本时只记录文件层结果。字体、外部插件、嵌套工程、真实播放和重开效果需另验。

## 上下文读取记录

用阶段白名单记录本轮实际允许读取的规则。输出的字符量用于比较上下文成本，不能直接等同模型 Token。项目状态必须另列，不能把历史聊天全文当状态。

```sh
python3 scripts/context_manifest.py director --project-state /abs/path/PROJECT_STATE.md > context_director.json
python3 scripts/context_manifest.py acceptance --project-state /abs/path/PROJECT_STATE.md > context_acceptance.json
```

制作结束记录实际读取模块、重复读取、模型、推理档位、Token、人工介入时间和漏执行项。若实际读取超出白名单，标为上下文偏离，不把它计入优化后的成本。

## 阶段卡与经验库

`cards/` 是执行层，`references/` 是经验库。上下文清单默认只包含阶段卡。需要历史反例时只引用对应小节，不把整篇经验库复制进上下文。

## 干净上下文和 Token 记录

阶段切换、上下文压缩、模型切换、版本冲突或连续两次返修失败时，按 `cards/context_restart.md` 写项目状态并重启。重启只读取状态、当前阶段卡和最小证据，不复制整段聊天。

`run_ledger.py` 记录可核实的加载字符量和模型条件。除非 provider 返回 usage，否则 `provider_usage` 必须为 `null`，不能把字符数除以四冒充真实 Token。

如果本轮生成了执行收据，加 `--receipt receipt.json`，台账会同时记录收据字符数和 1,200 字符预算是否超限。

## 上下文越界检查

模型返回的 `loaded_files` 必须和本轮 manifest 对照。额外读取不是“优化后成本”，报告为 `context_violation`，并把越界文件列出。阶段卡不能阻止模型自行读取，所以必须用这个结果拒绝把越界运行计入通过数据。

## 长会话重启机制

长会话实验区分当前会话继续、生产阻塞和 fresh-context 重启。发现规则漏执行、版本冲突或阶段切换时，按 `cards/context_restart.md` 生成交接包。`check_restart.py` 会核对项目状态哈希，哈希不一致时阻止恢复。实验记录长会话和重启会话的恢复准确度、漏项、人工纠正和上下文读取量，不能只比较文件字符数。

阶段边界生成交接包后，由助手触发当前线程的 fresh-context。仓库脚本负责生成和校验交接包，不能自行调用 T3 Code 创建会话。

```sh
python3 scripts/prepare_restart.py project_state.json restart_record.json \
  --trigger phase_change \
  --reason "导演方案已冻结，进入工程落地" \
  --source-session current-thread \
  --next-action "读取导演交接包" \
  --allowed-read cards/context_restart.md \
  --allowed-read cards/edit.md \
  --allowed-read project_state.json \
  --next-phase edit
python3 scripts/check_restart.py restart_record.json project_state.json
```

## 跨 Harness 上下文健康度

运行时用 `cards/context_health.md` 输出短检查点，再运行 `context_checks.py` 汇总状态、返修和验收报告，最后由 `context_gate.py` 决定 `continue`、`blocked` 或 `restart`。五项 `score_context.py` 只用于离线实验和复盘，不放进制作常驻上下文。硬触发器直接要求 fresh-context。provider usage、上下文长度和缓存数据单独记录，只用于成本比较。

## 硬红线机器门禁与进化路由校验

把最容易“写了但漏执行”的工程红线从文字升级为阶段出口自动拦截：

```sh
# 1. 音频红线：黑名单 SFX（ding/高频预设）、频谱质心 <= 4kHz、动作音群密度预警、母带真峰 <= -1.0 dBTP
python3 scripts/check_audio_redlines.py --media output.mp4 --sfx-manifest sfx_manifest.json

# 2. 字幕红线：100% 逐字还原、严禁折行、视觉宽度 <= 22 / 1180px、清屏区零侵入、安全带 y=1165..1260
python3 scripts/check_subtitles.py --render subs.json --ref-srt voice.srt --clear-ranges clear.json

# 3. 剪映正圆门禁：带 `roundCorner>=0.99` 的蒙版必须对应有效 `1:1` 素材或裁剪
python3 scripts/snapshot_jianying.py draft_content.json

# 4. 三未定、创意样片未确认禁开工 & 开头样片扩片门禁（缺原话出处、原件路径或去字反证记录直接返回 1 阻断）。若导演方案的风格、节奏、素材前提或叙事顺序发生变化，还必须通过 creative_replan_confirmed
python3 scripts/validate_state.py gate project_state.json --target batch_production
python3 scripts/validate_state.py gate project_state.json --target full_expansion

# 5. 自我迭代进化路由校验（拦截对 execution_miss 盲目追加文字、拦截招式错塞进导演/剪辑）
python3 scripts/validate_state.py retro retro.json
```

音效密度默认按 `event_group` 或同镜头短时间动作音群统计并给出预警，需要本期明确选择严格模式时加 `--density-policy fail`。永久红线仍始终阻断黑名单、刺耳高频、缺失文件和削波。

## 条件式运镜证据

```sh
python3 scripts/check_motion_evidence.py visual_execution_plan.json
```

只有 `motion.required=true` 的镜头需要四帧连拍。静态读屏镜可以声明 `required=false`，不会因为没有推拉而失败。脚本检查交接字段、四帧文件和重复帧，是否真的符合导演意图仍由视觉审片确认。若镜头声明 `implementation.source_class=crisp_ui`，使用未经过 `supersampled` 或 `subpixel` 标记的 `ffmpeg_zoompan` 会被阻断。连续镜头复用同一 `container_id` 只产生 `repetition_review` 警告，不强制轮换招式。
