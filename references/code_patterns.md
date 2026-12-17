# 代码片段模式（pandas 与 numpy/csv 两套写法 + 经过测试的模式库）

所有片段都从 `case.json` / task.md 读取的变量出发：`TABLE`（文件或表名）、`GROUP_COL`、`VALUE_COL`、`UNIT`（来自数据字典）。把实际列名填入变量，不要在代码里写死数据集。
每段代码都要写入 `$OUT/code/`，并把日志写入 `$WORK/*.json`，供 result.json 回填。

## ★ 经过测试的代码模式（首选：直接 import，不要重写）

`scripts/patterns.py` 里的每个函数都经过自测并与 pandas/scipy 对照到 1e-6（见 `BUILD_NOTES.md`）。执行 Agent 的 clean.py / stats.py **优先 `from patterns import ...`**，只在任务有特殊要求时才写自定义代码。

| 编号 | 函数 | 解决的问题 | 自测对照 |
|---|---|---|---|
| P1 | `parse_number(s)` / `to_numeric(list)` | `'1,234.5'` 千分位、`'28 days'` 单位后缀、`'12,5'` 小数逗号、`NA/N/A/nan/-/--/?/缺失'` 变体、`(3.5)` 负数 | pandas `pd.to_numeric(df[col].str.replace(',','').str.extract(...))` |
| P2 | `detect_headerless(header)` / `map_headerless_columns(header, dict_names)` | 无表头 CSV（`col1..colN`）按数据字典顺序命名，列数不符记录问题 | `pd.read_csv(header=None).set_axis(dict_names, axis=1)` |
| P3 | `normalize_labels(values, mapping)` | 标签变体（大小写/空格/下划线/别名）→ 规范标签；未匹配计数与取值 | `pd.Series.map + str.normalize` |
| P4 | `sqlite_left_join(db, rows, key, table, map_key, map_value)` | SQLite 映射表与左关联；未匹配保留并计数（`unmatched`、`match_rate`） | `pd.merge(how='left', indicator=True)` |
| P5 | `group_zscores(values, groups, ddof=1, threshold=3.0)` | 分组内 z 分数（**ddof=1 固定**），组内 n<2 或 SD=0 → z=None | `(x - g.mean()) / g.std(ddof=1)` |
| P6 | `welch_holm(groups, labels)` | 两两 Welch t + Holm step-down 校正（校正后 p、reject） | `scipy.stats.ttest_ind(equal_var=False)` + `statsmodels multipletests('holm')` |
| P7 | `kruskal_wallis_ties(groups)` | 结值校正的 Kruskal–Wallis（有 scipy → `scipy.stats.kruskal`；无 scipy → 近似并标 `approximate=true`） | `scipy.stats.kruskal` |

**R5 规定：z 分数一律 ddof=1（样本标准差）**，`cleaning_rules.json` 中该规则必须写 `"ddof": 1`；`verify_result.py` 的 S12 会检查。

```python
import os, sys
sys.path.insert(0, os.path.join(SKILL_DIR, "scripts"))
from patterns import parse_number, to_numeric, detect_headerless, map_headerless_columns, normalize_labels, sqlite_left_join, group_zscores, welch_holm, kruskal_wallis_ties

# 1) 无表头 CSV：先用 profile_input.py 的 columns 判断，再按字典命名
mapping, problems = map_headerless_columns(profile_csv["columns"], dictionary_names)   # {"col1": "sample_id", ...}
# 2) 数值解析（千分位 / 单位后缀 / NA 变体）
vals, n_bad = to_numeric(raw_column)                                                  # n_bad → exception_counts.parse_errors
# 3) 标签映射（SQLite 映射表或字典里的别名表）
rows, join_stats = sqlite_left_join(db_path, rows, "raw_label", "label_map", "raw_label", "group")
labels, lab_stats, lookup = normalize_labels(raw_labels, {"A": ["a", "A ", "group_A"], "B": ["b"]})
# 4) 分组内 z（ddof=1）
z, z_stats, z_flags = group_zscores(values, groups, ddof=1, threshold=3.0)
# 5) 两两 Welch + Holm；多组 KW（结值校正）
pairs, pm = welch_holm(groups, labels=levels)
kw = kruskal_wallis_ties(groups)
```

## 0. 导入与依赖探测（两种写法共用）
```python
import os, sys, json, hashlib, datetime
SKILL = os.environ.get("SKILL_DIR", "<SKILL 目录>")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
import ministats  # 有 scipy 自动用 scipy，否则 numpy/纯 Python 近似
try:
    import pandas as pd; HAVE_PD = True
except Exception: HAVE_PD = False
try:
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt; HAVE_MPL = True
except Exception: HAVE_MPL = False
```

## 1. 读 CSV（编码/分隔符回退）
**pandas**
```python
def read_csv_any(path):
    for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
        for sep in (",", ";", "\t"):
            try:
                df = pd.read_csv(path, encoding=enc, sep=sep)
                if df.shape[1] > 1 or sep == ",":
                    return df, enc, sep
            except (UnicodeDecodeError, pd.errors.ParserError):
                continue
    raise RuntimeError("encoding_error: cannot decode %s" % path)
df, ENC, SEP = read_csv_any(CSV_PATH)          # 记录到 data_profile.encoding
rows_raw = len(df)
```
**csv + numpy**
```python
import csv, numpy as np
def read_csv_any(path):
    for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
        try:
            with open(path, encoding=enc, newline="") as f:
                rows = list(csv.reader(f))
            return rows, enc, ","
        except UnicodeDecodeError:
            continue
    raise RuntimeError("encoding_error")
rows, ENC, _ = read_csv_any(CSV_PATH); header = rows[0]
def col(name):
    j = header.index(name)                      # ValueError → column_missing
    out = []
    for r in rows[1:]:
        try: out.append(float(str(r[j]).replace(",", "")))
        except (ValueError, IndexError): out.append(float("nan"))
    return np.array(out)
```

## 2. 读 SQLite（只读，失败分类）
```python
import sqlite3, os
def read_table(db_path, table):
    if not os.access(db_path, os.R_OK):
        raise PermissionError("permission_denied: %s" % db_path)
    con = sqlite3.connect("file:%s?mode=ro" % db_path.replace("\\", "/"), uri=True)
    try:
        if HAVE_PD:
            return pd.read_sql_query('SELECT * FROM "%s"' % table.replace('"', '""'), con)
        cur = con.execute('SELECT * FROM "%s"' % table.replace('"', '""'))
        cols = [d[0] for d in cur.description]; data = cur.fetchall()
        return cols, data
    except sqlite3.Error as e:
        raise RuntimeError("database_error: %s" % e)
    finally:
        con.close()
```

## 3. 清洗（规则与执行一致：按 task.md 顺序，每步记账）
**硬规则**：① 规则顺序 = task.md 中出现的顺序（task.md 未说明时用 `exception_table.md` 的默认顺序并标 `source=default_assumption`）；② 数值解析、列命名、标签映射、关联都是规则步骤，必须出现在 `rule_order` 与 `steps` 里；③ 每步记录 `rows_before / rows_after`（解析与映射步骤记 `rows_affected`=被改变的单元格数，行数不变）；④ 被跳过的规则也记一条 `action="skip"`、`rows_affected=0` 并写原因；⑤ `verify_result.py` S11 读取 `cleaning_log.json` 做顺序与守恒校验，不通过 = FAIL。

`cleaning_log.json` 固定结构（示例数字仅示意）：
```json
{"rows_raw": 0, "rows_final": 0,
 "rule_order": ["r1_parse_numbers", "r2_map_labels", "r3_dedup", "r4_invalid", "r5_missing", "r6_outlier_z", "r7_join"],
 "rules": [{"id": "r1_parse_numbers", "action": "parse", "target_column": "value", "source": "task.md", "order": 1},
           {"id": "r6_outlier_z", "action": "flag", "target_column": "value", "method": "zscore", "ddof": 1, "threshold": 3.0, "source": "task.md", "order": 6}],
 "steps": [{"rule": "r1_parse_numbers", "action": "parse", "rows_before": 92, "rows_affected": 5, "rows_after": 92, "order": 1}],
 "exception_counts": {"missing_cells": 0, "duplicate_rows": 0, "invalid_values": 0, "outliers": 0, "unmatched_joins": 0, "parse_errors": 0, "div_by_zero": 0}}
```

**pandas**
```python
log = {"rows_raw": int(len(df)), "steps": []}
exc = {"missing_cells": int(df.isna().sum().sum()), "duplicate_rows": int(df.duplicated().sum()),
       "invalid_values": 0, "outliers": 0, "unmatched_joins": 0, "parse_errors": 0, "div_by_zero": 0}
def step(rule_id, action, mask_or_n, reason):
    """mask_or_n: 布尔 Series（受影响行）或整数；action: parse|map|drop|impute|flag|skip|keep。
    调用方先完成对 df 的实际修改，再调用 step 记账（账本必须反映真实状态）。"""
    n = int(mask_or_n.sum()) if hasattr(mask_or_n, "sum") and not isinstance(mask_or_n, int) else int(mask_or_n)
    log["steps"].append({"rule": rule_id, "action": action, "reason": reason,
                         "rows_before": int(len(df_before)), "rows_affected": n, "rows_after": int(len(df)), "order": len(log["steps"]) + 1})
    return n
# 顺序严格按 task.md：解析 → 标签映射 → 去重 → 无效 → 缺失 → 异常值(标记) → 关联
from patterns import to_numeric, normalize_labels, group_zscores
df_before = df.copy()
df[VALUE_COL], n_bad = to_numeric(df[VALUE_COL].tolist()); exc["parse_errors"] = n_bad
step("r1_parse_numbers", "parse", n_bad, "千分位/单位后缀/NA 变体 → 数值")
df_before = df.copy()
df[GROUP_COL], lab, _ = normalize_labels(df[GROUP_COL].tolist(), LABEL_MAP); exc["invalid_values"] += lab["unmatched"]
step("r2_map_labels", "map", lab["unmatched"], "标签变体 → 规范标签（映射表来自 SQLite/字典）")
df_before = df.copy(); dup = df.duplicated(); df = df[~dup].copy()
step("r3_dedup", "drop", dup, "标签映射后的完全重复行")
df_before = df.copy(); invalid = df[VALUE_COL] < LO; exc["invalid_values"] += int(invalid.sum()); df.loc[invalid, VALUE_COL] = float("nan")
step("r4_invalid", "set_nan", invalid, "超出字典范围 → 缺失")
df_before = df.copy(); miss = df[VALUE_COL].isna() | df[GROUP_COL].isin([None, "__unmapped__"]); df = df[~miss].copy()
step("r5_missing", "drop", miss, "结果变量/分组缺失")
df_before = df.copy()
z, z_stats, z_flags = group_zscores(df[VALUE_COL].tolist(), df[GROUP_COL].tolist(), ddof=1, threshold=3.0)
df["z_within_group"] = z; df["is_outlier"] = z_flags; exc["outliers"] = int(sum(z_flags))
step("r6_outlier_z", "flag", df["is_outlier"], "组内 |z|>3（ddof=1）只标记")
log["rows_final"] = int(len(df)); log["rule_order"] = RULE_ORDER          # RULE_ORDER 从 task.md 抄录
log["removed_total"] = sum(s["rows_before"] - s["rows_after"] for s in log["steps"])
assert log["rows_raw"] == log["removed_total"] + log["rows_final"], "行数不守恒"
```
**numpy/csv**
```python
mask = np.ones(len(values), dtype=bool); steps = []
def drop(m, rule, reason):
    global values, groups, mask
    before = int(mask.sum()); n = int((mask & m).sum()); mask &= ~m
    steps.append({"rule": rule, "action": "drop", "reason": reason, "rows_before": before, "rows_affected": n, "rows_after": int(mask.sum())})
uniq, idx = np.unique(np.column_stack([values, groups]), axis=0, return_index=True)
dup = np.ones(len(values), bool); dup[np.sort(idx)] = False; drop(dup, "dedup_full_row", "完全重复行")
drop(~np.isfinite(values), "drop_missing_value", "结果变量缺失/无法解析")
values, groups = values[mask], groups[mask]
```

## 4. 描述统计 + 前提检验 + 检验（两套写法共用 ministats）
```python
groups = [g[VALUE_COL].dropna().values for _, g in df.groupby(GROUP_COL)]   # pandas
groups = [values[groups == k] for k in np.unique(groups)]                  # numpy
desc = [ministats.describe(g) for g in groups]
pre = {"normality": [ministats.normality(g) for g in groups],
       "equal_variance": ministats.levene(groups),
       "independence": "assumed: 独立观测（依据 task.md/字典）",
       "sample_size_ok": all(len(g) >= 3 for g in groups)}
normal_all = all(p["normal"] for p in pre["normality"] if p["normal"] is not None)
eq_var = pre["equal_variance"].get("equal_var")
if len(groups) == 2:
    main = ministats.welch_t(*groups)                   # 默认 Welch，对方差不齐稳健
    alt = ministats.mann_whitney(*groups)
    method_note = "两组独立样本；" + ("近似正态" if normal_all else "非正态") + ("，方差不齐→Welch" if eq_var is False else "")
else:
    main = ministats.anova_oneway(groups) if normal_all else ministats.kruskal_wallis(groups)
    alt = ministats.kruskal_wallis(groups) if normal_all else None
```
相关：
```python
r = ministats.pearson(df[X_COL], df[Y_COL]); rho = ministats.spearman(df[X_COL], df[Y_COL])
```
多重比较（事后两两；task.md 指定 Holm 时用 `welch_holm` / `ministats.holm`）：
```python
import itertools
pairs, meta = welch_holm(groups, labels=[str(k) for k in keys])     # Welch t + Holm（推荐默认）
posthoc = [{"pair": p["pair"], "p_raw": p["p_raw"], "p_adj": p["p_adjusted"], "reject_h0": p["reject_h0"], "correction": "Holm"} for p in pairs]
# 非参数版本：Mann-Whitney + BH-FDR
pairs_idx = list(itertools.combinations(range(len(groups)), 2))
raw = [ministats.mann_whitney(groups[i], groups[j])["p_value"] for i, j in pairs_idx]
adj = ministats.bh_fdr(raw)
```

## 5. 派生比率（防除零）
```python
ratio = np.where(df[DEN] != 0, df[NUM] / df[DEN], np.nan)      # numpy
exc["div_by_zero"] = int((df[DEN] == 0).sum())
ratio_pd = df[NUM].div(df[DEN].replace(0, np.nan))                # pandas
```

## 6. 写回中间文件
```python
def dump(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False, indent=2, default=float)
dump({"log": log, "exception_counts": exc}, os.path.join(WORK, "cleaning_log.json"))
df.to_csv(os.path.join(OUT, "cleaned.csv"), index=False, encoding="utf-8")
```
