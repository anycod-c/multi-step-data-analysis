# 异常分类与处置表

原则：**每一种异常都要“识别 → 计数 → 处置 → 记录”**，不得静默。计数写入 `result.json.cleaning.exception_counts`，处置规则写入 `cleaning.rules`，无法处置的写入 `uncertainty`。

| 类别 | 识别方式 | 计数字段 | 默认处置（可被 task.md / 数据字典覆盖） | 严重情况 |
|---|---|---|---|---|
| 缺失值 missing | 单元格为空、`NA/N/A/NaN/null/None/?`，或数值列无法解析为数字 | `missing_cells` | 数值列：n 缺失 <5% 且组内 n≥10 → 中位数填补（记录 `imputed=true`）；否则删除该行并计数；分组列缺失 → 删除行。task.md 若指定方法，以任务为准 | 整列全缺 → 报告 `column_all_missing`，统计跳过该列 |
| 重复记录 duplicate | 全列完全重复 → 直接删；按 task.md 指定主键重复 → 保留首条/均值合并（写明） | `duplicate_rows` | 删除重复，保留第一次出现；若 task.md 要求“合并”，按主键聚合（均值/最新） | 主键重复但数值不一致 → 不删，记录 `key_conflict` 并列入 uncertainty |
| 无效值 invalid | 超出数据字典取值范围、负值出现在“应为正”的列、类别列出现字典外取值、单位不符 | `invalid_values` | 置为缺失后按缺失处理；类别列的字典外取值 → `unknown` 类别或删除 | 超过 20% 无效 → 停止，status=partial |
| 异常值 outlier | 数值列 IQR×1.5（默认）或 z>3（**ddof=1 样本标准差**；分组数据用组内 z，`patterns.group_zscores`；组内 n<2 或 SD=0 不计算）；必须记录方法、阈值、ddof、列 | `outliers` | 默认**标记不删除**（保留 `is_outlier` 列），除非 task.md 明确要求剔除；剔除时单独计数 | 异常值占比 >5% → 在 uncertainty 说明并报告剔除/保留两版结果 |
| 未匹配关联 unmatched_join | 左表键在右表不存在（SQL LEFT JOIN 后右表列全空 / pandas merge indicator=`left_only`） | `unmatched_joins` | 保留左表行，右表列置空并标记；不要用 inner join 静默丢行 | 未匹配 >10% → 报告键集合差异，提示字典或单位问题 |
| 空表 empty_table | CSV 0 行 / SQLite `COUNT(*)=0` | — | 该表标记 `empty_table=true`，相关统计标记 `not_executable` | 任务核心表为空 → status=failed/partial 并说明 |
| 列缺失 column_missing | task.md/字典要求的列不在表头 | `column_missing` | 查找同义列（大小写、空格、单位后缀）并记录映射；找不到 → 跳过依赖该列的规则与统计 | 核心列缺失 → status=partial |
| 类型不符 type_mismatch | 数值列 `numeric_ratio<0.95`、日期列无法解析、布尔列含 0/1/yes/no 混用 | `type_mismatch` | 尝试转换：去千分位逗号、单位换算（按字典）、`pd.to_numeric(errors='coerce')`；转换失败计入 invalid | 转换后大量 NaN → 报告比例 |
| 除零 division_by_zero | 分母为 0 的比率/百分比/归一化 | `div_by_zero` | 结果置 `NaN`（不置 0、不置 inf），计数并在报告说明 | 分母全为 0 → 该派生列标记 `not_computable` |
| 编码错误 encoding_error | `UnicodeDecodeError`、乱码替换符 `�`、BOM 导致首列名异常 | `encoding_errors` | 依次尝试 `utf-8-sig → utf-8 → gbk → latin-1`，记录实际编码；分隔符用 `csv.Sniffer` 或按 `, ; \t |` 试探 | 全部失败 → 用 `errors='replace'` 读入并标记 `lossy_decoding=true`，写入 uncertainty |
| 数据库失败 database_error | `sqlite3.Error`：文件不是数据库、表不存在、SQL 语法错误、锁定 | `database_errors` | 记录错误原文；表不存在 → 列出 `sqlite_master` 中的表名并尝试同义表；锁定 → 重试 1 次；非 SQLite 文件 → 尝试 CSV 副本 | 核心表不可读 → status=partial |
| 权限不足 permission_denied | `PermissionError`、`os.access(path, R_OK)=False`、SQLite `unable to open database file` | `permission_errors` | 记录文件与错误；不重试绕过；寻找同目录可读副本 | 核心输入不可读 → status=failed，写明文件路径 |
| 解析失败 parse_error | 行长度与表头不一致（ragged）、日期格式无法解析、JSON 解析异常 | `parse_errors` | ragged 行删除并计数；日期按多种格式尝试 | 超过 1% → 报告 |
| 空组 / 样本过小 | 分组后某组 n<3 | — | 组间检验跳过该组或合并为 `other`，并记录 | 任一组 n<3 时不做参数检验 |
| 零方差 | 组内 SD=0 或 se²=0 | `zero_variance_groups` | 不计算 t/F（避免除零），只报告描述统计 | — |

## 处置顺序（**task.md 的顺序优先**；下面只是 task.md 未规定时的默认顺序）
0. 结构步骤（同样是规则步骤，必须记入 rule_order/steps）：编码/分隔符修正 → 无表头 CSV 按字典命名（P2）→ 数值解析（千分位/单位后缀/NA 变体，P1）→ 标签映射（P3，映射表来自 SQLite/字典）
1. 重复记录（在标签映射**之后**按映射后的标签判重）
2. 无效值 → 转为缺失
3. 缺失值
4. 未匹配关联（左关联保留行并计数，P4）
5. 异常值（默认只标记；z 分数 ddof=1，分组数据用组内 z，P5）
每一步都记录 `rows_before → rows_after`（解析/映射步骤行数不变、记被改变的单元格数），被删行只计一次；被跳过的规则记 `action=skip`。task.md 明确给出顺序时，**以 task.md 为准**并把该顺序原样写入 `cleaning_log.rule_order`。

## SQL 失败处置片段
```sql
-- 表名含空格/关键字时加引号；先确认表存在
SELECT name FROM sqlite_master WHERE type='table';
PRAGMA table_info("表名");
-- 只读打开，避免写入权限问题：sqlite3.connect("file:...?mode=ro", uri=True)
```
