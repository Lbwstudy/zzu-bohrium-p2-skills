# 论文转学术 PPT Skill (`paper-to-academic-ppt-skill`) — 提交说明

- **对应赛题**：论文转学术 PPT（`ppt-c7b80f0d` / `ARMI:2611.000071v2`）
- **提交目录结构**：根目录包含 `SKILL.md`、`SUBMISSION.md`，以及 `scripts/`（5 个 Python 3.10+ CLI 工具）、`references/`（论文转 PPT 结构重写与证据映射工程规范）、`examples/`（标明 `[EXAMPLE ONLY]` 的最小合成汇报规划）。全部为纯 UTF-8 文本文件，不含任何二进制文件、软链接或敏感凭证。

---

## 好任务

把一篇连续叙述的学术论文转化为离散页级表达的学术 PPT，绝不是“把摘要和各节段落切块贴进文本框”。通用 Agent 在该场景下最常踩坑的六类问题包括：
1. **主线丢失与信息过载**：按论文目录逐段压缩粘贴，页面被长句塞满、没有页级主张；
2. **图表编号与事实张冠李戴**：引用论文中不存在的图号/表号，搬运中改写数值或单位，甚至把概念示意图当成实验数据、把前人基线结果当成本工作贡献；
3. **模板母版被破坏**：重建空白 PPT 而不是继承组织方冻结的母版与版式，或塞满文字导致文本框溢出与缩字崩版；
4. **讲解备注流于形式**：要么缺失演讲备注，要么把幻灯片正文逐字复读一遍，缺少过渡语、条件限定与追问依据；
5. **换机导出崩版**：未探查系统字体栈与 LibreOffice 渲染结果，导出 PDF 后中文字体替换、版面塌陷。

本 Skill 建立“真实论文全文/图表索引 → 叙事重组与页级证据绑定 → 冻结模板原生继承编译 → 溢出/备注复读/图号交叉审计与渲染预览”的确定性工程闭环。

---

## 好作品

### 核心模块与流程
1. **环境、模板与字体探查 (`scripts/probe_env_and_case.py`)**：读取 `/input/case.json`、`task.md`、`output_contract`、真实 PDF、冻结 `.pptx` 模板的母版/版式目录，以及 `fc-list` 真实中英文字体栈与 `soffice` 渲染器状态。
2. **真实论文结构与图表锚点抽取 (`scripts/extract_paper_evidence.py`)**：通过 `pymupdf` / `pdftotext` 解析论文逐页文本、章节标题、Figure/Table/Equation 题注、含单位数值片段及内嵌高清图件，输出 `paper_index.json` 作为后续所有页级引用的事实底座。
3. **模板继承编译与证据映射 (`scripts/compile_paper_deck.py`)**：
   - 在 Harbor 环境中直接以 `python-pptx` 打开组织方冻结模板 `.pptx`，清空示例页的同时完整保留 `slideMaster`、`slideLayouts` 与主题色/字体，按角色匹配版式与占位符，执行等比锁容插图（零拉伸变形）与定量中英文字号拟合防溢出，并写入三段式非复读演讲备注；在无 `python-pptx` 环境中自动降级为纯标准库 OpenXML `.pptx` 生成器确保流程不中断；
   - 同步输出结构化 `evidence_map.json`，逐页标注 `source_file`、`locator`、`evidence_type`（区分 `experimental_data` 与 `schematic_diagram`）、`attribution`（区分 `this_work` 与 `prior_work`）及 `verbatim_anchor`。
4. **独立 OOXML 质检与渲染预览 (`scripts/audit_and_render_deck.py`) + 契约封包 (`scripts/build_result_json.py`)**：
   - 直接解析生成 `.pptx` 的底层 XML，独立核查母版/版式继承、页数上限、文本框定量溢出风险、**演讲备注与页面正文 Token Jaccard 重合度（防复读型备注）**，以及**页面引用图号/表号与 `paper_index.json` 的交叉一致性（拦截幽灵图号）**；
   - 调用 `soffice` + `pdftoppm`/`pymupdf` 导出真实 PDF 与逐页 PNG 预览并核对页数一致（若运行环境未装 LibreOffice 则诚实记录限制）；最终无损保留 `case_id` 和原 `output_contract` 全部字段生成 `/app/output/result.json`。

---

## 好效果

> **诚实说明**：正式比赛评测分数与基础 Agent / Skill Agent 在 3 个固定案例上的对照结果由 Bohrium / Harbor 平台统一在隔离容器内运行生成，本文不编造任何平台跑分或正式案例输出。

以下为本地使用合成示意论文与规划（`examples/minimal_deck_plan.json`，非正式赛题）完成的端到端工程实测：
1. **Harbor 提交包合规自检**：全部纯 UTF-8 文本文件，0 二进制文件与软链接，全部 5 个 Python CLI 脚本均通过语法解析与 `--help` 检查。
2. **全链路实测**：以合成论文 Markdown 运行 `extract_paper_evidence.py`（自动检出章节、Fig. 1/2、Table 1、Eq. (3) 与数值锚点）→ `compile_paper_deck.py` 编译生成 5 页合法 OOXML `.pptx` 及 `evidence_map.json` → `audit_and_render_deck.py` 质检通过（`ok = true`，0 溢出风险，全部 4 页正文演讲备注 Jaccard 重合度 < 0.25 杜绝复读，Fig. 1 / Fig. 2 / Table 1 引用 100% 匹配论文索引）→ `build_result_json.py` 无损保留全部模拟 `output_contract` 字段。
