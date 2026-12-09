# 科研数据图表生成与编辑 Skill (`scientific-data-chart-skill`) — 提交说明

- **对应赛题**：科研数据图表生成与编辑 Skill（`challenge-1bd90d8a` / `ARMI:2611.000059v2` / workorder: `source_value_chart`）
- **提交目录结构**：根目录包含 `SKILL.md`、`SUBMISSION.md`，以及 `scripts/`（6 个 stdlib-first Python 3.10+ CLI 工具）、`references/`（5 大期刊样式预设与标注核验清单）、`examples/`（标明 `[EXAMPLE ONLY]` 的最小合成 CSV 与多面板图表规范）。全部为纯 UTF-8 文本文件，不含任何二进制文件、软链接或敏感凭证。

---

## 好任务

科研人员交付给论文、答辩和评审报告的数据图，核心要求不是“视觉炫酷”，而是**“图上每一根柱子、每一个数据点、每一段误差线与每一处标注都与源数据表严丝合缝，且换期刊样式、改标注或审稿返修时仍可编辑、可回溯”**。通用 Agent 在科研数据作图中的典型隐患包括：
1. **数值与源表脱节**：大模型手工转抄数据导致数值漂移、取整失真，或图成之后无人能查清某个柱高对应 CSV 的哪几行；
2. **标注与实体硬伤**：遗漏坐标轴单位或量级写错、未声明误差线是 SD 还是 SEM/CI、样本量 `n` 缺失、基因/蛋白/化合物/实验组名拼错、图例与系列错配；
3. **样式不可复用与不可编辑**：换期刊版式（如 Nature → IEEE / Cell / 中文双语）必须重写整段代码，或导出位图/文字转曲导致审稿返修成本极高；
4. **中文乱码**：未检测系统字体栈，导出 PDF/PNG 后中文标注变为方框。

本 Skill 将“真实数据表探查 → 声明式期刊规范出图 → 图元级双向源数据绑定 → 独立回源重算审计 → 源保真期刊换肤编辑”做成可复跑的工程闭环。

---

## 好作品

### 核心工具链与流程
1. **环境与数据表探查 (`scripts/probe_env_and_case.py` + `scripts/inspect_data_table.py`)**：自动发现 `/input/case.json`、`output_contract`、可用中英文字体栈与真实数据表（CSV/TSV/XLSX/JSON），统计列名、缺失值、量级范围、重复样本量 `n` 及科学实体精确拼写清单。
2. **源数据直连多面板绘图引擎 (`scripts/render_chart.py`)**：
   - 支持 7 种科研常见图型（`bar`、`grouped_bar`、`stacked_bar`、`line` 含 SD/SEM/CI95 误差线或置信带、`scatter`、`box`、`heatmap`）及多面板自动排版（`a/b/c` 或 `A/B/C`）；
   - 内置 5 套色盲友好、灰度可分辨的期刊样式预设（`references/journal_styles.json`：Nature、Science、Cell、IEEE、Academic_CJK）；
   - **双向源数据溯源**：不仅产出 `source_mapping.json`（含 `primitives[]` 正向表与 `row_to_primitives{}` 反向索引），还把 `data-source-file`、`data-source-rows`、`data-value`、`data-error`、`data-error-type`、`data-n` 直接写入每个 SVG 图元属性，真正实现“点图查行、按行找图”；
   - 所有文字严格保留为可编辑 `<text>`，并自动按 `rsvg-convert` → `inkscape` → `cairosvg` → `pymupdf` 导出真实 PDF 与 ≥300 DPI PNG 预览。
3. **独立回源重算与标注审计 (`scripts/audit_chart_annotations.py`)**：独立重新读取磁盘上的原始数据表，逐一复算每个图元的均值/中位数、SD/SEM/CI95 与样本量 `n`（容差 `1e-4`），同时校验 SVG DOM 属性、轴单位、误差线定义披露、科学实体精确拼写、图例与系列 1:1 对应及中文字体安全。
4. **源保真期刊换肤与文字补丁 (`scripts/restyle_or_edit_svg.py`)**：针对已有可编辑 SVG，可在完全不改动数据坐标与源绑定属性的前提下，一键切换期刊配色/字体预设或定点修正标题/轴标签，并输出前后对比 `change_records.json`。
5. **契约封包 (`scripts/build_result_json.py`)**：严格保留 `case_id` 及原 `output_contract` 的全部必需字段，输出诚实、完整的 `/app/output/result.json`。

### 适用边界
- 聚焦科研数据图表生成、期刊样式适配、标注核验与双向源数据关联；**不替代统计分析方法的选择与显著性重算**（显著性标记严格溯源至输入表格或原论文文本，绝不凭空编造 p 值）。

---

## 好效果

> **诚实说明**：正式评测分数及基础 Agent / Skill Agent 三案例对照结果由 Bohrium / Harbor 平台统一在评测容器中执行产生，本文不虚构任何平台跑分或正式测试答案。

以下为我们在本地使用合成示例数据（`examples/minimal_data.csv` 与 `examples/minimal_chart_spec.json`，非正式赛题）跑通的端到端工程实测验证：
1. **Harbor 提交包合规自检**：全部纯 UTF-8 文本文件，0 二进制文件与软链接，全部 6 个 Python CLI 脚本均通过语法检查与 `--help` 测试。
2. **双面板生成 + 双向溯源实测**：以 36 行合成催化动力学数据表生成双面板 Nature 风格图表（Panel a 分组柱状图 + SD 误差线 + 显著性括号；Panel b 动力学折线图 + SEM 误差线），自动绑定 21 个图元与全部 36 行源数据反向索引，成功导出真实矢量 PDF 与 300 DPI PNG。
3. **独立回源审计实测**：`audit_chart_annotations.py` 独立重读 `minimal_data.csv`，21/21 图元数值、误差线与样本量 `n=3` 全部精确核验通过（`ok = true`, 0 issues），实体拼写、图例对应与误差线定义披露全部通过。
4. **源保真换肤实测**：在不重算数据的前提下，将生成的 Nature SVG 一键切换至 `IEEE` 预设并修改标题，输出完整 `change_records.json` 且保持 21/21 图元回源校验 100% 通过。
