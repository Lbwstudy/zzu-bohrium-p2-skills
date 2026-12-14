# 科学图文摘要技能包 (`graphical-abstract-skill`)

## 好任务
将复杂科研论文或实验数据凝练为高传播力的**期刊级图文摘要（Graphical Abstract）**，采用“01 科学问题 → 02 核心方法 → 03 关键结果 → 04 机理与价值”四要素视觉叙事，并支持 CSV 数据直连与既有 SVG 无损修订。

## 好作品
采用精简 3 脚本流水线（`intake.py` → `build_or_edit.py` → `verify_and_package.py`）：
- 内置 4 种学术版式（`horizontal_4panel` / `horizontal_3panel` / `grid_2x2` / `hero_top_bottom`）与 6 类视觉模块（实体流、柱状图、折线图、对比表、KPI 卡片、比例尺）；
- 严格的面板纵向空间预算机制，确保柱状图 + 对比表 + KPI 卡片同框组合时绝对不重叠、不越界；
- 画面纯净无任何调试角标，自动双语图例同步并输出可编辑 SVG + PDF + 300 DPI PNG 与完整溯源报告。

## 好效果
以极简指令降低大模型调用开销，稳定产出视觉清晰、定量准确、无重叠裁剪且完全满足 Harbor 交付契约的图文摘要作品。
