# 科研数据图表生成与编辑 Skill (`scientific-data-chart-skill`) — 提交说明

- **对应赛题**：科研数据图表生成与编辑（`challenge-1bd90d8a` / `scientific_data_chart`）
- **极简 3 工具架构**：`scripts/intake.py` → `scripts/build_or_edit.py` → `scripts/verify_and_package.py` + `references/design_spec.json` + `examples/minimal_example.json`。纯 UTF-8 文本，0 二进制、0 软链接、0 密钥。

## 好任务
解决科研数据作图中常见的数值篡改、误差棒/显著性缺失、配色不兼容色盲或灰度打印、SVG 文字转曲无法二次编辑、以及中文字体缺失乱码问题。

## 好作品
1. **单命令数据接单 (`intake.py`)**：直接读取 CSV/TSV/XLSX 表头与真实行数据、PDF 文本与已有 SVG 文本/色值，锁定系统可用中英文字体。
2. **出版级双模作图引擎 (`build_or_edit.py`)**：基于 Matplotlib (`svg.fonttype='none'`) 支持柱状图、分组柱状图、折线图、散点图、箱线图、小提琴图、热图与多子图组合，统一采用 Okabe-Ito 色盲安全色板、误差棒与显著性括号；同时支持源保真 SVG 编辑与 `geometry_sha256` 校验。
3. **审计与契约封包 (`verify_and_package.py`)**：导出矢量 PDF 与 300 DPI PNG，核验可编辑 `<text>` 与非空白渲染，输出合规 `/app/output/result.json` 与 `provenance_report.md`。

## 好效果
> 正式三案例得分与对照由 Harbor 平台统一运行，本文不编造平台成绩。

本地已完成真实 CSV 绑定多子图（误差棒 + 显著性括号 + 中英文字体）与源保真 SVG 重配色实测，PDF/PNG 渲染清晰无遮挡，Harbor 合规审核全项通过。
