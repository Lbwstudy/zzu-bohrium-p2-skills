# 论文转学术 PPT 技能包 (`paper-to-academic-ppt-skill`)

## 好任务
面向科研论文汇报与组会交流，将 PDF/Markdown/LaTeX 论文直接转化为**证据可溯源、图表原生可编辑、结构清晰**的学术 PPT（`.pptx` + `.pdf` + 逐页 PNG 预览）。

## 好作品
采用精简 3 脚本流水线（`intake.py` → `build_or_edit.py` → `verify_and_package.py`）：
- 自动提取论文正文、章节标题、图表题注与内嵌原图；
- 严格区分 `This Work` / `Prior Work` 与 `Experimental Data` / `Schematic` 标签，支持原生表格、KPI 卡片、锁纵横比插图与双栏自动防溢出；
- 自动配套三段式演讲备注、`evidence_map.json`、`provenance_report.md` 与 `result.json`。

## 好效果
单轮即可完成稳定排版、零标题抖动、中英文字体统一渲染及 LibreOffice 隔离预览导出，避免信息幻觉与版面拥挤。
