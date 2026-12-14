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
1. **OOXML 模板契约深度解析器 (`scripts/inspect_pptx_template.py`)**：直接解析任意 `.pptx`/`.potx` 目标模板底层 XML，提取精准版面尺寸（EMU/英寸/毫米/画幅比）、母版与主题 SHA-256 指纹、主题色板 + **自动 WCAG 2.1 对比度矩阵**、中英主题字体，以及全部 SlideLayout 与占位符精确包围盒，输出 `template_contract.json`。
2. **双模式真实母版继承适配器 (`scripts/adapt_deck_to_template.py`)**：
   - 同时支持**旧 `.pptx` 整册迁移至新模板 (`--source-pptx`)** 与 **结构化内容 IR 套用模板 (`--content-ir`)**；
   - 在 Harbor 环境中基于 `python-pptx` 原生继承目标模板母版与版式；在无 `python-pptx` 环境中通过模板字节保真继承引擎将目标模板的 `slideMasters/*`、`slideLayouts/*`、`theme/*` 原封不动写入输出 `.pptx`；
   - 按 `references/typography_and_layout_rules.json` 执行**可解释字号阶梯**（正文硬底线 ≥12 pt，标题 ≥16 pt）、WCAG ≥4.5:1 自动选色、**图表等比锁容缩放（畸变 ≤ 2%）**，并对**整册每一页（1..N）**统一锁定标题锚点、字体栈、页脚与连续页码（`i / N`），输出逐页决策日志 `adaptation_report.json`。
3. **整册批量一致性与导出对账审计器 (`scripts/audit_template_fidelity.py`) + 契约封包 (`scripts/build_result_json.py`)**：
   - 独立比对目标模板与输出 `.pptx`，验证 `slideMaster` / `theme` SHA-256 真实继承（`template_master_inherited == true`）；
   - 定量核查全册 1..N 页标题锚点抖动（`jitter <= 2.0 mm`）、字体一致性、页脚完整性、逐项 WCAG 对比度、内嵌图件宽高比畸变（≤2%）、文本框溢出风险，并调用 LibreOffice 导出 PDF/PNG 核对页数完全一致（缺 `soffice` 时诚实记录限制）；最终无损保留 `case_id` 和全部 `output_contract` 字段写入 `/app/output/result.json`。

---

## 好效果

> **诚实说明**：正式评测分数与基础 Agent / Skill Agent 三案例对照结果由 Bohrium / Harbor 平台统一在评测容器内运行生成，本文不编造任何平台跑分或正式案例输出。

以下为本地完成的**双模式真实跨模板适配实测**（非正式赛题）：
1. **Harbor 提交包合规自检**：全部纯 UTF-8 文本文件，0 二进制文件与软链接，全部 5 个 Python CLI 脚本均通过语法解析与 `--help` 检查。
2. **模式 A（内容 IR → 冻结目标模板）实测**：抽取真实 `.pptx` 模板契约（`template_contract.json`），将 5 页合成内容适配进该目标模板，独立审计确认 `template_master_inherited = true`、全册标题锚点抖动 `x = 0.0 mm, y = 0.0 mm`、`unique_font_profiles = 1`、0 WCAG 违例、0 溢出、0 缺失页脚（`ok = true`）。
3. **模式 B（既有源 `.pptx` → 冻结目标模板迁移）实测**：将一份独立的 4 页既有 `.pptx` 整册迁移至目标模板，4/4 页内容与演讲备注完整迁移，同样通过 `template_master_inherited = true` 与全册批量一致性审计（`ok = true`），`build_result_json.py` 无损保留全部模拟 `output_contract` 字段。
