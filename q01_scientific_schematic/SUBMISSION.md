# 科研示意图生成与编辑 Skill (`scientific-schematic-skill`) — 提交说明

- **对应赛题**：科研示意图生成与编辑（`challenge-98e5a474` / `editable_relationship_schematic`）
- **极简 3 工具架构**：根目录含 `SKILL.md`、`SUBMISSION.md`、`GITHUB_URL.txt`，以及 `scripts/`（`intake.py` / `build_or_edit.py` / `verify_and_package.py`）、`references/design_spec.json`、`examples/minimal_example.json`。全 UTF-8 纯文本，0 二进制、0 软链接、0 敏感凭证。

## 好任务
解决科研示意图制作中常见的五大痛点：语义极性错画（抑制画成激活）、凭空编造实体与数值、多节点重叠/画布裁切、仅输出不可编辑位图、以及中文导出回退豆腐块。

## 好作品
1. **单命令接单探查 (`scripts/intake.py`)**：自动读取 `/input/case.json`、`task.md`、PDF 全文、CSV 表格与已有 SVG 结构，探测中英文字体栈并路由新建/编辑模式。
2. **高容错双模引擎 (`scripts/build_or_edit.py`)**：生成模式内置全别名容错、嵌套容器避让、8 类语义箭头（含显式虚线与内联 T-bar 跨引擎一致渲染）、CSV 数据绑定与中英文自适应同步图例；编辑模式支持有/无 ID 源保真补丁并校验 `geometry_sha256`。
3. **闭环审计与契约封包 (`scripts/verify_and_package.py`)**：多后端导出 PDF + 300 DPI PNG、验证非空白与几何/图例零违规，无损保留 `case_id` 与全部 `output_contract` 字段输出 `/app/output/result.json` 与 `provenance_report.md`。

## 好效果
> 正式三案例得分与对照由 Harbor 平台统一运行，本文不编造平台成绩。

本地已完成新建模式（含中英文混排、嵌套容器、抑制 T-bar、虚线反馈回路、别名容错）与编辑模式（文本/配色源保真补丁、`geometry_invariant_verified == true`）端到端实测，PDF/PNG 视觉检视清晰无重叠，Harbor 静态与合规审计全项通过。
