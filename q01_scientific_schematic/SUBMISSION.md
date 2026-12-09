# 科研示意图生成与编辑 Skill (`scientific-schematic-skill`) — 提交说明

- **对应赛题**：科研示意图生成与编辑（`challenge-98e5a474` / `ARMI:2611.000058v1` / workorder: `editable_relationship_schematic`）
- **提交目录结构**：根目录包含 `SKILL.md`、`SUBMISSION.md`，以及 `scripts/`（5 个零外部强依赖的 Python 3.10+ CLI 工具）、`references/`（视觉语法规范与 5 大期刊导出预设）、`examples/`（标明 `[EXAMPLE ONLY]` 的最小 IR 与源保真编辑补丁示例）。全部为纯 UTF-8 文本文件，不含任何二进制文件、软链接或敏感凭证。

---

## 好任务

科研人员在撰写论文、基金申请与学术答辩时，需要把实验流程、多层级结构与机制链条绘制成**语义精确、可溯源、可二次编辑、可直接投稿**的科研示意图。通用大模型或普通绘图 Agent 在该任务上存在五类高发硬伤：
1. **科学语义错画**：把抑制（T-bar）画成激活箭头、上下游颠倒、包含关系画成松散并列，或凭空编造原材料中未提及的实体、浓度与因果链条；
2. **图例与数据脱节**：图例项与图内节点分类、线型/箭头语义或源数据表不一致，数据更新后图例无法同步；
3. **空间布局失控**：节点重叠、长中英文标签溢出边框、反馈连线横穿中间节点，缩印至期刊单栏/双栏宽度后不可读；
4. **不可编辑与不可返修**：仅交付位图或把文字转成 `<path>` 轮廓，改动一个标注必须整图重画；
5. **导出崩版**：未探查系统字体导致中文字体回退成方框（豆腐块），缺乏导出前自动化合规自检。

本任务将“从真实科研源材料 → 结构化实体关系 IR → 分层可编辑 SVG → 源保真补丁编辑 → 自动化几何/图例审计与多格式导出”做成闭环工程工具，直接消除上述失真与返工。

---

## 好作品

### 核心方法与架构
1. **阶段 0 探查 (`scripts/probe_env_and_case.py`)**：自动读取 `/input/case.json`、`task.md`、`environment/resources.yaml` 与真实输入文件，识别 `output_contract` 必需字段、自动路由“新建生成模式”或“已有 SVG 源保真编辑模式”，并调用 `fc-list` 探查真实可用的中英文字体栈与 SVG 渲染后端。
2. **实体—关系结构化建模 (`references/schematic_grammar.md`)**：强制每个容器、节点、连线携带原文定位 `source_refs`（文件名 + 章节/行号 + 原文摘录）与 `verification`（`verified` / `uncertain`），对 8 类科研交互语义（`causality`, `activation`, `inhibition`, `temporal`, `bidirectional`, `parallel`, `containment`, `uncertain`）实施差异化颜色、线型、端点标记（含抑制钝头 T-bar 与不确定 `?` 标注）编码。
3. **确定性编译与数据驱动图例 (`scripts/schematic_ir_to_svg.py`)**：
   - 自动计算中英文保守字符宽度、换行与菱形内接几何包络，支持最多 3 层嵌套容器自底向上包围盒计算、**外部节点与兄弟容器自动防碰撞避让**、子图编号角标（`panel_label`）与物理比例尺（`scale_bar`），以及顶部/底部双通道反馈路由；
   - 支持 `--data-csv` 直接从数据表刷新节点数值徽章与分类，并自动依据图内实际渲染的分类与关系类型生成 `layer-legend`（含**跨渲染器通用显式矢量端点符号**，确保 T-bar 抑制、双向箭头与空心菱形在任何 PDF/SVG 引擎中 100% 清晰可见）；
   - 输出 6 层标准语义 SVG（`layer-background` / `layer-containers` / `layer-edges` / `layer-nodes` / `layer-annotations` / `layer-legend`），全部文字保留为可选中 `<text>`，并同步产出 `traceability_map.json`。
4. **源保真 DOM 编辑 (`scripts/svg_source_edit.py`)**：针对已有 `.svg` 底稿执行定点补丁（`update_text` / `update_attribute` / `update_style` / `move_node` / `add_node` / `add_edge` / `delete_element` / `sync_legend`）以及无 ID 第三方 SVG 的 `--text-replace`/`--color-map` 替换，完整保留原有 `<defs>`、图层结构与未改动元素坐标，校验 `geometry_sha256` 几何不变性并生成逐项前后对比的 `change_records.json`。
5. **多后端渲染与确定性审计 (`scripts/render_and_audit_svg.py`) + 契约封包 (`scripts/build_result_json.py`)**：按 `rsvg-convert` → `inkscape` → `cairosvg` → `pymupdf` 优雅降级导出 `.pdf` 与 ≥300 DPI `.png`（按需 `.eps`/`.tiff`），同时自动审计 XML 合法性、6 层结构、可编辑 `<text>`、节点重叠、**容器与外部节点碰撞 (`CONTAINER_NODE_COLLISION`)**、**抑制 T-bar 语义 (`INHIBITION_NOT_TBAR`)**、画布越界、中文字体回退风险、PNG 非空白与图例同步状态；最终无损保留 `case_id` 及全部 `output_contract` 字段写入 `/app/output/result.json`。

### 适用条件与边界
- **适用**：科研流程示意图、结构层级图、机制/交互关系图的新建与已有 SVG 源保真修改，兼容 Nature / Science / Cell / IEEE / 中文双语学术版式。
- **边界**：不负责统计检验与回归拟合计算（由数据图表/统计方向承担），亦不凭空补造原材料未提及的科学结论（存疑关系统一显式标为 `uncertain` 并登记于 `uncertainty[]`）。

---

## 好效果

> **诚实说明**：正式比赛评测分数与基础 Agent / Skill Agent 三案例对照结果由 Bohrium / Harbor 平台统一在隔离环境中执行生成，本文不编造任何平台评测分或正式案例输出。

以下为我们在本地使用合成示意用例（`examples/minimal_schematic_ir.json` 与 `examples/minimal_edit_patch.json`，非正式赛题）完成的全链路工程实测验证：
1. **Harbor 提交包合规自检**：全部纯 UTF-8 文本文件，无二进制文件与软链接，所有 5 个 Python CLI 脚本均通过语法解析与 `--help` 运行检查。
2. **新建生成闭环验证**：以合成双区电催化 CO2 还原示意图 IR（6 节点、3 嵌套容器、7 条多语义连线含激活/抑制 T-bar/时序/并列/不确定反馈）编译生成 6 层可编辑 SVG 与 `traceability_map.json`，自动审计结果 `passed = true`（0 节点重叠、0 画布越界、图例 100% 同步），并成功导出真实可读的 PDF 与 300 DPI PNG 预览。
3. **源保真编辑闭环验证**：在生成的 SVG 上执行 8 项补丁操作（更新数值徽章、修改容器样式、新增节点与双向连线、自动重同步图例 `sync_legend`），成功保留原有图层与 `<defs>`，输出完整 `change_records.json` 且再次通过几何与图例同步审计（新增 `bidirectional` 关系自动同步至图例），最终 `build_result_json.py` 无损保留模拟 `output_contract` 的全部字段。
4. **相比无 Skill 基础 Agent 的核心增益**：通过确定性布局编译器、显式语义箭头/T-bar 语法表、源保真 XML 补丁器与导出前自动几何/图例审计，将大模型容易出错的坐标计算、图例同步、节点防重叠、文字可编辑性与 `output_contract` 字段完整性全面固化为可复跑的脚本闭环。
