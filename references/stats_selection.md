# 统计方法选择表

流程：**问题类型 → 前提检验 → 主方法 → 前提不满足时的替代 → 多重比较 → 效应量与 CI**。每一步的结果写进 `statistics[].prechecks / justification`。

## 1. 按问题类型选方法

| 问题类型 | 数据结构 | 前提检验 | 参数方法（前提满足） | 非参数替代（前提不满足 / 有序数据 / 小样本） | 效应量 | 备注 |
|---|---|---|---|---|---|---|
| 两组比较（独立） | 1 个二值分组 × 1 个数值结果 | 正态性（每组）、方差齐性、独立性、异常值 | 方差齐 → Student t；方差不齐 → **Welch t**（默认更稳妥） | Mann-Whitney U | Cohen's d / rank-biserial | 任一组 n<3 或 SD=0 → 仅描述统计 |
| 多组比较（独立） | 1 个多水平分组 × 1 个数值结果 | 正态性、方差齐性、独立性 | 单因素 ANOVA（方差不齐 → Welch ANOVA，若无实现则说明） | Kruskal-Wallis | η² / ε² | 显著后再做事后两两比较 + 校正 |
| 配对/重复测量 | 同一受试者两次测量 | 差值正态性 | 配对 t | Wilcoxon 符号秩 | Cohen's d_z | 必须按受试者配对，不能当独立样本 |
| 两数值变量关系 | 两个连续变量，近似线性、无严重异常值 | 线性形态（散点）、正态性（用于 p 值）、异常值 | Pearson r + p | Spearman ρ | r / ϱ 本身 | n<3 不计算；相关≠因果 |
| 数值 × 类别（多水平）描述 | 分组列 × 数值列 | — | 分组均值±SD、中位数[IQR] | — | — | 报告同时给 n |
| 比例/计数 | 二值结果 × 分组 | 期望频数 ≥5 | 卡方独立性检验 / Fisher 精确检验（2×2 且期望<5） | Fisher | Cramér's V | 无 scipy 时用卡方近似并标注 |
| 趋势 | 有序自变量 × 数值 | 线性 | 线性回归斜率（描述） | Spearman ρ | 斜率与 R² | 不做因果推断 |
| 数据库查询 | 多表关联 | 键唯一性、匹配率 | SQL JOIN + 聚合 | — | — | 报告 `unmatched_joins` |

## 2. 前提检验与判定标准

| 前提 | 检验 / 判定 | 通过标准 | 不通过时 |
|---|---|---|---|
| 正态性 | Shapiro-Wilk（n≤5000）/ D'Agostino K²（n>5000）/ Jarque-Bera（无 scipy） | p > 0.05；或偏度 \|skew\|<1 且 n≥30（CLT） | 用非参数替代；n 较大时 t 检验对偏离稳健，可两者并报 |
| 方差齐性 | Levene（Brown-Forsythe，中位数中心） | p > 0.05 | 两组 → Welch t；多组 → Welch ANOVA 或 Kruskal-Wallis |
| 独立性 | 无法从数据检验；按设计判断 | 任务/字典表明观测相互独立 | 重复测量 → 改用配对方法；无法判断 → `independence="assumed: ..."` 写入 uncertainty |
| 样本量 | 每组 n | 参数检验 n≥3（建议 ≥10/组）；非参数 n≥5 | 合并组或仅描述 |
| 异常值 | IQR×1.5 标记 | 不影响结论 | 报告含/不含异常值两版；或改用非参数 |
| 多重比较 | 比较次数 m | m=1 无需校正 | m>1 → BH-FDR（探索性）或 Bonferroni（确证性），同时报告校正前后 p |
| 球形性（重复测量 >2 次） | 无法检验时 | — | 用 Friedman 或说明近似 |

## 3. 选择依据必须写入 `justification` 的句式
- “两组独立样本，Shapiro p=0.42/0.10 近似正态，Levene p=0.03 方差不齐 → 采用 Welch t；同时报告 Mann-Whitney U 作为对照。”
- “三组，每组 n≥15，Kruskal-Wallis 显著（p=0.003）→ 事后 Dunn 检验（无实现时用两两 Mann-Whitney + BH 校正）。”
- “无 scipy，p 值由 ministats 近似（t 分布不完全贝塔，精度 ~1e-10），approximate=true。”

## 4. 多重比较校正
| 方法 | 适用 | 实现 |
|---|---|---|
| Holm step-down | 事后两两比较的默认（族错误率控制强于 Bonferroni 的功效） | `patterns.welch_holm(groups)` / `ministats.holm(p_list)` |
| BH-FDR | 探索性、比较数多 | `ministats.bh_fdr(p_list)` |
| Bonferroni | 确证性、比较数少（≤5） | `ministats.bonferroni(p_list)` |
| 无需校正 | 仅 1 个预先指定的比较 | `correction="none", n_comparisons=1` |
task.md 指定校正方法时以 task.md 为准，并在 `statistics[].correction` 写明方法与 `n_comparisons`。

## 5. 结果解读的诚实表达
- p<0.05 只写“差异有统计学意义”，不写“证明”。
- 报告效应量与 CI；CI 跨 0 时说明“不能排除无差异”。
- 前提检验不通过、近似实现、样本过小、异常值处理方式都写进 `uncertainty`。
- 不做任务未要求的因果、预测或分组建模；若做了必须标注 `exploratory=true`。
