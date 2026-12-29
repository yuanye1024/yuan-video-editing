# 独立审片 A/B 对照卡

## 条件

同一项目，两版各自有导演原件、样片、编号图与独立交接目录。状态填相同 `project_id`。先确定两版共同的观看任务和对应镜号。观众目标不同或只在一版出现的镜头，单列差异。比较不同成片只能说明问题分布。

## 执行

1. 两版分别按[独立审片卡](creative_review.md)准备。配对盲看时随机编号，两组观察都写完才揭示任一版意图。出现问题如实记录，未播放留待查。仅通过的报告可以放行，失败样本也参与统计。
2. 对照已核实的观众反馈，区分「审片已发现」与「审片漏报」。泛化素材、静音理解、重复包装分别看。没有外部判定时不推算漏检率。
3. 运行 `python3 scripts/compare_review_runs.py A/state.json B/state.json --outcomes feedback.json`。可选反馈文件按 before 和 after 各列 confirmed_issues、missed_issues（同一组问题编号的子集）、revision_count、manual_minutes 和 yuan_verdict。缺失项留空。

## 结果边界

只统计共同镜号及各项证据，单列待查和两版差异。要判断隔离本身是否减少漏检，需要同一批样片在原流程与隔离流程下的独立记录，以及 yuan 对漏项的复核。对照结果不能用于交付放行。
