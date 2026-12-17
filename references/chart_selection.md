# 图表选型表

原则：图型由**数据形态**与**结论意图**决定；坐标轴标签必须带量纲（单位来自数据字典，缺单位写“（单位未注明）”）；误差表示（SD/SE/95%CI）必须与 `statistics` 中实际使用的量一致，并在图注写明。

## 1. 选型表

| 数据形态 | 结论意图 | 首选图型 | 备选 | 不推荐 | 注意事项 |
|---|---|---|---|---|---|
| 1 个分类变量 × 1 个数值（2–5 组） | 组间比较 | 带散点的箱线图（box + strip） | 小提琴图 | 只画均值柱状图（隐藏分布） | 显示每组 n；y 轴单位 |
| 分类 × 数值（≥6 组或长标签） | 排序比较 | 水平条形图（均值 + 误差棒） | 点图（dot plot） | 饼图 | 条形图从 0 起 |
| 两个数值变量 | 相关/趋势 | 散点图 + 回归线（可选 CI 带） | 2D 密度 | 双轴折线 | 标注 r 与 p；异常点可见 |
| 分类 × 分类 | 频数构成 | 分组条形图 / 堆叠条形图 | 热图（计数） | 饼图 >5 类 | 百分比图注明分母 |
| 单个数值变量 | 分布 | 直方图（+ KDE） | 箱线图、ECDF | y 轴截断 | 说明 bin 宽度 |
| 两个数值变量 × 一个分组 | 组间关系差异 | 分色散点图（每组一个颜色） | 分面散点 | 3D 散点 | 图例 + 颜色可区分 |
| 配对数据 | 个体变化 | 配对连线图（before-after） | Bland-Altman（一致性） | 两个独立箱线图 | 每条线一个受试者 |
| 时间序列 | 趋势 | 折线图（含区间带） | — | — | x 轴为日期 |
| 多变量汇总 | 相关结构 | 相关系数热图（标注数值） | 散点矩阵 | — | 色标写明度量 |

## 2. 作图硬性规则
1. 轴标签：`“物理量名称（单位）”`，例如 `抗压强度（MPa）`；单位从数据字典读取。
2. 误差棒：图注写明 `误差棒 = 95% CI（t 分布）` 或 `±1 SD`；与 `statistics[].ci95` 同源。
3. 条形图纵轴从 0 开始；箱线图/散点图可以不从 0 开始但需标注。
4. 不要用双 y 轴、3D、截断误导；不要用饼图表达数值比较。
5. 标题写结论或内容，不写“图1”单独成题；图中字体 ≥10 pt，dpi ≥150，图幅约 6×4 英寸。
6. 每张图在 `figures.json` 中记录 `rationale`（为什么选这种图）与 `data_source`（哪张表、哪一列、哪个统计条目）。
7. 输出 PNG 到 `$OUT/figures/`，文件名语义化（`box_<col>_by_<group>.png`），不使用中文/空格路径以避免编码问题。
8. 评测环境通常没有中文字体（DejaVu Sans 缺 CJK 字形，会显示方框）：**图内文字用英文**（量纲单位可保留原符号），中文解释写在图注/报告与 `figures.json` 中。若 `matplotlib.font_manager` 能找到 CJK 字体（如 `Microsoft YaHei`、`Noto Sans CJK SC`），才使用中文标签。

## 3. 与统计结果的一致性检查
| 统计条目 | 图中应体现 |
|---|---|
| `descriptives.mean/sd` | 若画均值±SD，数值必须等于 `descriptives` |
| `ci95` | 误差棒若标为 CI，上下界必须等于 `ci95` |
| `prechecks.outliers_noted > 0` | 散点/箱线图应显示异常点，不隐藏 |
| `alternative_method` 使用 | 图注说明主检验与非参数结果 |

## 4. 代码片段（pandas + matplotlib）
```python
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(6, 4), dpi=150)
groups = [g["value"].dropna().values for _, g in df.groupby("group_col")]
try:
    ax.boxplot(groups, tick_labels=[str(k) for k in df["group_col"].unique()], showfliers=True)  # matplotlib>=3.9
except TypeError:
    ax.boxplot(groups, labels=[str(k) for k in df["group_col"].unique()], showfliers=True)      # 旧版
for i, g in enumerate(groups, 1):
    ax.scatter([i]*len(g), g, s=6, alpha=0.4, color="grey")
ax.set_xlabel("分组（单位/类别）"); ax.set_ylabel("结果变量（单位）")
ax.set_title("按分组比较结果变量（箱线图+散点；误差棒=IQR）")
fig.tight_layout(); fig.savefig(out_png); plt.close(fig)
```
