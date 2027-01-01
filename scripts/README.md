# 返修与视频检查

在 Skill 根目录执行，使用 Python 3.11+。输入输出放本期独立目录，下例省略目录前缀。退出码 0 仅表示本工具覆盖项通过，1 表示发现偏差，2 表示缺证据、参数或工具异常。保留每次报告，换版重新生成。

## v2 制作入口

从仓库根目录执行。使用 Python 3.11 或更新版，需本地 FFmpeg、ffprobe、Pillow、NumPy、PyYAML，测试还用 jsonschema。换槽渲染使用已安装的 Playwright 和无头 Chromium。示例中的 python 在本机指向 "$HOME/.agent-reach-venv/bin/python"。所有制作输入都留在当期独立目录。状态内的相对路径从状态文件的父目录算起，工程素材、运动取证图和音效清单内的媒体用绝对路径。制作与复盘角色见 [分工](../references/08-招皮料与全局机制.md)。最小可运行合成例见 [跨阶段测试](../tests/test_v2_workflow.py)。

### 粗剪和导演

1. 粗剪交底片、实录 SRT 和三份小文件。状态使用 workflow_version 2，rough 下的 cut、srt、words、events、issues 分别指向这五个文件。words 是按顺序的数组，逐项写 text、start、end，时间为本版底片秒数。events 是实操时刻表，每条写 id、source、start、end、state 和 scope。这里的秒数相对实操原件。输入、等待、结果、静态原文分别用 input、processing、output、source。无录屏可留空数组。issues 包含遗漏 omissions、打码 redactions 数组，可另存气口。真实素材不支持结论时留缺口。
2. 执行 rough 得到 rough_sha256，写到 [导演方案](../schemas/director_plan.schema.json)。导演读摘要和必要证据，给总纲与段落。quote_range 用实录中的连续原话。证据为 confirmed 时引用时刻表的 event、state、scope，可把需要对账的原话片段或数字按顺序写进 claims。示意、待查和缺素材分别用 illustrative、pending、source_gap，附 reason。换底片或素材会使原方案失效。
3. sample 只需已确认的风格和有效方案，可按 sample_segments 指定样段。batch_production 还要分镜和关键帧确认，storyboard_confirmed.plan_sha256 记录导演方案的文件摘要。full_expansion 再加已确认的带声开场。各项确认保留证据，以实际同意为准。v2 同一精剪依次读取包装、装轨、返修材料，不进行 v1 两次阶段重启。

~~~sh
python scripts/verify_build.py STATE --target rough
python scripts/validate_director_plan.py PLAN
python scripts/verify_build.py STATE --target sample
python scripts/verify_build.py STATE --target batch_production
python scripts/verify_build.py STATE --target full_expansion
~~~

### 精剪与独立审片

- visual_execution_plan 指向本版执行文件，写 version、director_sha256、video_sha256、draft_sha256、subtitles 和 shots。subtitles 指向精剪后另导的字幕文件。确无字幕写明 no_subtitles_reason。有音效表时指定 sfx_manifest。每镜 id 唯一，用 segment_id 继承导演目的。start_frame、end_frame 是从零开始的整数帧，含入点、不含出点。word_index 从零开始，word 保留原词。action_frame 必须在镜内。错位需给 offset_reason，气口调整可附 checks.timeline 核对成组移动。
- 剪映 placements 记录这镜应有的轨道段 id、material_id 和目标 frames 数组。实操证明镜用 evidence_clip 指到真实段。一段可拆多镜，其中一个镜头承担举证即可。只有静态原文或仅交视频时，多镜段用 proof 标出证明镜。facts 依次对照 claim、visible、verified 和 scope。程序比对记录的字面值和来源时段，实拍文字由精剪核读，独立审片复核。代码不判断论证是否成立。
- checks 可内嵌 [时间与坐标规格](shot_geometry.py) 的 timeline、geometry 或 source_recording。详见[合成正反例](../tests/test_shot_geometry.py)。需打码时在 redactions 记录对应的 shot，提交该镜最终时间线的逐帧目标和保护区。没有指定的像素对照或录屏变化区不算已核。motion 声明后检查连拍证据。返修时 revision.before 和 revision.scope 指向改前快照与允许修改的计划。
- 默认 delivery_mode 为 draft，需真实工程和内部审片副本。剪映快照的两个摘要分别取本版草稿文件与内部视频。只有交两份文件才设 dual 并提供同帧报告。仅交视频时明确指定 mp4。默认交工程不等于跳过看片。
- 设 creative_review.kind 为 final，video 指向内部合成片，manifest 指向新的审片目录下的 manifest.json，bundle 另指新的盲审目录。screening 从分段和执行文件生成验收目标，prepare 只交中性画面和审片入口。独立会话先 accept，填亲眼看到的内容，再 reveal 对照，记录原速带声全片结果和 review_record.json 后 seal。缺运行时身份、同一会话自评、跨版本沿用旧报告都不通过。delivery 还会核对本版工程报告及可见文字，具体顺序见[工程门禁](../cards/engineering_gates.md)。工具通过后仍由 yuan 终审。

~~~sh
python scripts/verify_build.py STATE --target screening
python scripts/check_creative_review.py prepare STATE
python scripts/verify_build.py STATE --target delivery --details
~~~

### 编排库与换槽

查询返回 choices 和 blocked。文字里的素材数量只作线索，明确缺少的结果放在 blocked，附缺口和可先拍的部分。未核实的建议可供构思，不能作为实证。只按口播选招，避免把“没有素材”里的关键词当成正面依据。示意和原创仍可自由设计。

实测横评选 E2 时，在导演段的 evidence.results 写对象到时刻表 ID 的映射，如 {"甲":"r1","乙":"r2","丙":"r3"}，event 引用其中之一。不限于三家，数量按本句和实际对象核对。其他实测对比也可直接用 results。只提问或解释原理可用 illustrative，不挂实测结果。每条事件的 subject 对应名字，scope 是共同输入和条件，state 用 output 或明确为结果的静态 source（role 为 result）。同一份录屏可指向不同结果时段。静态数值用 display 写明完整上屏值，可选 metric 为 bytes 时直接按原文件大小核对，如 250 B。换料先更新粗剪摘要。

bind 只取指定段，先核对本版底片、全部时刻表摘要及对应原件，再返回对象、渲染文字、源文件和时段。它不改变审批状态，也不替代 sample。默认交工程时，精剪在举证镜的 result_clips 里用相同的名字关联剪映片段 ID。静态数字用可编辑文字，按“名字 空格 数值”整行回读，原图或录屏用真实素材轨。可分镜交代，合起来覆盖全部对象。缺料对所在段生效，不限制无关样段。该检查核文件、字面值和时段，源头是否真是同题、是否可读仍由人审。

只在刷新外部库时执行首四条。外部来源清单在 [reference_inventory.py](reference_inventory.py)，新增来源先核实作者和实际路径。命令不搜索个人片库。不递归读取剪映主目录或工程子草稿。windows 按半秒取帧，最大变化窗口只作定位，不算实际切镜。模板按文件摘要去重，只读明文。剪映实际加载、缓存重绑和原片同帧比对不在结构检查内。

~~~sh
python scripts/reference_inventory.py
python scripts/reference_windows.py
python scripts/native_snippet.py batch
python scripts/arrange.py build
python scripts/arrange.py query "同样的提示词，三家谁做得好" --assets "三份结果" --skin 大师
python scripts/arrange.py bind STATE 横评段ID
python scripts/arrange.py compose shot.json --out shot.mp4
~~~

shot.json 可用以下内容。E1 前后对照、E2 三家同题、F4 算账、I3 跨镜标题、J4 资源引导可替换文案。images 可不填，或逐槽提供路径和 null。只用当前素材，输出独立 960×720、30fps 无声视频层。需要剪映原生文字、精确操作和配音时仍由精剪另做。其他招式按查询返回的参考、白模或试验片段取用。

~~~json
{"id":"E2","skin":"neon-geek-dark","slots":["方案甲","方案乙","方案丙"],"caption":"同一条输入","frames":90}
~~~

大师样包用 python scripts/neon_pilot.py "$HOME/YuanWork/自媒体工作夹/公共素材/动画风格库/剪辑参考/neon-geek-dark/kit" 重建，pilot/episode.json 是可改槽位。负例为模拟，示范层无声，听点用原声片段。原生片段用 native_snippet.py inject --source 明文模板 --window 0,3 --out-dir 新目录，跨界关键帧无法判定时换窗口。结构兼容性批测按实际软件版本再跑，不能抵剪映实机验证。

原生片段复用前先用 `native_snippet.py` 读取明文模板、原件摘要和运行时 `Info.plist`。`reuse_snippet_to_plate` 只允许注入 1440×1080 空白底板的指定空轨，回读结果固定为 `structural_only`，应用验证另交独立应用实测记录和实录视频。结构结果不能代替剪映导入、播放和同帧验收。

局部返修用 `revise_timeline.py`。它以 `sample_frame + word + segment_id + shot_id` 定位，按整数帧映射平移整组子轨。等长只交备份和替换件，变长只交分层补丁。输入版本、草稿摘要、房间底噪证据或轨组不完整时拒绝写产物，不覆盖手调原稿。

### 定版结算

首扫和制作都不计用量。只对今后明确提交的一期执行 python scripts/arrange.py settle RECEIPT。先通过 delivery，若手调变动要以最终草稿重新对时审片。保留最终发布导出与审片副本，工具按保留片段的首、中、尾帧做缩略图抽样，不能据此断言全片像素一致。片段与招式的对应由精剪在最终时间线上核对，不做无人确认的语义识别。

- RECEIPT 为 JSON，含 episode、version、state、state_sha256、draft_sha256、published_export、published_sha256。相对路径以该文件所在目录为准。confirmed_by_yuan、placements_reviewed 必须为 true，confirmation 保留实际确认依据。没有确认就留空不结算。
- 执行文件可在每镜标记 library_ids。仅在结算时用 shots 对应所有镜号，每镜 retained 是留用的招或风格编号到实际轨道段 id 的映射，没留用写空对象。原创片段用 original，收到明确肯定附 yuan_praise。approved 与 signature 只列 yuan 认可或指定为招牌的编号。
- 按实际定版顺序登记，同一期不会重复加一，冲突版拒收。自注册算起连续七个不同定版期次没留用才折叠，不删除。两期实用且认可才升主力，近三期用过的降序，传 --history 可提示本期连续第三次，招牌豁免。原创连续三期或收到明确肯定进候选。低层 library_lifecycle.py 的手录模式仅供隔离实验。

下文含 v1 项目、旧阶段交接及实验复盘的专项命令，v2 日常流程以上述入口为准。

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

本地回归需要 ffmpeg、ffprobe、numpy、Pillow 和 jsonschema。依赖齐全用 `python3 -B -m unittest discover -s tests`，也可用 `uv run --no-project --with pillow --with numpy --with jsonschema python -B -m unittest discover -s tests`。

## 视觉自审记录

按 [验收卡](../cards/review.md) 使用。准备脚本需要 ffmpeg、ffprobe、Python 的 numpy 和 Pillow。只读零起点、恒定帧率成片，写入新目录。工程生成清单后先走[独立创意审片](#独立创意审片)，封存后再进入带声验收。单项检查通过只代表该项。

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

首次接手单列 bootstrap。各阶段只列本轮默认规则，专项按风险补读。核对实际 loaded_files 用 check_context.py，对照读取清单的缺项与越界。独立审片不能加 --project-state，脚本自己核对状态。输出的字符量用于比较上下文成本，不能直接等同模型 Token。项目状态必须另列，不能把历史聊天全文当状态。

```sh
python3 scripts/context_manifest.py director --project-state /abs/path/PROJECT_STATE.md > context_director.json
python3 scripts/context_manifest.py acceptance --project-state /abs/path/PROJECT_STATE.md > context_acceptance.json
```

制作结束记录实际读取模块、重复读取、模型、推理档位、Token、人工介入时间和漏执行项。若实际读取超出白名单，标为上下文偏离，不把它计入优化后的成本。

## 阶段卡与经验库

`cards/` 是执行层，`references/` 是经验库。上下文清单默认只包含阶段卡。需要历史反例时只引用对应小节，不把整篇经验库复制进上下文。

## 干净上下文和 Token 记录

v1 的阶段切换、上下文压缩、模型切换、版本冲突或连续两次返修失败时，按 `cards/context_restart.md` 写项目状态并重启。重启只读取状态、当前阶段卡和最小证据，不复制整段聊天。

`run_ledger.py` 记录可核实的加载字符量和模型条件。除非 provider 返回 usage，否则 `provider_usage` 必须为 `null`，不能把字符数除以四冒充真实 Token。

如果本轮生成了执行收据，加 `--receipt receipt.json`，台账会同时记录收据字符数和 1,200 字符预算是否超限。

## 上下文越界检查

模型返回的 `loaded_files` 必须和本轮 manifest 对照。额外读取不是“优化后成本”，报告为 `context_violation`，并把越界文件列出。阶段卡不能阻止模型自行读取，所以必须用这个结果拒绝把越界运行计入通过数据。

## 长会话重启机制

长会话实验区分当前会话继续、生产阻塞和 fresh-context 重启。发现规则漏执行、版本冲突或阶段切换时，按 `cards/context_restart.md` 生成交接包。`check_restart.py` 会核对项目状态哈希，哈希不一致时阻止恢复。实验记录长会话和重启会话的恢复准确度、漏项、人工纠正和上下文读取量，不能只比较文件字符数。

阶段边界生成交接包后，由助手触发当前线程的 fresh-context。独立审片改用下方专用入口，跳过通用交接命令。仓库脚本负责生成和校验交接包，不能自行调用 T3 Code 创建会话。

```sh
python3 scripts/prepare_restart.py project_state.json restart_record.json \
  --trigger phase_change \
  --reason "准备局部返修" \
  --source-session current-thread \
  --next-action "读取导演交接包" \
  --allowed-read cards/context_restart.md \
  --allowed-read cards/revision.md \
  --allowed-read project_state.json \
  --next-phase revision
python3 scripts/check_restart.py restart_record.json project_state.json
# 由助手在新会话接收，resume.json 选未用过的路径
python3 scripts/accept_restart.py accept restart_record.json project_state.json resume.json
```

### v1 视觉包装和工程交接

整期制作在状态里配置两个独立的新目录。导演计划按下方约定。未做包装的直接验片或单段技术检查无需伪造包装记录。

```json
{
  "phase_handoffs": {
    "packaging": {"bundle": "handoffs/p1", "inputs": ["source_index.json"]},
    "engineering": {"bundle": "handoffs/e1", "inputs": ["asset_manifest.json"]}
  },
  "visual_execution_plan": "visual_execution_plan.json"
}
```

导演交接时运行 `python3 scripts/phase_handoff.py prepare STATE packaging`。助手按[重启卡](../cards/context_restart.md)把结果中的 handoff 发给当前线程。新上下文执行返回的 accept 命令，按实际读取填写 loaded.json。包装沿用导演原件的镜号、意图和版本，交出实施方案。状态转入包装后，在包装会话运行 `python3 scripts/phase_handoff.py prepare STATE engineering`。工程接收后同样记录实际读取，运行 `python3 scripts/phase_handoff.py verify STATE`。每次交接使用新目录，核对授权、读取、输入内容和两次会话变化。工程取证单独存放，不改冻结方案。已声明包装的项目在发起审片和批量放行时自动复查。脚本返回待发送参数，真正排队仍由助手调用 T3 工具。

## 跨 Harness 上下文健康度

运行时用 `cards/context_health.md` 输出短检查点，再运行 `context_checks.py` 汇总状态、返修和验收报告，最后由 `context_gate.py` 决定 `continue`、`blocked` 或 `restart`。五项 `score_context.py` 只用于离线实验和复盘，不放进制作常驻上下文。硬触发器直接要求 fresh-context。provider usage、上下文长度和缓存数据单独记录，只用于成本比较。

## 独立创意审片

工程在状态文件中设置下列字段。相对路径以状态文件所在目录为准，每次交接选择新目录。导演计划保留同版 version、plan_basis、shots（id 或 shot、intent）。style 等于 style_confirmed.artifact。项目条件变化时更新状态，旧计划保留原依据，重新判断后再交新计划。

```json
{
  "director_plan": "director_plan.json",
  "plan_basis": {"style": "style-v2", "rhythm": "允许章节留白", "sources": "素材清单-v3", "narrative": "见闻引出痛点"},
  "creative_review": {"kind": "sample", "video": "sample.mp4", "manifest": "pack/manifest.json", "bundle": "review-01"}
}
```

1. 运行 `python3 scripts/validate_state.py gate STATE --target sample` 查风格、方案前提及素材。仅试样时沿用当前授权，分镜和定样确认在批量前核验。重导和缺口确认分别用 creative_replan_confirmed 和 source_gap_resolved，依据绑定当次状态。旧版先补真实依据。
2. 工程用 prepare_visual_review.py 对本轮独立导出的整段视频生成清单，旧清单缺 image_sha256 时在新目录重新取图。运行 `python3 scripts/check_creative_review.py prepare STATE`。助手给返回的 handoff 补当前 threadId，用 t3_thread_send 排队发起同线程 fresh-context。新会话只接收脚本、状态路径和创意审片卡，禁止附排错记录或提前告知意图。
3. 新会话依次运行同一脚本的 `accept STATE`、`reveal STATE`、`seal STATE`。先填 blind.json 的 observed，再按 review.json 的实际意图填写同版证据。已锁定观察不覆盖。原速连续看完全段后填写 checks.playback 的 continuous=true、speed=1 与播放证据。任何失败或待查都不能放行。换片或重新交接使用新 bundle。
4. 生产门禁直接核验凭证、媒体、镜头范围及报告，派生 creative_review_confirmed。手填通过无效。已有显式否决仍需解除。样片用于 batch_production 和 full_expansion，后者还需开头样片确认。定版改用 kind=final，对整片执行相同隔离流程并完成 manifest 同目录的 review_record.json，再跑 delivery。独立审片不替代技术验收、听审和 yuan 的最终决定。
5. `verify STATE` 可单独核对。不同运行时会话和申报过的读取路径只提供流程证据。当前使用 CODEX_SESSION_ID，缺失或相同时拒收。工作区可写，凭证用于防漏步和误用旧版，不能对抗蓄意改写文件或环境。脚本不能验证审美、是否真正播放或是否偷偷读过历史。

## 独立审片 A/B

按[对照卡](../cards/creative_review_ab.md)准备两版。运行 `python3 scripts/compare_review_runs.py BEFORE_STATE AFTER_STATE`，传入项目状态文件。脚本核验盲看记录与同版证据，列出共同镜号和差异。缺播放或观察证据仍待查。

## 硬红线机器门禁与进化路由校验

把最容易“写了但漏执行”的工程红线从文字升级为阶段出口自动拦截：

```sh
# 1. 音频红线：黑名单 SFX（ding/高频预设）、频谱质心 <= 4kHz、动作音群密度预警、母带真峰 <= -1.0 dBTP
python3 scripts/check_audio_redlines.py --media output.mp4 --sfx-manifest sfx_manifest.json

# 2. 字幕红线：100% 逐字还原、严禁折行、视觉宽度 <= 22 / 1180px、清屏区零侵入、安全带 y=1165..1260
python3 scripts/check_subtitles.py --render subs.json --ref-srt voice.srt --clear-ranges clear.json

# 3. 透明轨、装轨素材和剪映门禁
python3 scripts/check_transparency.py v2/*.mov > alpha.json
python3 scripts/check_timeline_assets.py v1_material_manifest.json --draft draft_content.json > slots.json
python3 scripts/check_media.py movie.mp4 --fps 30 --size 1920x1440 --frames "$FRAMES" --render-source-sha256 "$MP4_SOURCE" > media.json
python3 scripts/snapshot_jianying.py draft_content.json "$DRAFT_SOURCE" "$MP4_SHA256" > snapshot.json
python3 scripts/check_delivery_consistency.py media.json snapshot.json --pairs pairs.json > consistency.json
python3 scripts/check_audience_text.py visible_text.json --report copy.json

# 4. 样片前核验导演依据。状态标记 creative_replan_required 时核验重判确认。批量、扩片、定版分别查验同版审片凭证和对应确认
python3 scripts/validate_state.py gate project_state.json --target sample
python3 scripts/validate_state.py gate project_state.json --target batch_production
python3 scripts/validate_state.py gate project_state.json --target full_expansion
python3 scripts/validate_state.py gate project_state.json --target delivery

# 5. 自我迭代进化路由校验（拦截对 execution_miss 盲目追加文字、拦截招式错塞进导演/剪辑）
python3 scripts/validate_state.py retro retro.json
```

音效密度默认按 `event_group` 或同镜头短时间动作音群统计并给出预警，需要本期明确选择严格模式时加 `--density-policy fail`。永久红线仍始终阻断黑名单、刺耳高频、缺失文件和削波。

### 报告与输入

- V1 只用于独立预切、原速装轨的单镜。按分镜给出目标，不从已装入素材反推。清单的 clips 按轨道顺序排列，路径相对清单。默认第一条视频轨，也可给 track_id。例 `{"clips":[{"id":"S1","path":"a.mp4","start_frame":0,"target_frames":120}]}`。可给原定素材的 expected_sha256。默认帧差容许 2 帧，实际槽位按帧精确对比。实录均值低于 35 标出，设计暗底逐镜写 allow_dark 和 dark_reason。透明轨有限抽样、没有低透明像素均记待查。
- 两路构建分别在构建时保存同一份源文件清单的 SHA-256（含路径、文件摘要和渲染版本），作为 MP4_SOURCE 和 DRAFT_SOURCE。MP4_SHA256 来自 media.json 的 sha256。历史无记录时不要倒填。pairs.json 是数组，填写从零开始的项目帧号和同帧图片路径。例 `[{"frame":100,"mp4":"a.png","jianying":"b.png"}]`。仿真用 `{"frame":100,"mp4":"a.png","mode":"premultiplied","overlay":"v2.png","background":"base.png"}`，底图包含其他可见层。路径相对 pairs.json。核对取图时间和遮挡范围，脚本仅比较所给 RGB 图像，默认平均绝对误差上限为 1/255。仿真不能证明剪映实开效果。
- 生产状态的 engineering_checks 逐项填 alpha、timeline_assets、jianying、delivery_consistency。适用项写 `{"applicable":true,"report":"alpha.json","report_sha256":"报告文件摘要"}`，不涉及的项写 `{"applicable":false,"reason":"本轮仅审单轨样片"}`。用 `shasum -a 256 alpha.json` 取报告摘要。已交剪映草稿须提供 jianying_draft 路径，本版审片视频用作对照。两路文件和摘要都要与本版一致。
- audience_text 写 `{"source":"visible_text.json","report":"copy.json"}`，有其他来源在 additional 数组继续列同样的对象。汇总上屏字，包括字幕、标签和动画。HTML 或 JS 源码只作补查，注释和动态拼字需实看。没有文字时明确给 `{"texts":[]}`。检查完成后填写 gates.engineering_confirmed.confirmed 与 gates.audience_text_confirmed.confirmed。即使为 true 仍校验原件与报告。

## 条件式运镜证据

```sh
python3 scripts/check_motion_evidence.py visual_execution_plan.json
```

只有 `motion.required=true` 的镜头需要四帧连拍。静态读屏镜可以声明 `required=false`，不会因为没有推拉而失败。脚本检查交接字段、四帧文件和重复帧，是否真的符合导演意图仍由视觉审片确认。若镜头声明 `implementation.source_class=crisp_ui`，使用未经过 `supersampled` 或 `subpixel` 标记的 `ffmpeg_zoompan` 会被阻断。连续镜头复用同一 `container_id` 只产生 `repetition_review` 警告，不强制轮换招式。
