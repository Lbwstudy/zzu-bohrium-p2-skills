# 学术汇报内容组织 Skill (`academic-talk-organization-skill`) — 提交说明

- **对应赛题**：学术汇报内容组织 / 按听众与时长组织学术汇报的 Skill（`challenge-20870c35` / `ARMI:2611.000101v1`）
- **提交目录结构**：根目录包含 `SKILL.md`、`SUBMISSION.md`，以及 `scripts/`（5 个 Python 3.10+ CLI 工具）、`references/`（5 类听众画像、语速-时长预算与证据强度反夸大规则配置）、`examples/`（标明 `[EXAMPLE ONLY]` 的 5 分钟评审汇报规划）。全部为纯 UTF-8 文本文件，不含任何二进制文件、软链接或敏感凭证。

---

## 好任务

学术汇报的核心挑战不是“把论文浓缩塞进 PPT”，而是针对不同**报告目标、听众先验知识、严格时长与页数上限**完成取舍与叙事重构。通用 Agent 的典型失败包括：
1. **听众与时长脱节**：给 5 分钟评审汇报做出 18 页长篇讲稿，或给跨学科评委堆砌未解释的细分领域缩写；
2. **结论超纲拔高（Overclaim）**：把 `n=2` 的初步探索现象写成“完全证明”，未向听众诚实标注证据强度与适用边界；
3. **台上与备用混为一谈**：把繁琐对照参数和次要表全部堆在主台页，导致主线稀释、超时，且被追问机制/对照/局限时毫无预案。

本 Skill 将“听众-时长-语速预算计算 → 证据强度四级标注与反夸大硬拦截 → 主台页/Backup 备用页分区 → 四维追问应答库交叉绑定 → 冻结模板编译与渲染审计”落地为可复跑的确定性工程流水线。

---

## 好作品

### 核心创新与流程
1. **听众画像与语速-时长预算引擎 (`references/audience_pacing_profiles.json` + `scripts/plan_talk_budget.py`)**：
   - 内置 5 类典型学术汇报听众画像（`group_meeting` 组会 / `thesis_defense` 学位答辩 / `grant_or_paper_review` 项目与论文评审 / `conference_peers` 会议同行 / `interdisciplinary` 跨学科听众）的差异化章节时间配比与术语解释策略；
   - 按中英文真实语速区间（中文 160–225 字/分、英文 110–155 词/分）定量校验演讲备注总字数与单页时长，杜绝“5 分钟汇报写 12 分钟讲稿”；
   - **四级证据强度与反夸大检测**：强制每页正文标注 `strong | moderate | exploratory | limited` 及原文 `source_refs`，自动扫描 `exploratory`/`limited` 页是否误用“proves / 彻底解决 / 完全证明”等超纲措辞并报错拦截；
   - **四维问答准备交叉核验**：核查 `qa_bank` 是否覆盖 `mechanism`、`data_statistics`、`controls_baselines`、`limitations_scope` 四大追问维度，并验证每条引用的 `backup_slide_id` 真实存在于 `backup_slides[]`。
2. **主台页 + Backup 备用页分区编译 (`scripts/compile_talk_deck.py`)**：在组织方冻结模板 `.pptx` 上自动编译主台页（带证据强度徽章、单页时长提示与原文页脚）、`Backup Slides` 分隔页与编号备用页（`[B1]`、`[B2]`...），并输出结构化 `evidence_and_qa_map.json`。
3. **溢出/备注复读审计与渲染 (`scripts/audit_and_render_deck.py`) + 契约封包 (`scripts/build_result_json.py`)**：检查文本框溢出、演讲备注非复读（Jaccard 重合度）与 PDF/PNG 预览，无损保留 `case_id` 和原 `output_contract` 全部字段写入 `/app/output/result.json`。

---

## 好效果

> **诚实说明**：正式比赛评测分数与基础 Agent / Skill Agent 三案例对照结果由 Bohrium / Harbor 平台在隔离容器中执行产生，本文不编造任何平台评测分或正式案例输出。

以下为本地使用合成 5 分钟评审汇报用例（`examples/minimal_talk_plan.json`，非正式赛题）完成的端到端工程实测：
1. **Harbor 提交包合规自检**：全部纯 UTF-8 文本文件，0 二进制文件与软链接，全部 5 个 Python CLI 脚本均通过语法解析与 `--help` 检查。
2. **预算、反夸大与 Q&A 交叉核验实测**：5 页主台页（计划总计 300s = 5.0 min，演讲备注估算时长与 5 min 严密匹配）、2 页编号 Backup 备用页（`B1`/`B2`）及 4 条四维 Q&A 全部通过 `plan_talk_budget.py validate`（`ok = true`，0 issues，4/4 Q&A 维度全覆盖，且将 55 °C `n=2` 数据诚实标为 `limited`/`exploratory` 写入 `uncertainty[]`）。
3. **编译与渲染审计实测**：成功编译 8 页完整 `.pptx`（5 主台 + 1 分隔页 + 2 Backup 页）及 `evidence_and_qa_map.json`，`audit_and_render_deck.py` 通过（0 溢出、非复读备注全部达标），`build_result_json.py` 无损保留模拟 `output_contract` 全部字段。
