# 交付验收

## 输入
本版工程、交付物、独立审片记录和验收范围。先核对版本。返修范围包含原错点、同类、前后接缝和保护项。

## 读取边界
沿用同版审片包。按需查[审片命令](../scripts/README.md#视觉自审记录)。不要将技术排错历史带回盲看。

## 必须完成
1. 核对独立审片结果。按同版盲看记录填写静音实见，标明遮字限制。缺项或换片重新独立审片，不能用技术报告补填。
2. **逐句核对**。按 manifest 全镜核对首中末与接缝，高风险和疑点再看 detail、crop，写 detail_evidence。在说到对象的那一拍找对应画面。实操追到切走前，分清本句要求和实际可见的进度（required_state / observed_state）。输入 input、处理中 processing、出现具体输出 output，看不清用 unknown。检查圈注出现、移动和消失时的原尺寸局部，再看整幅有无遮挡。
3. **原速带声连续播放**。记录播放器、实际区间、读屏、词画同步、接缝和听感。抽帧标 continuous=false，只能证明所见帧。声明了运镜或聚焦的镜头补看四帧连拍条，并核对连拍变化是否服务交接包写明的注意力目的。静态读屏镜不强行补运动证据。缺实播或听音就标待查。
4. 工程回读、技术检查与上述观看分开验。音轨/SFX 必过 `check_audio_redlines.py` 的永久红线，密度按动作音群给出预警；字幕必过 `check_subtitles.py`。交付前看全片总览、条件式运镜连拍条并整条耳听混音。专项按需查 references/06-验收清单.md。

## 输出
沿用验收表，按 schemas/visual_review.schema.json 导出视频审片记录。每项用唯一 ID，未看项也列入范围。执行 `python3 scripts/check_visual_review.py review_record.json <project_version> manifest.json`。复盘时才用同版外部反馈核对漏检和误报。

## 放行条件
工程、技术、创意、原速带声四类本版证据齐全。定版运行 `validate_state.py gate STATE --target delivery`，核对全片独立审片与同版观看记录。最终创意由 yuan 亲审。

## 停止条件
版本不符或证据不足记 pending。已证实的问题记 fail 并定位到帧或时段。任一项未过都不能定版。
