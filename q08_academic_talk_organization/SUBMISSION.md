# 学术报告组织与演讲设计技能包 (`academic-talk-organization-skill`)

## 好任务
针对**学术会议（Conference）、组会（Group Meeting）、学位答辩（Defense）、评审答辩（Review Panel）**四类场景，按时长精确规划主讲页数、时间分配、证据强度标注、三段式讲稿提示与独立 **Q&A Backup 附录页**。

## 好作品
采用精简 3 脚本架构（`intake.py` → `build_or_edit.py` → `verify_and_package.py`）：
- 内置 `--mode plan` 受众时长配额规划器，自动计算主讲页数、单页耗时与备份页建议；
- 自动在每页标注 `Evidence: High / Moderate / Preliminary` 徽章与 `[Pacing: ~X min]` 讲稿节奏；
- 独立生成 `BACKUP / Q&A` 附录页并输出完整 `talk_plan.json`、`provenance_report.md` 与 `result.json`。

## 好效果
显著提升学术演讲的叙事张力、受众适配度与问答准备度，同时保持 0.0 mm 标题对齐与零溢出高颜值版式。
