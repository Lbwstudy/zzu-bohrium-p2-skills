# 学术 PPT 模板与格式适配 Skill (`academic-ppt-template-adapt-skill`) — 提交说明

- **对应赛题**：学术 PPT 模板与格式适配（`ppt-710fbc72` / `ARMI:2611.000103v2`）
- **提交目录结构**：根目录包含 `SKILL.md`、`SUBMISSION.md`，以及 `scripts/`（5 个 Python 3.10+ CLI 工具）、`references/`（可解释字号阶梯、安全版心、WCAG 对比度与图表等比缩放规则）、`examples/`（标明 `[EXAMPLE ONLY]` 的 5 页内容适配示意 IR）。全部为纯 UTF-8 文本文件，不含任何二进制文件、软链接或敏感凭证。

---

## 好任务

把一套学术演示稿或论文材料迁入指定的高校/会议/期刊 PPT 模板，远不止换个背景配色。通用 Agent 在模板与格式适配上的典型翻车包括：
1. **假套模板**：新建空白演示稿伪装颜色，并未真正继承目标模板的 `slideMaster`、`slideLayouts`、`theme1.xml` 与占位符结构；
2. **局部修复、后半截烂尾**：只把封面和前 2–3 页排好，第 4 页之后标题上下跳动、字体混杂、页脚与页码缺失；
3. **版式溢出与野蛮缩字**：长标题或长要点挤出文本框边界，或者把正文字号硬压到 8–9 pt 不可读；
4. **图表变形与对比度不足**：位图直接硬拉填满容器导致坐标轴与图例畸变，浅色主题字叠在浅底上无法在投影仪看清；
5. **导出失真**：pptx 看似正常，导出 PDF/PNG 后字体回退、图片丢失或页数错位。

本 Skill 以“OOXML 模板契约深度解析 → 真实母版继承迁移与整册批量归一化 → 独立全册一致性/WCAG/等比/溢出/导出对账审计”解决全部 5+1 核心痛点。

---

## 好作品

### 核心工具链
1. **OOXML 模板契约深度解析器 (`scripts/inspect_pptx_template.py`)**：直接解析任意 `.pptx`/`.potx` 目标模板底层 XML，提取精准版面尺寸（EMU/英寸/毫米/画幅比）、母版与主题 SHA-256 指纹、主题色板 + **自动 WCAG 2.1 对比度矩阵**、暗/亮背景判定、中英主题字体、**语义版式映射表 (`recommended_layout_map`)** 以及真实内容版式占位符安全包围盒，输出 `template_contract.json`。
2. **双模式真实母版继承适配器 (`scripts/adapt_deck_to_template.py`)**：
   - 同时支持**旧 `.pptx` 整册迁移至新模板 (`--source-pptx`)** 与 **结构化内容 IR 套用模板 (`--content-ir`)**；
   - 旧 `.pptx` 迁移时自动识别真实标题、完整提取**全部原生 PowerPoint 表格 (`<a:tbl>`)**、**内嵌图表自动转结构化表格 (`charts_migrated_as_tables`)**、**按空间邻近度绑定真实图注的每页多张配图**、`Source:`/`Ref:` 溯源引用条与讲者备注；
   - 原生支持封面（`title`）、章节页（`section`）、KPI 亮点指标卡（`kpi_highlights`）、双栏对比（`columns`）、主题配色表格（`table`）、**表格+配图并排分栏**、多图等比画廊（`figures`）与独立引用条（`citations`），并自动清除默认主题投影以保证 LibreOffice 矢量卡片清晰锐利；
   - 自动避让母版/版式中的非占位符 Logo 与页眉页脚横幅（`master_decorations`），按 `references/typography_and_layout_rules.json` 执行**可解释字号阶梯**（正文硬底线 ≥12 pt，标题 ≥16 pt）、**同时写入 `a:latin` 与 `a:ea` 字体**杜绝 LibreOffice 中文回退、WCAG ≥4.5:1 自动选色、**图表等比锁容缩放（畸变 ≤ 2%）**，并对**整册每一页（1..N）**锁定模板自身标题锚点（抖动 `0.0 mm`）、统一页脚与连续页码（`i / N`），输出逐页决策日志与 `evidence_map`。
3. **整册批量一致性与导出对账审计器 (`scripts/audit_template_fidelity.py`) + 契约封包 (`scripts/build_result_json.py`)**：
   - 独立比对目标模板与输出 `.pptx`，验证 `slideMaster` / `theme` SHA-256 真实继承（`template_master_inherited == true`）；
   - 定量核查全册 1..N 页标题锚点抖动（`jitter <= 2.0 mm`）、字体一致性、页脚完整性、**基于形状/单元格实际填充色的 WCAG 2.1 对比度**、源文稿表格/配图/页数无损迁移（`--source-pptx`）、内嵌图件宽高比畸变（≤2%）、文本框溢出风险，并调用 LibreOffice 导出 PDF/PNG 核对页数完全一致；最终无损保留 `case_id` 和全部 `output_contract` 字段写入 `/app/output/result.json` 并生成逐页明细报告 `template_adaptation_report.md`。

---

## 好效果

> **诚实说明**：正式评测分数与基础 Agent / Skill Agent 三案例对照结果由 Bohrium / Harbor 平台统一在评测容器内运行生成，本文不编造任何平台跑分或正式案例输出。

以下为本地完成的**双模式真实跨模板适配实测**（非正式赛题）：
1. **Harbor 提交包合规自检**：全部纯 UTF-8 文本文件，0 二进制文件与软链接，全部 5 个 Python CLI 脚本均通过语法解析与 `--help` 检查。
2. **模式 A（内容 IR → 冻结目标模板）实测**：抽取真实 `.pptx` 模板契约（`template_contract.json`），将 5 页合成内容适配进该目标模板，独立审计确认 `template_master_inherited = true`、全册标题锚点抖动 `x = 0.0 mm, y = 0.0 mm`、`unique_font_profiles = 1`、0 WCAG 违例、0 溢出、0 缺失页脚（`ok = true`）。
3. **模式 B（既有源 `.pptx` → 冻结目标模板迁移）实测**：将一份独立的 4 页既有 `.pptx` 整册迁移至目标模板，4/4 页内容与演讲备注完整迁移，同样通过 `template_master_inherited = true` 与全册批量一致性审计（`ok = true`），`build_result_json.py` 无损保留全部模拟 `output_contract` 字段。
