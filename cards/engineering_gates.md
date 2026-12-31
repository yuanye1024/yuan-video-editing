# 工程门禁卡

## 输入

- 本版 MP4 或透明轨
- V1 装轨素材清单
- 剪映 `draft_content.json`
- MP4 报告、剪映快照和同帧对照图

v2 以实际草稿文件的 SHA-256 为 RENDER_SOURCE_SHA256，内部审片文件为 MP4_SHA256。仅交工程可将双交付对照列为不适用。两种文件均交付时需同帧对照。

## 必须执行

1. V2 透明轨运行 `python3 scripts/check_transparency.py V2_alpha.mov`。低 Alpha 彩色像素必须符合预乘约束。
2. V1 预切素材用 `python3 scripts/check_timeline_assets.py v1_material_manifest.json --draft draft_content.json`。按独立时间线的目标帧数查实际文件和槽位，实录检查平均亮度。设计底板逐段说明依据。
3. 剪映工程运行 `python3 scripts/snapshot_jianying.py draft_content.json RENDER_SOURCE_SHA256 MP4_SHA256`。圆角宽高比、`enable_video_mask`、羽化边界和引用媒体必须通过。
4. 双交付从构建时保存的源码清单取摘要。运行 `python3 scripts/check_delivery_consistency.py media.json jianying_snapshot.json --pairs pairs.json`。对照同帧，分清实际输出和预乘仿真。
5. 上屏文字导出后运行 `python3 scripts/check_audience_text.py visible_text.json --report audience_text.report.json`。报告和状态文件绑定同一源哈希。

## 输出

- `alpha_report.json`
- `timeline_assets_report.json`
- `jianying_snapshot.json`
- `delivery_consistency_report.json`
- `audience_text.report.json`

## 放行条件

所有适用报告为 `pass`，在 `engineering_checks` 中保存报告路径和摘要。不适用项写 `applicable=false` 和原因。按本版样片或定版核验，替换或缺报告、`fail` 或 `pending` 均阻断放行。

## 说明

这些脚本只能证明文件关系和可计算的工程条件。剪映实际打开效果、完整播放和创意判断仍要在目标软件与独立审片阶段确认。
