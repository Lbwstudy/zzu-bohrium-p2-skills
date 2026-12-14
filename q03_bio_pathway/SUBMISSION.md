# 生物机制与信号通路图 Skill (`biological-mechanism-pathway-skill`) — 提交说明

- **对应赛题**：生物机制图与信号通路图（`challenge-83d4f050` / `biological_mechanism_pathway`）
- **极简 3 工具架构**：`scripts/intake.py` → `scripts/build_or_edit.py` → `scripts/verify_and_package.py` + `references/design_spec.json` + `examples/minimal_example.json`。纯 UTF-8 文本，0 二进制、0 软链接、0 密钥。

## 好任务
解决生物通路图绘图中亚细胞区室混杂、抑制（T-bar）与激活极性错画、翻译后修饰（PTM）标注混乱、缺少文献溯源以及无法二次编辑等痛点。

## 好作品
1. **单命令生物材料接单 (`intake.py`)**：提取论文全文、数据表与已有 SVG 元素，探测中英文字体栈并识别契约字段。
2. **区室化通路双模引擎 (`build_or_edit.py`)**：内置胞外空间、质膜双分子层、胞质、线粒体、内质网、细胞核分层布局，9 类分子实体图元、PTM 徽章（`P`/`Ub`/`Ac`/`Me`）与 8 类跨引擎一致调控连线（含内联 T-bar 与显式虚线），以及源保真 SVG DOM 编辑。
3. **审计与契约封包 (`verify_and_package.py`)**：核验抑制 T-bar 合规、零节点重叠、图例同步与非空白 PNG 渲染，输出 `/app/output/result.json` 与 `provenance_report.md`。

## 好效果
> 正式三案例得分与对照由 Harbor 平台统一运行，本文不编造平台成绩。

本地已完成跨胞外-质膜-胞质-细胞核信号通路生成（含 PTM 徽章、抑制 T-bar、反馈回路）与源保真补丁实测，视觉渲染清晰，Harbor 合规审核全项通过。
