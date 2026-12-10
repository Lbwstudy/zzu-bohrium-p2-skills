# 生物机制图与通路图 Skill (`biological-mechanism-pathway-skill`) — 提交说明

- **对应赛题**：生物机制图与通路图（`challenge-83d4f050` / `ARMI:2611.000060v1` / workorder: `biological_mechanism_pathway`）
- **提交目录结构**：根目录包含 `SKILL.md`、`SUBMISSION.md`、`GITHUB_URL.txt`，以及 `scripts/`（6 个标准库优先的 Python 3.10+ CLI 工具）、`references/`（SBGN 风格与生物命名规范）、`examples/`（明确标注 `[EXAMPLE ONLY]` 的合成通路 IR 与源保真编辑补丁示例）。全部为纯 UTF-8 文本文件，不含任何二进制文件、软链接或敏感凭证。

---

## 好任务

生物机制图与通路图是一份可以被同行逐条质疑的机制陈述。通用大模型或普通绘图 Agent 在真实科研绘图流程中常出现五类致命错误：
1. **生物实体与命名混用**：基因与蛋白不分（人类基因未斜体全大写、小鼠基因大小写混用）、复合物亚基缺失、同义名/旧名未归一或凭空编造数据库编号；
2. **相互作用语义错误**：把抑制画成激活箭头（缺少钝头 T-bar）、磷酸化/泛素化等翻译后修饰（PTM）未标注、跨膜/入核转运与普通激活混淆、推测性关系未显式标为不确定；
3. **区室与跨膜定位错位**：跨膜受体悬空漂浮在胞质或胞外、胞外—细胞膜—胞质—细胞核层级倒置、负反馈环横穿中间节点导致拓扑混乱；
4. **数据编码与图例脱节**：节点表达量（如 `log2FC`）配色与图例色阶不一致，或新增相互作用类型后图例未同步；
5. **不可二次编辑与无法溯源**：只产出位图截图，改动一个抑制剂名称需整图重画，且无法核对每个实体与箭头的原始文献/表格来源。

本任务将“真实科研源材料读取 → 生物规范实体与关系建模 → 亚细胞区室与脂质双分子层编译 → 源保真 DOM 补丁编辑 → 生物学+几何双维度自动审计与多格式导出”固化为可独立复跑的确定性 Skill 工具链。

---

## 好作品

### 核心方法与架构
1. **阶段 0–1 环境探查与渲染前生物逻辑审计 (`scripts/probe_env_and_case.py` + `scripts/audit_pathway_ir.py`)**：自动读取 `/input/case.json`、`task.md`、`environment/resources.yaml` 与真实输入文件，提取 `output_contract` 必需字段、探查中英文字体栈；并在编译 SVG 前运行 `audit_pathway_ir.py` 预检悬空边、跨膜受体/基因区室错位、同向反向矛盾边以及人类/鼠类基因大小写规范。
2. **SBGN 对齐的生物规范与亚细胞编译器 (`scripts/pathway_ir_to_svg.py` + `references/sbgn_pathway_styles.json` + `references/bio_nomenclature_rules.md`)**：
   - **真实亚细胞拓扑布局**：自上而下严格构建 `extracellular` → **双层磷脂头部+疏水核心脂质双分子层 (`plasma_membrane`)** → `cytoplasm`（支持嵌套线粒体 `mitochondria` / 内质网高尔基体 `er_golgi` / 内体溶酶体 `endosome_lysosome`）→ **双层虚线核膜 + DNA 启动子基线 (`nucleus`)**；
   - **8 类 SBGN 几何图元与物种字体约束**：跨膜受体 (`receptor`) 物理跨膜锚定于脂质双分子层；基因 (`gene`) 自动强制 `font-style="italic"` 斜体；复合物 (`complex`) 双边框内嵌亚基芯片；小分子/药物 (`small_molecule`) 六边形、RNA 平行四边形、细胞类型椭圆、表型结果胶囊框；
   - **11 类交互语义与障碍避让路由**：激活（蓝箭头）、抑制（红钝头 `marker-tbar`）、磷酸化（`+P`）、泛素化（`+Ub`）、结合（双圆点）、转运（绿色虚线跨区室箭头）、转录调控（`Tx`）、正/负反馈（自动走右侧外置 Bezier 专用通道，绝不横穿中间节点）、不确定关系（灰色点线 `?`），并对跨层连线自动评估左右旁路绕行，避免斜穿非端点节点；
   - **定量数据绑定与 V4 跨后端全一致渲染**：支持 `--data-csv` 实时绑定表达量表并生成同步连续色阶条（Colorbar）；在全部 `<text>` 上显式注入中英文字体栈（防衬线回退/豆腐块），通过显式矢量分段子路径渲染核膜/线粒体内膜/转运/反馈/图例虚线，结合共享端口自动分散与标签碰撞避让，确保 PyMuPDF、librsvg、Inkscape 与 Chromium 渲染一致；同步输出 `traceability_map.json` 并兼容常见字段别名。
3. **源保真 DOM 补丁器 (`scripts/svg_source_edit.py`)**：支持针对已有 SVG 的结构化补丁（`update_text`、`add_edge`、`move_node`、`delete_element`、`sync_legend`，V4 补丁新增边与双语图例项同步使用显式字体栈、显式虚线子路径与切线方向匹配的矢量箭头/T-bar）以及无 ID 第三方 SVG 的 `--text-replace` / `--color-map` 替换，内置 `geometry_sha256` 几何不变性校验与逐条 `change_records.json` 记录。
4. **生物学+几何双维度自动审计与多格式导出 (`scripts/render_and_audit_pathway.py`) + 契约封包 (`scripts/build_result_json.py`)**：自动按 `rsvg-convert` → `inkscape` → `cairosvg` → `pymupdf` 降级导出 `.pdf` 与 ≥300 DPI `.png`（按需 `.eps`/`.tiff`），自动核查 6 层结构、显式字体栈、文字可编辑性、零节点重叠、零连线穿刺非端点节点 (`EDGE_NODE_CROSSING`)、零标签压盖节点 (`LABEL_NODE_OVERLAP`)、零画布裁切、**基因斜体合规 (`GENE_ITALIC_CHECK`)、受体跨膜锚定 (`RECEPTOR_MEMBRANE_CHECK`)、抑制 T-bar 端点 (`INHIBITION_TBAR_CHECK`)、图例防溢出与色阶同步 (`LEGEND_SYNC_CHECK`)** 与 PNG 非空白校验；最终无损保留 `case_id` 及全部 `output_contract` 字段写入 `/app/output/result.json` 并生成可读溯源报告 `pathway_provenance_report.md`。

---

## 好效果

> **诚实说明**：正式赛题的 3 个固定案例评测分与基础 Agent / Skill Agent 对照数据由 Bohrium / Harbor 平台在隔离环境中统一运行产出，本说明绝不编造任何平台成绩或正式案例输出。

以下为我们在本地使用合成示意用例（`examples/minimal_pathway_ir.json` 与 `examples/minimal_edit_patch.json`，非正式赛题）完成的端到端实测验证：
1. **Harbor 合规审计**：全部 12 个文件均为纯 UTF-8 文本，无二进制文件与软链接，所有 5 个 Python CLI 脚本均通过语法检查与 `--help` 运行验证。
2. **新建通路闭环验证**：基于合成 RTK/EGFR–PI3K–AKT–mTOR–S6K1 信号通路 IR（4 大亚细胞区室、11 个跨类型生物实体含跨膜受体/斜体基因/双亚基复合物/小分子抑制剂、11 条多语义边含钝头 T-bar 抑制/磷酸化/转录/外侧通道负反馈及 `log2FC` 表达色阶编码），成功编译 6 层可编辑 SVG，生物学与几何自动审计全部通过（`passed = true`），并导出清晰的 PDF 与 300 DPI PNG 预览（经视觉人工抽检确认脂质双分子层、受体跨膜定位、T-bar 抑制与外侧负反馈弧线清晰无重叠）。
3. **源保真编辑闭环验证**：对生成的通路 SVG 执行标签替换（`RTK-Inh` → `Osimertinib`）、新增 `uncertain` 推测交互边并自动触发 `sync_legend` 后，原有图层与 `<defs>` 完整保留，新增交互类型自动补入图例并再次通过全量审计，`build_result_json.py` 无损保留模拟 `output_contract` 全部字段。
