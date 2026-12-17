# result.json 模板与字段字典

result.json 是**唯一的事实源**：报告数字、图表元数据、验证脚本都从它回填/核对。
contract 字段名从 `case.json` 的 `output_contract` 原样抄写（`common.find_contract` 兼容 `list[str]` / `list[dict(name)]` / `dict` / `{fields:[...]}` 四种形态；顶层键；若字段名含 `.`，视为嵌套路径 `a.b.c`）。

## 1. 骨架（步骤 1 由 `make_partial_result.py` 自动生成）

```json
{
  "case_id": "<case.json: case_id>",
  "status": "partial",
  "<contract_field_1>": null,
  "<contract_field_2>": null,
  "output_contract_fields": ["<contract_field_1>", "<contract_field_2>"],
  "sources": [{"path": "/input/<file>", "role": "raw|dictionary|db|case|other", "bytes": 0, "sha256": "<64hex>", "rows": null}],
  "data_profile": {},
  "cleaning": {"rules": [], "steps": [], "rule_order": [], "row_balance": {}, "exception_counts": {}},
  "statistics": [],
  "group_stats": [],
  "pairwise": [],
  "figures": [],
  "uncertainty": ["尚未完成：清洗/统计/图表/报告"],
  "change_records": [{"time": "<ISO>", "step": "skeleton", "action": "make_partial_result", "detail": "..."}],
  "environment": {"started_at": "<ISO>", "finished_at": null, "python": "<ver>", "pandas": true, "scipy": true, "matplotlib": true, "sqlite3": true},
  "files": {"cleaned": "cleaned.csv", "cleaning_log": "cleaning_log.json", "report": "report.md"},
  "verification": {}
}
```

## 2. 字段字典

| 字段 | 类型 | 必填 | 说明 / 填写规则 |
|---|---|---|---|
| `case_id` | string | 是 | 必须与 case.json 完全一致 |
| `status` | string | 是 | `success`（全部 contract 字段非空且验证无 FAIL）/ `partial`（有未完成项）/ `failed`（输入不可用或无结果） |
| `<contract_field>` | 按 task.md | 是 | task.md 要求的输出；**数值用 JSON number**，表用 array of objects，文本用 string；无法计算时 `null` 并在 `uncertainty` 说明 |
| `output_contract_fields` | array | 建议 | contract 字段名列表，供验证脚本核对 |
| `sources` | array | 是 | 每个输入文件一条：`path`、`sha256`、`bytes`、`role`、`rows`（数据文件填行数，非数据填 null）；附加 `encoding`（实际使用的编码）、`table`（SQLite 表名） |
| `data_profile` | object | 是 | 每个表的 `rows_raw`、`columns`、`missing_per_column`、`duplicate_rows`、`empty_table`、`column_missing`（任务要求但表中没有的列）、`type_mismatch`（猜测类型与字典不符的列） |
| `cleaning.rules` | array | 是 | 每条 `{id, order, action, target_column, condition, reason, source, ...}`，`order` = task.md 中的顺序；z 分数规则必须含 `ddof: 1`；与 `clean.py` 一一对应 |
| `cleaning.steps` | array | 是 | 执行账本（= `cleaning_log.steps`）：每条 `{rule, action, rows_before, rows_affected, rows_after, order}`；顺序必须 = `rule_order`；跳过的规则记 `action=skip` |
| `cleaning.rule_order` | array | 是 | task.md 规则顺序（含数值解析/标签映射步骤），S11 据此校验 |
| `cleaning.row_balance` | object | 是 | `rows_raw`, `rows_removed_total`（可再细分 `by_rule`）, `rows_final`；必须满足 `rows_raw = removed_total + rows_final` |
| `cleaning.exception_counts` | object | 是 | `missing_cells`, `duplicate_rows`, `invalid_values`, `outliers`, `unmatched_joins`, `parse_errors`, `div_by_zero`（整型计数；没有的填 0，不要省略） |
| `statistics` | array | 是 | 每个问题一条，见下表 |
| `group_stats` | array | 是 | **按 task.md 要求的分组统计表**：每组一行 `{group, n, mean, sd, median, q1, q3, n_flagged}`（多分组维度时每行加维度列）；报告模板 `{{group_stats\|table}}` 直接渲染 |
| `pairwise` | array | 是 | 两两比较表：`{pair, n, method, statistic, df, p_raw, p_adjusted, reject_h0, correction}`；无两两比较时 `[]` |
| `contract_summary` | array | 是 | 每个 contract 字段一句摘要（`"字段名：值/说明"`），供报告 §4.1 |
| `figures` | array | 是 | 每张图 `{file, type, shows, x_axis, y_axis, error_bars, data_source, rationale}`（S7 也接受 contract 常用的 `{name, path, type, x, y, group, note}` 键形态，任一形态齐全即可）；未出图时 `{not_produced: "<原因>"}` |
| `uncertainty` | array | 是 | 每条一句话：假设、近似、未完成项、无法解释的结果；partial/failed 时不能为空 |
| `change_records` | array | 是 | 每次修改 result.json 追加 `{time, step, action, detail}` |
| `environment` | object | 是 | 依赖可用性、起止时间、版本；不得伪造 |
| `verification` | object | 是 | `verify_result.py --write` 的摘要 `{fail, warn, checked_at}`；在步骤 6（渲染报告**之前**）写回；渲染后不再修改 result.json |
| `files` | object | 是 | 产物相对路径（相对 result.json 所在目录），渲染前登记 `report: "report.md"` |

### `statistics[]` 条目字段

| 字段 | 说明 |
|---|---|
| `question` | 对应 task.md 的问题（引用原文短语） |
| `type` | `two_group` / `multi_group` / `paired` / `correlation` / `descriptive` / `proportion` / `query` |
| `groups` / `variables` | 参与的分组列、取值、数值列 |
| `n_per_group` | 每组有效样本量 |
| `descriptives` | 每组 `mean, sd, median, q1, q3`（来自 `ministats.describe`） |
| `prechecks` | `{normality: {...}, equal_variance: {...}, independence: "assumed:<理由>|violated:<理由>", sample_size_ok: bool, outliers_noted: n}` |
| `method` | 实际使用的方法名（如 `welch_t`） |
| `alternative_method` | 前提不满足时同时报告的替代方法（如 `mann_whitney_u`），没有则 null |
| `statistic`, `df`, `p_value`, `p_adjusted` | 数值；`p_adjusted` 为多重比较校正后，单比较时等于 `p_value` |
| `correction` | `none|BH-FDR|Bonferroni`，附 `n_comparisons` |
| `effect_size` | `{name, value}`（Cohen's d、rank-biserial、η²、r） |
| `ci95` | 主统计量的 95% CI（均值差或均值） |
| `justification` | 一句话：为什么选这个方法，前提检验结果如何影响选择 |
| `approximate` | 无 scipy 时为 true |
| `warning` | 零方差、样本过小等导致无法检验时的说明 |

## 3. 填写规则
1. 先填 `cleaning` 与 `statistics`，再填 contract 字段（contract 字段往往是它们的摘要）。
2. 数值保留足够精度（p 值 ≥4 位有效数字），不要四舍五入为 0 或 1；极小 p 写 `1.2e-12`。
3. 任何“我认为/默认”的规则都写入 `cleaning.rules[].source = "default_assumption"` 并在 `uncertainty` 中出现。
4. 每次写回 result.json 都追加一条 `change_records`，并更新 `files`。
