# 科研数据图表生成与编辑 Skill (`scientific-data-chart-skill`) — 提交说明

- **对应赛题**：科研数据图表生成与编辑 Skill（`challenge-1bd90d8a` / `ARMI:2611.000059v2` / workorder: `source_value_chart`）
- **提交目录结构**：根目录包含 `SKILL.md`、`SUBMISSION.md`、`GITHUB_URL.txt`，以及 `scripts/`（7 个 stdlib-first Python 3.10+ CLI 与可复用引擎模块）、`references/`（5 大期刊样式预设与 6 维度标注核验清单）、`examples/`（标明 `[EXAMPLE ONLY]` 的最小合成 CSV 与多面板图表规范）。全部为纯 UTF-8 文本文件，不含任何二进制文件、软链接或敏感凭证。

---

## 好任务

科研人员交付给论文、答辩和评审报告的数据图，核心要求不是“视觉炫酷”，而是**“图上每一根柱子、每一个数据点、每一段误差线与每一处标注都与源数据表严丝合缝，且换期刊样式、改标注或审稿返修时仍可编辑、可回溯”**。通用 Agent 在科研数据作图中的典型痛点包括：
1. **复杂原始表解析失真**：Nature/Cell 生物学 Source Data 常见多 Sheet Excel、前导标题横幅行、宽表重复样本（每列一个实验组）或预聚合均值/SD 表，普通脚本易读错行号、漏读后续 Sheet 或对预聚合数据二次平均；
2. **数值与源表脱节**：大模型手工转抄数据导致数值漂移，或图成之后无人能查清某个柱高/点位对应源表的哪一 Sheet、哪几行；
3. **编辑已有外部图稿失效**：遇到第三方 Matplotlib/R/Inkscape 生成的无自定义 `id` SVG 底稿时，常规脚本改不动配色、找不到标签，甚至不小心改动数据坐标或把文字转曲为不可编辑 `<path>`；
4. **标注与导出硬伤**：遗漏轴单位或量级写错、未披露 SD/SEM/CI、基因/蛋白/化合物拼错、图例错配、中文导出变方框（豆腐块）或分辨率不足 300 DPI。

本 Skill 将“多 Sheet/宽表源数据探查 → Matplotlib 可编辑 SVG 双引擎出版级出图 → 图元级双向源数据绑定 → 通用第三方 SVG 几何不变性换肤编辑 → 独立回源重算与视觉导出审计 → 契约化交付报告”打通为完整工程闭环。

---

## 好作品

### 核心工具链与流程（V3 双引擎架构）
1. **环境与多表/宽表探查 (`scripts/probe_env_and_case.py` + `scripts/inspect_data_table.py`)**：
   - 自动发现 `/input/case.json`、`output_contract`、系统可用中英文字体栈与真实数据表（CSV/TSV/XLSX/XLS/JSON/JSONL/Markdown 管道表）；
   - 单次调用即可自动全量解析多 Sheet Excel 工作簿、智能跳过前导单格标题横幅并保留精确 1-based 原始行号，自动判别表格形态（`long_tidy`、`wide_replicates`、`wide_matrix`、`pre_aggregated`、`volcano`、`survival`）。
2. **Matplotlib 可编辑 SVG + 纯 SVG 双引擎绘图 (`scripts/mpl_chart_engine.py` + `scripts/render_chart.py`)**：
   - 默认启用出版级 Matplotlib 引擎（强制 `svg.fonttype='none'` 保留真实可编辑 `<text>`、`pdf.fonttype=42` 嵌入矢量字体），在无 Matplotlib 环境自动无缝降级至共享多 Sheet 加载器的纯标准库 SVG 引擎；
   - 支持 **14 种科研与生物学高频图型**：`bar` / `grouped_bar`（支持叠加抖动原始重复散点 `show_points: true`、`show_values: true` 数值标注与按 X 区间防重叠显著性括号）、`stacked_bar`、`line`（误差棒或半透明置信带 `band`）、`scatter`（含 OLS 线性回归与 $R^2$）、`box`、`violin`（小提琴+内箱线+原始点）、`paired`（个体前后配对点线图）、`volcano`（火山图自动阈值线与 2D 防碰撞 Top 基因标注）、`survival`（Kaplan-Meier 阶梯生存曲线与删失 `+` 标记）、`heatmap`（热图+色条+基于真实 RGBA 亮度的黑白自适应标注）、`forest`（95% CI 森林图）、`roc`（自动计算梯形 AUC 的 ROC 曲线）、`dual_axis`（双 Y 轴联动图），以及动态边距+自适应折行图注与 5 大色盲友好期刊预设（Nature、Science、Cell、IEEE、Academic_CJK）；
   - **双向源数据溯源**：通过 Matplotlib `gid` 后处理将 `data-source-file`、`data-source-sheet`、`data-source-col`、`data-source-rows`、`data-value`、`data-error`、`data-n` 注入真实 SVG DOM，并输出双向 `source_mapping.json`；同时支持自定义脚本直接 `import apply_journal_style, save_traceable_figure`。
3. **通用第三方 SVG 源保真换肤与编辑 (`scripts/restyle_or_edit_svg.py`)**：
   - 兼容**自产 SVG 与任意第三方 SVG**（Matplotlib/R/Inkscape/Illustrator/Prism）；无 `data-series` 时自动执行主色聚类映射至目标期刊调色板，支持 `--color-map`、`--text-patch`（按 ID）、`--text-replace`（按文本内容，无需 ID）、`--font-scale`、`--line-width-scale`、`--transparent-bg` 及一键重导出 PDF / ≥300 DPI PNG；
   - **数学级几何不变性证明**：编辑前后对全部图形几何属性计算规范 `geometry_sha256_before` 与 `geometry_sha256_after`，输出 `geometry_invariant_verified: true` 与完整 `change_records.json`。
4. **独立多 Sheet 回源审计与导出质量校验 (`scripts/audit_chart_annotations.py`)**：
   - 复用规范多表加载器独立重读磁盘原始表格（精确对应 `source_sheet` 与 `source_col`），逐图元复算均值/中位数、SD/SEM/CI95 与样本量 `n`（容差 `1e-4`）；
   - 同步校验科学实体精确拼写、轴单位、误差线定义披露、文字未被转曲（0 个 outlined glyph `<path>`）、编辑几何哈希不变性以及 PNG 实际像素 DPI 与非空白渲染。
5. **契约封包与可读溯源报告 (`scripts/build_result_json.py`)**：
   - 严格保留 `case_id` 与原 `output_contract` 全部必需字段，输出 `/app/output/result.json` 并自动生成评审可读的 `chart_provenance_report.md`（源表 SHA-256、6 维检查摘要、图元-行号映射表与导出参数）。

### 适用边界
- 聚焦科研数据图表生成、期刊样式适配、标注核验、源保真编辑与双向源数据关联；**不替代统计假设检验方法的选择或凭空编造 p 值**（显著性标记严格溯源至输入表格或原论文文本）。

---

## 好效果

> **诚实说明**：正式评测分数及基础 Agent / Skill Agent 三案例对照结果由 Bohrium / Harbor 平台统一在评测容器中执行产生，本文不虚构任何平台跑分或正式测试答案。

以下为我们在本地针对 3 类高仿真合成测试场景跑通的端到端工程实测与视觉核查验证：
1. **场景 1（多 Sheet 生物学 Source Data 4 面板 Nature 图）**：以含前导标题横幅的 4-Sheet `.xlsx`（宽表重复样本柱状+散点、火山图、Kaplan-Meier 生存曲线、宽矩阵热图）一次探查全部 4 个 Sheet，用 Matplotlib 双引擎生成 `183×146 mm` 2×2 Nature 图；`audit_chart_annotations.py` 独立回源复算 42/42 可复算图元 100% 精确一致，0 个文字转曲路径，PNG 实测达到 300 DPI 且视觉核查零遮挡，自动产出 `result.json` 与 `chart_provenance_report.md`。
2. **场景 2（外部第三方无 ID Matplotlib SVG 源保真编辑）**：对独立生成的第三方默认配色 Matplotlib SVG 一键切换至 `Cell` 期刊配色并替换标题与轴单位标签，通用色簇重着色 8 个图形元素、更新 28 处文本，数学验证 `geometry_sha256_before == geometry_sha256_after`（`geometry_invariant_verified: true`），并直接重导出矢量 PDF 与 300 DPI PNG，独立审计 100% 通过。
3. **场景 3（中文 `Academic_CJK` 配对/小提琴图 + 纯 SVG 降级回归）**：Matplotlib 引擎正确渲染中文个体配对点线图与小提琴+散点图（零豆腐块），且在 `--engine svg` 纯标准库降级模式下对 `examples/minimal_chart_spec.json` 仍保持 21/21 图元 100% 回源核验通过。
4. **Harbor 提交包合规自检**：全部纯 UTF-8 文本文件，0 二进制文件与软链接，全部 7 个 Python 脚本均通过 `py_compile` 语法检查与 `--help` 实测。
