# 实验装置图与技术路线图 Skill (`apparatus-tech-route-skill`) — 提交说明

- **对应赛题**：实验装置图与技术路线图（`challenge-9034312d` / `ARMI:2611.000061v2` / workorder: `apparatus_and_technical_route`）
- **提交目录结构**：根目录包含 `SKILL.md`、`SUBMISSION.md`，以及 `scripts/`（6 个 stdlib-first Python 3.10+ CLI 工具）、`references/`（17 类装置/路线矢量图元端口库与绘图工程规范）、`examples/`（标明 `[EXAMPLE ONLY]` 的连续流膜反应器装置图与三阶段固态电解质技术路线图示例）。全部为纯 UTF-8 文本文件，不含任何二进制文件、软链接或敏感凭证。

---

## 好任务

科研实验方案、论文 Methods、组会汇报和基金申请书中的实验装置图、工艺步骤图与技术路线图，决定读者能否准确理解**“装置怎么连、步骤怎么走、物料/能量/信号往哪流、哪些接口仍未明示”**。通用 Agent 在该任务上的核心痛点在于：
1. **拓扑与物理逻辑错误**：同类装置（如多台泵/阀门）无位号区分、管路方向指反、物料管路出现断头（只有进料没有出料/排废）、凭常识悄悄补画原文未说明的连接；
2. **步骤错位与路线扁平化**：步骤编号断号或与正文顺序不一致，技术路线退化为无阶段边界与依赖箭头的平铺方框；
3. **流向混为一谈**：物料流、能量/热流、控制信号、回流循环与废气废液全用同一种黑色箭头，无法分辨；
4. **不可编辑与乱码**：交付物只有位图截图、文字不可改、中文字体未探查导致导出变方框。

本 Skill 将“BOM/工艺文本抽取 → 渲染前拓扑/物料守恒/步骤顺序硬校验 → 端口吸附式 7 层矢量装置/路线图编译 → 源保真补丁编辑 → PDF/PNG 渲染与几何图例审计”打通为确定性工程流水线。

---

## 好作品

### 核心能力与流水线
1. **环境与输入探查 (`scripts/probe_env_and_case.py`)**：读取 `/input/case.json`、`task.md`、`environment/resources.yaml` 与真实源文件，自动识别新建或已有 SVG 源保真编辑模式，通过 `fc-list` 获取系统可用中英文字体栈与导出后端。
2. **渲染前拓扑与物料守恒硬校验 (`scripts/audit_route_topology.py`)**：在真正画图前即通过确定性规则捕获致命错误：
   - **同类部件位号歧义检查**：同一装置图出现 ≥2 台同类核心部件（如泵、阀、反应器）时强制要求独立位号 `tag`（如 `P-1` / `P-2`）；
   - **步骤编号连续性与方向检查**：检查 `Step 1..N` 是否缺号/重号，阻断非回流箭头的逆向倒流；
   - **物料守恒与断头流检查**：依据 `apparatus_symbols.json` 中 `requires_material_balance` 标记，验证核心装置部件均同时具备守恒流入口与出口（含产物/回流/排废）；
   - **显式不确定性登记**：自动汇总全部 `uncertain` 虚线问号连接与部件 `uncertainty_note` 进入 `uncertainty[]`。
3. **17 类独立矢量图元端口库与 V3 7 层可编辑 SVG 编译 (`references/apparatus_symbols.json` + `scripts/route_ir_to_svg.py`)**：
   - 支持**实验装置 P&ID（17 类独立矢量图元图标、`inset_zoom` 局部放大引线与命名端口吸附/多孔分散）、编号工艺流程图、多阶段技术路线泳道图（平底圆角阶段标题、`goal` 副标题与 `deliverable` 交付物胶囊）**三大模式；
   - 对 7 类流向（`material`、`energy`、`information`、`recycle`、`waste`、`dependency`、`uncertain`）实施**色盲安全颜色 + 显式矢量虚线分段路径 + 单一内联矢量箭头**三重编码（在 PyMuPDF、librsvg、Inkscape、Chromium 下 100% 一致渲染），结合动态列宽净空、水平对齐吸附与防穿箱避障路由、全自动碰撞避让标签胶囊及中/英文自适应同步图例；
   - 严格按 `flow_conventions.md` 输出 7 层标准语义 SVG（`#layer-background` / `#layer-stages` / `#layer-streams` / `#layer-units` / `#layer-labels` / `#layer-legend` / `#layer-provenance`）及 `traceability_map.json`，并向后兼容 `stages[]`/`step_no`/`branch_label`/`is_recycle` 等字段别名。
4. **源保真编辑 (`scripts/svg_source_edit.py`) + 渲染审计 (`scripts/render_and_audit_svg.py`) + 契约封包 (`scripts/build_result_json.py`)**：支持在已有 SVG 上定点修改文本/属性/样式并输出 `change_records.json`；多后端导出真实 PDF 与 300 DPI PNG，校验零单元重叠、零标签压盖、零管路穿箱、零越界与图例箭头同步；无损保留 `case_id` 和原 `output_contract` 全部字段。

---

## 好效果

> **诚实说明**：正式评测分数及基础 Agent / Skill Agent 三案例对照结果由 Bohrium / Harbor 平台统一运行生成，本文不编造任何平台评测分或正式测试答案。

以下为我们在本地使用两组合成示意用例（`examples/minimal_apparatus_ir.json` 与 `examples/minimal_tech_route_ir.json`，非正式赛题）以及中文双语全流型/别名回归测试集完成的 V3 全链路工程实测：
1. **Harbor 提交包合规自检**：全部纯 UTF-8 文本文件，0 二进制文件与软链接，全部 6 个 Python CLI 脚本均通过语法检查与 `--help` 测试。
2. **实验装置与全流型双语实测**：验证双泵 `P-1`/`P-2` 消歧、物料守恒、全 7 类流向（显式矢量虚线与内联箭头在 PyMuPDF 300 DPI PNG 中清晰可辨）、`inset_zoom` 放大引线、源保真编辑（`geometry_invariant_verified = true`）与 `build_result_json.py` 契约封包全量通过，`label_unit_overlap_count = 0`、`stream_crossing_count = 0`。
3. **技术路线与别名回归实测**：验证 `phases[]` 及兼容别名 `stages[]`/`step_no`/`branch_label`/`is_recycle`、阶段 `goal` 与 `deliverable`、连续编号、决策分支与跨阶段反馈闭环，全部通过拓扑校验与 SVG 渲染审计（`audit.passed = true`）。
