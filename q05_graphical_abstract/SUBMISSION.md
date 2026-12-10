# Graphical Abstract（图形摘要）Skill (`graphical-abstract-skill`) — 提交说明

- **对应赛题**：Graphical Abstract（图形摘要）（`graphical-abstract-7030fff2` / `ARMI:2611.000062v2` / workorder: `graphical_abstract`）
- **提交目录结构**：根目录包含 `SKILL.md`、`SUBMISSION.md`、`GITHUB_URL.txt`，以及 `scripts/`（5 个标准库优先的 Python 3.10+ CLI 工具）、`references/`（5 大期刊版式预设、Okabe-Ito 色盲/灰度友好色板与单页叙事规范）、`examples/`（明确标注 `[EXAMPLE ONLY]` 的合成图形摘要 IR 与源保真编辑补丁示例）。全部为纯 UTF-8 文本文件，不含任何二进制文件、软链接或敏感凭证。

---

## 好任务

Graphical Abstract（图形摘要）需要在单页之内将科研工作的 **研究问题 → 方法与机制 → 核心定量结果 → 核心结论与意义** 浓缩为一眼可读、逐项可核验的视觉语言。普通大模型或常规绘图 Agent 在这一任务中普遍面临五类痛点：
1. **叙事结构混乱且不可复现**：同一份材料每次画出版式截然不同，四要素缺失或阅读动线不清，沦为文字堆砌的“信息墙”；
2. **科学实体与因果错位**：分子、细胞、材料、器件、样本等层级混用，箭头方向与机制因果不符，或无依据编造比例尺；
3. **数据编码与图例脱节**：缺乏真正数据绑定的微图表与 KPI 指标卡片，颜色未考虑色觉障碍（红绿盲）与灰度打印辨识度，图例与数据分组不对应；
4. **不可溯源**：图上出现的百分比、倍数与显著性星号无法追溯回原论文段落或数据表行号；
5. **不可二次编辑与导出失控**：只输出无法修改的位图截图，改动一个注释或数值就要整张重画，缺少面向 Elsevier / Cell / Nature / ACS TOC 的确定性尺寸与字体自检。

本任务将“四要素结构化抽取 → 确定性多期刊单页版式编译（含实体流微图 + 数据绑定柱状图 + KPI 卡片）→ 源保真 SVG DOM 补丁编辑 → 视觉层级/字号/图例/四要素完整性自动审计与多格式导出”固化为端到端可复跑的工程化 Skill。

---

## 好作品

### 核心方法与架构
1. **阶段 0 环境、期刊预设与输入探查 (`scripts/probe_env_and_case.py`)**：自动解析 `/input/case.json`、`task.md`、`environment/resources.yaml` 与真实输入文件（含 CSV/TSV 数据表预览与已有 SVG 探测），提取 `output_contract` 必需字段、自动判定“新建生成”或“源保真编辑”模式并推荐匹配期刊预设与中英文字体栈。
2. **单页四要素图形摘要编译器 (`scripts/ga_ir_to_svg.py` + `references/ga_layout_presets.json` + `references/ga_design_grammar.md`)**：
   - **5 大期刊预设 + 4 套确定性版式**：支持 `Elsevier`（宽幅横版）、`Cell`（2×2 网格）、`Nature`、`ACS_TOC`、`Academic_CJK`，提供 `horizontal_4panel`、`horizontal_3panel`、`grid_2x2`、`hero_top_bottom` 四种确定性布局、面板标题矢量角色图标与醒目方向过渡箭头（Chevron），确保相同输入稳定复现一致结构；
   - **多模态科研视觉原语与 V4 跨后端排版强化**：每个面板支持内嵌 **2D 分支/合流/反馈实体机制微图 (`entity_flow`)**（7 类图元自适应折行、显式矢量虚线子路径与末端裁切箭头）、**动态留白数据绑定 SVG 微柱状图 (`bar_chart`)**、**多序列趋势折线图 (`line_chart`，含误差带与虚线网格)**、**紧凑对比矩阵 (`comparison_table`)**、**自适应字号 KPI 指标卡片 (`kpi_cards`)**、**按需比例尺 (`scale_bar`)** 及简洁要点，并向后兼容 `sections`/`kpis`/`takeaways`/`trend_chart`/`table` 等字段别名；
   - **色盲与灰度友好编码 + 形状匹配双语图例**：采用 Okabe-Ito 明度阶梯配色，全部 `<text>` 显式注入无衬线/中文字体栈（防止衬线回退），在 `layer-legend` 自动按中/英文语言与同形状迷你图元同步渲染实体与数据分组，6 层标准语义 SVG 可直接二次编辑并输出 `traceability_map.json`。
3. **源保真 DOM 补丁器 (`scripts/svg_source_edit.py`)**：支持针对已有图形摘要 SVG 的定点修改（`update_text`、`update_bar_value`、`add_annotation`、`update_style`、`delete_element`、`sync_legend` 自动补全缺失图例并显式继承字体栈）与无 ID 第三方 SVG 的 `--text-replace` / `--color-map` 替换，内置 `geometry_sha256` 几何不变性校验与完整 `change_records.json` 记录。
4. **图形摘要专属自动审计与多格式导出 (`scripts/render_and_audit_ga.py`) + 契约封包 (`scripts/build_result_json.py`)**：按 `rsvg-convert` → `inkscape` → `cairosvg` → `pymupdf` 优雅降级导出 `.pdf` 与 ≥300 DPI `.png`（按需 `.eps`/`.tiff`），并自动核查 **四要素完整性 (`FOUR_ELEMENT_COVERAGE`)、显式字体栈、柱状图数值防右裁切 (`BAR_LABEL_CLIP`)、文本密度防拥挤 (`TEXT_DENSITY_CHECK`)、最小可读字号 (`MIN_FONT_SIZE_CHECK`)、零面板重叠、零画布裁切、图例同步、溯源覆盖率与 PNG 非空白校验**；最终无损保留 `case_id` 及全部 `output_contract` 字段写入 `/app/output/result.json` 并生成 `ga_provenance_report.md`。

---

## 好效果

> **诚实说明**：正式赛题的 3 个固定案例评测分与基础 Agent / Skill Agent 对照数据由 Bohrium / Harbor 平台在隔离环境中统一运行产出，本说明绝不编造任何平台成绩或正式案例输出。

以下为我们在本地使用合成示意用例（`examples/minimal_ga_ir.json` 与 `examples/minimal_edit_patch.json`，非正式赛题）完成的端到端实测验证：
1. **Harbor 合规审计**：全部 12 个文件均为纯 UTF-8 文本，无二进制文件与软链接，所有 5 个 Python CLI 脚本均通过语法解析与 `--help` 检查。
2. **单页四要素新建闭环验证**：以合成纳米酶水凝胶促进糖尿病创面愈合 IR（`Nature` 宽幅 4 面板布局，含 2 组实体机制微图、1 组带误差棒的数据绑定微柱状图、3 张 KPI 指标卡、TEM 比例尺与同步底部图例）编译生成 6 层可编辑 SVG 与 `traceability_map.json`，自动审计全部通过（`passed = true`、四要素完整、字号与文本密度达标、零重叠、图例 100% 同步），并导出高清 PDF 与 300 DPI PNG 预览（经视觉人工抽检确认排版均衡、阅读动线清晰、图表数值清晰可读）。
3. **源保真编辑闭环验证**：对生成的 SVG 执行 KPI 注释更新（`Day 14 vs Ctrl` → `Day 14 (n=6 mice)`）、新增审稿不确定性脚注与 `sync_legend` 后，`geometry_invariant_verified = true` 且完整保留原有 6 层结构，`build_result_json.py` 无损保留模拟 `output_contract` 全部字段。
