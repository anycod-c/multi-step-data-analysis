---
name: multi-step-data-analysis
description: 科研表格数据的端到端分析协议（导入→清洗→统计→作图→报告）。当任务给出 case.json/task.md、CSV 或 SQLite 数据，并要求清洗缺失/重复/异常值、分组比较或相关等统计检验、选择并绘制图表、写出可复核的 result.json 与报告时使用。每一步都有可执行的质量门（含按 task.md 顺序执行规则与行数守恒校验）、经过测试的代码模式库、失败回退和预算检查点，强调先保存诚实的部分结果再逐步完善。
---

# 多步骤数据分析协议 V4（协议加固 + 经过测试的代码模式库）

本 Skill 不含任何数据集专属答案。所有规则、字段名、统计项都从运行时 `/input/case.json`、`/input/task.md` 与数据字典读取。
执行 Agent 的角色：**按下面的步骤顺序执行，每一步先跑脚本/代码，再过质量门，不过则回退；严禁跳过质量门直接写报告。** 代码优先 `import patterns`，不要重写解析/关联/统计代码。

记号：`$SKILL` = 本 SKILL.md 所在目录；`$IN` = 输入目录（默认 `/input`）；`$WORK` = 工作目录（默认 `/app/work`）；`$OUT` = 输出目录（默认 `/app/output`）。运行时若平台给出不同路径，以 `case.json`/任务说明为准。Python 代码里：`sys.path.insert(0, os.path.join(SKILL, "scripts"))`。
**中间结果位置约定**：`cleaning_log.json`、`stats.json`、`figures.json`、`profile.json` 一律先写 `$WORK/<name>.json`，再复制到 `$OUT/<name>.json`；`result.files` 与 `verify_result.py` 引用的都是 `$OUT` 副本。所有 JSON 以 UTF-8（`ensure_ascii=False`）写出。

## 0. 总览与最少调用路径（≤25 次工具调用）

```
步骤 0 读题+输入清单 ─► 1 骨架 result.json ─► 2 剖面 ─► 3 清洗(按 task.md 顺序记账) ─► 4 统计 ─► 4b 图表
      ─► 5 result.json 完整化 ─► 6 验证(--write) + 写回验证摘要 ─► 7 渲染报告 ─► 只读校验(不加 --write)
```

| # | 调用 | 做什么 | 产出 |
|---|---|---|---|
| 1 | 读 `task.md` + `case.json`（一次读两个文件） | 抄 contract 字段、规则顺序、问题清单 | — |
| 2 | 写 `$WORK/task_checklist.md` | 问题清单 + `rule_order`（task.md 原文顺序） | checklist |
| 3 | `make_partial_result.py` | 骨架 result.json（含全部 contract 字段 + sha256，兼作输入清单） | `$OUT/result.json` |
| 4 | `profile_input.py` | 编码/表头/类型/重复/SQLite 表 | `$WORK/profile.json` |
| 5 | 读 `profile.json`（必要时读数据字典） | 决定表头映射、列类型 | — |
| 6 | 写 `clean.py`（用 patterns P1–P5） | 一次写完 | `$OUT/code/clean.py` |
| 7 | 运行 `clean.py` | 清洗 + `cleaning_log.json`（含 rule_order/steps） | `$OUT/cleaned.csv`、`$WORK/cleaning_log.json`（复制到 `$OUT`） |
| 8 | 写 `stats.py`（ministats + patterns P6/P7） | 描述统计、前提检验、检验、校正、分组表 | `$OUT/code/stats.py` |
| 9 | 运行 `stats.py` | 统计 | `$WORK/stats.json`（复制到 `$OUT`） |
| 10 | 写 `make_figures.py` | 1–2 张图 | `$OUT/code/make_figures.py` |
| 11 | 运行 `make_figures.py` | PNG + `figures.json` | `$OUT/figures/*.png`、`$WORK/figures.json`（复制到 `$OUT`） |
| 12 | 写 `assemble_result.py` | 从 `$WORK/*.json` 回填 contract 字段、`group_stats`、`pairwise`、`contract_summary` | `$OUT/code/assemble_result.py` |
| 13 | 运行 `assemble_result.py` | result.json 完整化 | `$OUT/result.json` |
| 14 | `verify_result.py --write` | S1–S12 | `$OUT/verification.json` |
| 15–16 | 修复 FAIL（≤2 轮）后重跑 `verify --write` | 无 FAIL | — |
| 17 | 把 `verification` 摘要 + change_record 写回 result.json（可用 `assemble_result.py --finalize` 或一段小脚本），并登记 `files.report`（已存在则保留） | 渲染前最后修改 | `$OUT/result.json` |
| 18 | 复制模板到 `$WORK/report_template.md`，按 task.md 增删槽位（无槽位的结果键按分组表槽位写法自行扩展，见步骤 7） | 分组统计表等 | 模板 |
| 19 | `render_report.py` | 回填 | `$OUT/report.md`、`report_numbers.json` |
| 20 | `verify_result.py --report`（**只读**，不加 `--write`） | 同源校验 | 退出码 0 |
| 21–25 | 预留：编码/数据库失败回退、图缺失补图、字段补齐 | — | — |

超过 25 次调用通常意味着：在排查 Skill 脚本而不是在分析数据——先看 `docs/USAGE.md` §8 的常见故障，再决定是否重跑。

## 1. 预算与时间检查点

| 阶段 | 请求预算 | 时间 | 检查点 |
|---|---|---|---|
| 步骤 0–1 | ≤3 | ≤90 s | **90 s 时 `$OUT/result.json` 必须存在** |
| 步骤 2 | ≤2 | ≤90 s | 180 s |
| 步骤 3 | ≤5 | ≤240 s | 420 s 时必须有 `cleaned.csv` + `cleaning_log.json` |
| 步骤 4/4b | ≤8 | ≤300 s | 600 s 未完成统计 → 只做描述统计 + 非参数检验；只做 1 张核心图 |
| 步骤 5–7 | ≤7（必须保留） | ≤160 s | 760 s 未完成 result.json → 直接收尾，status=partial |

硬性规则：64 次请求中至少保留 **8 次** 给步骤 5–7；任何步骤失败两次：记录到 `change_records` 与 `uncertainty`，标记该项未完成，继续下一步，不要重来。

## 2. 步骤详解

### 步骤 0：读题、环境探测、输入清单
- 完整阅读 `task.md` 与 `case.json`，抄录 `case_id`、`output_contract` 全部字段名（原样）、**规则出现的先后顺序**（`rule_order`）与“必须回答的问题清单”到 `$WORK/task_checklist.md`。
- 运行 `python -c "import pandas, numpy, scipy, matplotlib, sqlite3"`，逐个记录可用性（无 pandas → `csv`+numpy 模式；无 scipy → `ministats`/`patterns` 近似并标 `approximate=true`；无 matplotlib → 不出图，`figures` 写明原因）。
- 输入清单与 sha256 由步骤 1 的 `make_partial_result.py --inputs $IN` 自动写入 `sources`（不必单独计算）。
- 质量门：`case_id` 非空；contract 字段数 ≥1；`rule_order` 与 task.md 一致。回退：`case.json` 缺失 → `make_partial_result.py --fields-from-task "a,b,c"`，并写入 `uncertainty`；`$IN` 为空 → status=failed。

### 步骤 1：立刻写出诚实的骨架 result.json
- `python "$SKILL/scripts/make_partial_result.py" --case "$IN/case.json" --out "$OUT/result.json" --work "$WORK" --inputs "$IN"`（已存在时只补缺失字段）。脚本兼容 contract 的 `list[str]` / `list[dict(name)]` / `dict` / `{fields:[...]}` 四种形态，骨架顶层包含**每个**字段（null 占位）。
- 质量门：`python "$SKILL/scripts/verify_result.py" --result "$OUT/result.json" --case "$IN/case.json" --allow-partial` 在 S1–S4 无 FAIL。

### 步骤 2：数据剖面（不修改数据）
- `python "$SKILL/scripts/profile_input.py" --inputs "$IN" --out "$WORK/profile.json"`：编码、分隔符、行数、列名、每列非空/可解析比例、重复行、空表；SQLite 表/列/行数；无法读取的文件及错误类别。
- 质量门：task.md 提到的每个字段都能定位。**无表头 CSV**（列名为 `col1..colN`）→ 用 `patterns.detect_headerless` 确认，再按数据字典顺序 `map_headerless_columns` 命名，映射写入 `data_profile.headerless_mapping`。列缺失 → 记录并跳过依赖该列的规则。
- 回退：编码错误 → `utf-8-sig → utf-8 → gbk → latin-1`；数据库连接失败/权限不足 → 记录错误原文，改读 CSV 副本，无则 status 保持 partial。

### 步骤 3：清洗（硬质量门：按 task.md 顺序执行，每步记账，守恒校验）
- 先写 `$WORK/cleaning_rules.json`：每条 `{id, order, action, target_column, condition, reason, source(task.md|dictionary.md|default_assumption), ...}`。**`order` 必须等于该规则在 task.md 中出现的顺序**；数值解析、无表头列命名、标签映射、SQLite 关联都是规则步骤。task.md 未规定的规则放最后并标 `default_assumption`。
- 写 `$WORK/clean.py`（模式见 `references/code_patterns.md` §3 与 `scripts/patterns.py`），按 `rule_order` 逐条执行；每条规则后记录 `rows_before, rows_affected, rows_after, order`；被跳过的规则也记 `action="skip"`、`rows_affected=0`、原因。输出 `$WORK/cleaning_log.json` 并复制到 `$OUT/cleaning_log.json`（验证器 S11 默认读 `$OUT` 副本；结构见 code_patterns §3：`rows_raw, rows_final, rule_order, rules, steps, exception_counts`）与 `$OUT/cleaned.csv`。
- **z 分数规定（R5）**：异常值/标准化用 z 分数时，一律 **ddof=1**（样本标准差），分组数据用**分组内 z**（`patterns.group_zscores(..., ddof=1)`）；规则里必须写 `"ddof": 1`，S12 会检查。
- 异常分类计数：缺失、重复、无效值、异常值、未匹配关联、解析失败（见 `references/exception_table.md`），写入 `exception_counts`（没有的填 0）。
- 质量门（S11，`verify_result.py` 读取 `cleaning_log.json`）：① `rule_order` 存在且每条规则都有 step；② step 顺序 = rule_order 顺序；③ 行数链 `steps[i].rows_after == steps[i+1].rows_before`，首尾接 `rows_raw/rows_final`；④ **守恒** `rows_raw == Σ(drop 步骤删除数) + rows_final`；⑤ `cleaned.csv` 行数 == `rows_final`。任一不满足 = FAIL，必须修复后才能进入统计。
- 回退：列缺失 → 规则 `skip` 并记 `column_missing`；类型不符 → `patterns.parse_number` 转换，失败计入 `parse_errors`；除零 → 结果置 null 并计数；清洗后行数为 0 → status=partial，统计标“不可执行”。

### 步骤 4：统计（前提检验 → 方法选择 → 多重比较）
- 对每个问题：描述统计（n、均值、SD、中位数、IQR）→ 前提检验（正态性、方差齐性、独立性判断、样本量）→ 按 `references/stats_selection.md` 选主方法 → 前提不满足时同时报告替代方法。
- 两两比较默认 **Welch t + Holm**（`patterns.welch_holm`）；task.md 指定 BH-FDR/Bonferroni 时用 `ministats.bh_fdr/bonferroni`；多组非参数用 `patterns.kruskal_wallis_ties`（结值校正；无 scipy 时标 `approximate=true`）。
- 结果写 `$WORK/stats.json` 并复制到 `$OUT/stats.json`（`files.stats` 登记 `$OUT` 副本）：`statistics[]`（`question, type, groups, n_per_group, descriptives, prechecks, method, alternative_method, statistic, df, p_value, p_adjusted, correction, n_comparisons, effect_size, ci95, justification, approximate`）、`group_stats`（分组统计表：每组 `group, n, mean, sd, median, q1, q3, n_flagged`，分组维度按 task.md 要求）、`pairwise`（两两比较表）。
- 质量门：task_checklist 每个统计问题都有条目；每条有 n、统计量、p、依据；p ∈ [0,1]；多重比较已校正或说明“仅单个比较”。
- 回退：组 n<3 或方差为零 → 只报告描述统计并记录原因。

### 步骤 4b：图表
- 按 `references/chart_selection.md` 选型；`matplotlib` 保存 PNG（dpi≥150，图内文字英文），轴标签 = “名称（单位）”，单位从数据字典取；误差棒注明 SD/SE/95%CI 并与统计量一致；写 `$WORK/figures.json` 并复制到 `$OUT/figures.json`：`[{file, type, shows, x_axis, y_axis, error_bars, data_source, rationale}]`（S7 也接受 `{name, path, type, x, y, group, note}` 键形态，任一形态齐全即可）。
- 回退：无 matplotlib → `figures: [{"not_produced": "matplotlib unavailable"}]`。

### 步骤 5：result.json 完整化
- 读取 `$WORK/*.json`，按 `references/result_contract.md` 组装：contract 字段按 task.md 语义填值（数值用 JSON number）；`data_profile`、`cleaning{rules, steps, row_balance, exception_counts}`、`statistics`、`group_stats`、`pairwise`、`figures`、`uncertainty`、`change_records`、`environment`、`files` 填齐；`contract_summary` 列出每个 contract 字段的一句话摘要（供报告）。
- 质量门：`verify_result.py`（不加 `--allow-partial`）通过；每个数值可追溯到 `stats.json` 或 `cleaning_log.json`。status：全部 contract 字段非空且无 FAIL → `success`；否则 `partial`；输入不可用 → `failed`。

### 步骤 6：验证 result.json，并把验证摘要写回（最后一次修改 result.json）
- `python "$SKILL/scripts/verify_result.py" --result "$OUT/result.json" --case "$IN/case.json" --out-dir "$OUT" --write` → 逐条修复 FAIL（含 S11 顺序/守恒、S12 ddof）→ 重跑直到无 FAIL。
- 把 `verification.json` 的摘要 `{fail, warn, checked_at}` 写入 `result.json.verification`，追加一条 `change_records`，并在 `files` 中登记 `report: "report.md"`（已登记则保留，不要覆盖）、`cleaning_log`、`stats`、`figures`、`code`（均指向 `$OUT` 中的副本）。**这是渲染报告前对 result.json 的最后一次写入。** 此阶段 `report.md` 尚不存在，`verify_result.py --write` 对此只报 WARN，属正常。

### 步骤 7：渲染报告 → 只读校验（渲染后不再改 result.json）
- 复制 `templates/report_template.md` 到 `$WORK/report_template.md`；按 task.md 增删槽位（模板已含“分组统计表” `{{group_stats|table}}`、两两比较 `{{pairwise|table}}`、执行账本 `{{cleaning.steps|table}}` 等槽位；task.md 要求的其他分组表复制一行改成对应字段即可）。
- **结果键没有槽位时自行扩展**：task.md 要求的结果键（如回归系数对象、按组均值对象、其他分组表）在模板中没有槽位时，照 §3.3 分组统计表槽位的写法在报告相应章节新增一节，例如 `{{regression_coefficients|table}}`、`{{group_means|table}}`（`|table` 把对象渲染为每键一行、把 list[dict] 渲染为表格；字符串/数值直接 `{{path}}`，列表用 `|list`）。不要把数字手写进报告；`render_report.py` 退出码 2 表示该字段在 result.json 中不存在，补齐字段后重新渲染或删除槽位。扩展槽位在渲染前完成；`files.report` 在步骤 6 已登记（已存在则保留），不要在渲染后改 result.json。
- `python "$SKILL/scripts/render_report.py" --template "$WORK/report_template.md" --result "$OUT/result.json" --out "$OUT/report.md"`（同时写 `report_numbers.json`）。退出码 2 表示有槽位在 result.json 中无对应字段（渲染为“本节无数据”）：要么补字段后**重新渲染**，要么删除槽位；不要手写数字。
- **最终校验（只读）**：`python "$SKILL/scripts/verify_result.py" --result "$OUT/result.json" --case "$IN/case.json" --out-dir "$OUT" --report "$OUT/report.md"`（**不加 `--write`**，不修改任何文件）。S8 同时核对 `report_numbers.json` 的值与 `result.json` 当前值、以及 result.json 的 sha256 是否与渲染时一致——渲染后改了 result.json 会 FAIL，此时只能重新渲染。
- 质量门：无 FAIL；报告无 `{{`；含“输入与指纹”“清洗规则与行数账本”“统计方法与前提检验”“分组统计表”“图表清单”“局限与未完成项”。

## 3. 预算耗尽时的保底顺序
1. `$OUT/result.json` 存在且含全部 contract 字段（哪怕为 null）。
2. `cleaned.csv` + `cleaning_log.json`（含 rule_order/steps/守恒）。
3. `stats.json` 的描述统计与分组表。
4. `report.md`（可短，但必须与 result.json 同源）。
5. 图表。

## 4. 配套文件
- `scripts/patterns.py`：**经过测试的代码模式** P1 数值解析（千分位/单位后缀/NA 变体）、P2 无表头 CSV 按字典命名、P3 标签映射、P4 SQLite 映射表与左关联（未匹配计数）、P5 分组内 z（ddof=1）、P6 Welch+Holm、P7 结值校正 KW。
- `scripts/ministats.py`：统计函数库（describe、Welch t、Mann-Whitney、ANOVA、KW、Pearson/Spearman、正态性、Levene、BH-FDR/Bonferroni/Holm、IQR/z 异常值、CI），有 scipy 自动优先。
- `scripts/common.py`：contract 四形态解析、路径读写、sha256（各脚本共用）。
- `scripts/make_partial_result.py`、`profile_input.py`、`render_report.py`、`verify_result.py`（S1–S12 质量门）。
- `references/code_patterns.md`：模式索引 + pandas/numpy 两套片段 + cleaning_log 结构。
- `references/result_contract.md`、`exception_table.md`、`stats_selection.md`、`chart_selection.md`。
- `templates/report_template.md`：报告模板（含分组统计表槽位）。
- `examples/`：最小示意（标注“示例”）。`docs/USAGE.md`：用法、边界、常见故障、自查。

## 5. 适用边界
- 适用于：CSV/SQLite 等表格数据，样本量在数十到数十万行，任务为清洗、分组比较、相关/回归描述、作图与报告。
- 不适用于：图像/文本/基因组等非表格数据；因果推断或机器学习预测（可做描述但须在 `uncertainty` 声明）；非 SQLite 数据库（记录 `database_error`）。
- 所有规则、字段、单位均来自运行时输入；本 Skill 不预设任何数据集名称、列名或数值。
