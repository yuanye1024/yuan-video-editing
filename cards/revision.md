# Revision Card · 局部返修

## 输入
- 用户反馈原话和词锚
- 当前项目状态
- 改前快照、保护项、授权字段

## 必须完成
1. 复现原错点，列同类范围和本轮唯一目标。
2. 写明允许改变的字段，其他字段默认保护。
3. 在独立副本修改，使用同一提取方式生成改后快照。
4. 比对原错点、同类实例、前后接缝和保护项。
5. 换片后按[重启卡](context_restart.md)重新交接独立审片，分开记录工程、技术、创意和原速带声观看结果。

## 输出
- `revision_plan.json`
- `revision_diff.json`
- `review_record.json`

## 放行条件
授权字段改到位，未授权字段无变化，原错点和同类范围均有证据，缺项明确为待查。

## 停止条件
基线不一致、素材路径失效、同类范围无法确定或发现越界改动。

## 局部时间线返修接口（`scripts/revise_timeline.py`）

- 命令：`python3 scripts/revise_timeline.py --execution EXEC.json --draft DRAFT.json --mapping MAP.json --request REQ.json --out OUT_DIR`。stdout 输出 JSON 报告，退出码 0 通过 / 1 拒绝 / 2 缺证据；只读输入，只写 OUT_DIR，不动原件。
- 定位链：用小样帧 `sample_frame` 与词锚 `word`、`segment_id`、`shot_id` 唯一命中 v2 执行单 `shots[i]`（含 `placements`、`word`）；`mapping` 以 `fps` 和 `sample`/`full` 等帧区间给出整数偏移，换算到全片帧；按 `placements` 的 id / material_id / frames 与草稿段 `shot_id` 标记收齐视频、遮罩、音频、字幕、高亮全部子轨并统一平移。只改 `target_timerange`，保留片段内部关键帧、`source_timerange` 与原始素材。
- 模式：`equal_length` 只交 `backup.json`（原草稿逐字节备份）与 `replacement.json`（等帧且素材已存在的单段替换件）；`variable_length` 只交 `patch.json`（全片插入帧、统一平移清单、分层素材与可选留白方案）。手调后一律不交整稿覆盖件，需 `manual_adjusted` 与回读后的 `draft_sha256` 一致；执行单基线与当前草稿不符须先回读，不推断手调改动。
- 留白：`request.gap_fill.kind=room_tone` 时，仅当 `mapping.room_tone` 提供原录音实测片段的 `material_id`、`source_frame`、`frames`、`verified_in_original_recording=true` 与 `evidence` 才输出对齐方案；无证据拒绝凭空补。
- 硬拒：`E[STALE_VERSION]`、`E[AMBIGUOUS_SHOT]`/`E[AMBIGUOUS_SEGMENT]`、`E[SHOT_NOT_FOUND]`/`E[MISSING_SEGMENT]`/`E[MISSING_MATERIAL]`、`E[UNLINKED_SEGMENT]`/`E[INCOMPLETE_SHIFT_GROUP]`、`E[PLACEMENT_DRIFT]`、`E[CROSS_BOUNDARY]`、`E[OVERWRITE_TARGET]`、`E[NO_ROOM_TONE_EVIDENCE]`、`E[FRAME_ALIGNMENT]`、`E[EQUAL_LENGTH_REQUIRED]`。任一报错不写任何产物。
- 边界：只校验明文 JSON 的帧关系、轨组完整性与保护项；不启动剪映，不替代实机复开、原速带声观看与 yuan 终审。
