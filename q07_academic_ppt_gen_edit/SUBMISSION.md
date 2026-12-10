# 学术 PPT 生成与编辑 Skill (`academic-ppt-gen-edit-skill`) — 提交说明

- **对应赛题**：学术 PPT 生成与编辑（`ppt-6ad93034` / `ARMI:2611.000074v2`）
- **提交目录结构**：根目录包含 `SKILL.md`、`SUBMISSION.md`，以及 `scripts/`（5 个 Python 3.10+ CLI 工具）、`references/`（生成/定向编辑/原图重绘策略/版本迭代协议）、`examples/`（标明 `[EXAMPLE ONLY]` 的最小生成规范与定向编辑补丁）。全部为纯 UTF-8 文本文件，不含任何二进制文件、软链接或敏感凭证。

---

## 好任务

科研人员在组会、开题、中期、答辩与基金评审之间高频生成并多轮修改学术 PPT。通用 Agent 在“生成与多轮编辑”环节的高发问题包括：
1. **牵一发而动全身**：只要求修改第 2 页的措辞或面向评审压缩要点，结果整份 PPT 被从头重写，母版、配色、页脚和原本没问题的后续页面全部被改坏；
2. **术语与数值漂移**：在压缩、扩写、换受众或中英互译过程中，关键数字被按印象取整、材料/基因/指标符号被悄悄改写；
3. **图表来源失控**：把不能重绘的显微/光谱原图擅自画成假曲线，或插图拉伸变形、缺失图注与单位；
4. **缺乏版本追踪与回退能力**：多轮修改后说不清哪一轮改了什么、为什么改，改坏后无法安全回退至上一验证版。

本 Skill 将“模板继承建稿 + 字节级未改页保护的定向补丁 + 版本快照/逐页结构化 Diff/安全回滚 + 术语符号锁定审计 + PDF/PNG 导出校验”构建为可复跑的工程闭环。

---

## 好作品

### 核心工具与创新机制
1. **自动路由探查 (`scripts/probe_env_and_case.py`)**：自动区分输入中的冻结模板 `.pptx` 与既有起始演示稿 `.pptx`，路由至 `generate` 或 `patch` 模式，并探查 `fc-list` 可用字体与 `soffice` 渲染环境。
2. **版本快照、逐页 Diff 与安全回滚 (`scripts/deck_snapshot_diff.py`)**：
   - `snapshot`：归档不可变 `.pptx` 副本并计算 `slideMaster`、`theme`、`slideLayouts` 及每一页 `slideK.xml` / `notesSlideK.xml` 的 SHA-256 哈希与完整文本结构；
   - `diff`：对比任意两版快照，输出 `slide_diff.json`，硬核证明 `master_preserved == true`、精确列举被改页的前后差异，以及所有未改页保持**字节级完全一致**（`untouched_slides_byte_identical`）；
   - `rollback`：发现版式或内容回归时一键无损回退至任意历史快照并写入回退日志。
3. **双模式建稿与字节保真定向编辑 (`scripts/generate_or_patch_deck.py`)**：
   - `--mode generate`：在冻结模板上继承母版与版式生成可编辑演示稿，支持结构化卡片要点、等比锁容插图与图注、原生 PPTX 数据表格（`table`）、定量防溢出字号阶梯及演讲备注；
   - `--mode patch`：直接操作 OOXML 归档，仅重写目标页的 `slideK.xml` / `notesSlideK.xml`，将母版、主题、版式与全部未改动页面原封不动字节级拷贝，彻底杜绝“改一页坏全册”。
4. **术语锁定审计与渲染预览 (`scripts/audit_and_render_deck.py`) + 契约封包 (`scripts/build_result_json.py`)**：校核母版零突变、文本框防溢出、空页/备注覆盖率检查、锁定术语/数值清单（`--glossary`）零漂移，并调用 LibreOffice（独立 `-env:UserInstallation` 配置隔离）导出真实 PDF/PNG 预览，最终无损保留 `case_id` 与全部 `output_contract` 字段写入 `/app/output/result.json`。

---

## 好效果

> **诚实说明**：正式评测分数与基础 Agent / Skill Agent 三案例对照结果由 Bohrium / Harbor 平台统一执行生成，本文不编造任何平台跑分或正式案例输出。

以下为本地使用合成用例（`examples/minimal_deck_spec.json` 与 `examples/minimal_edit_ops.json`，非正式赛题）完成的“生成 → 快照 → 定向编辑 → Diff 证明 → 回滚验证 → 术语锁定审计”全链路实测：
1. **Harbor 提交包合规自检**：全部纯 UTF-8 文本文件，0 二进制文件与软链接，全部 5 个 Python CLI 脚本均通过语法解析与 `--help` 检查。
2. **字节级保真编辑与 Diff 实测**：在 4 页起始稿 `v1` 上执行第 2 页面向评审的压缩补丁（3 条要点压为 2 条并更新标题与备注）生成 `v2`；`deck_snapshot_diff.py diff` 验证 `master_preserved = true`、`modified_slides = [2]`、`untouched_slides_byte_identical = [1, 3, 4]`。
3. **术语锁定与回滚实测**：`audit_and_render_deck.py` 校核 `FAPbI3`、`22.1% PCE`、`1.08 V`、`25.4%` 全部零漂移且 0 溢出风险（`ok = true`）；独立测试 `rollback` 成功将临时副本恢复至与 `v1` SHA-256 完全一致。
