# 用法、边界与自查（USAGE，V4）

## 1. 适用场景
- 输入：`/input/case.json` + `/input/task.md` + 表格数据（CSV/TSV 含无表头 CSV、SQLite `.db`）+ 可选数据字典（`.md`）。
- 任务：导入与字段对齐 → 清洗（解析/标签映射/缺失/重复/无效/异常值/未匹配关联，按 task.md 顺序）→ 描述统计与推断（前提检验、Welch+Holm / KW）→ 选图作图（PNG）→ 报告与 `result.json`。
- 不适用：图像/文本/序列等非表格数据；因果推断或预测建模（只能描述并声明）；非 SQLite 数据库（记录 `database_error`）。

## 2. 调用方式（执行 Agent 视角，最少调用路径见 SKILL.md §0）
```
SKILL=<本目录>; IN=/input; WORK=/app/work; OUT=/app/output
python $SKILL/scripts/make_partial_result.py --case $IN/case.json --out $OUT/result.json --work $WORK --inputs $IN   # 步骤 1
python $SKILL/scripts/profile_input.py --inputs $IN --out $WORK/profile.json                                    # 步骤 2
# 步骤 3–5：执行 Agent 写 clean.py / stats.py / make_figures.py / assemble_result.py（import patterns、ministats）
python $SKILL/scripts/verify_result.py --result $OUT/result.json --case $IN/case.json --out-dir $OUT --write       # 步骤 6：验证 + 修复到无 FAIL
#   → 把 verification 摘要写回 result.json，登记 files.report（渲染前最后一次修改）
python $SKILL/scripts/render_report.py --template $WORK/report_template.md --result $OUT/result.json --out $OUT/report.md   # 步骤 7
python $SKILL/scripts/verify_result.py --result $OUT/result.json --case $IN/case.json --out-dir $OUT --report $OUT/report.md  # 只读最终校验
```
脚本只依赖 Python 标准库（numpy/scipy/pandas/matplotlib 可选），路径用 `os.path`，UTF-8。

## 3. 脚本一览
| 脚本 | 作用 | 依赖 | 退出码 |
|---|---|---|---|
| `make_partial_result.py` | 生成/补齐 status=partial 骨架（幂等）；contract 四形态解析；sha256 写入 sources | 标准库 | 0 |
| `profile_input.py` | 探测编码/分隔符/表头/列类型/缺失/重复/SQLite 表；错误分类 | 标准库 | 0 有可读数据；2 无 |
| `patterns.py` | 经过测试的代码模式 P1–P7：数值解析、无表头命名、标签映射、SQLite 左关联、分组 z（ddof=1）、Welch+Holm、结值校正 KW | 标准库 + ministats | — |
| `ministats.py` | describe、Welch t、Mann-Whitney、ANOVA、KW（结值校正）、Pearson/Spearman、正态性、Levene、BH-FDR/Bonferroni/Holm、IQR/z 异常值、CI；有 scipy 自动优先 | numpy 可选 | — |
| `common.py` | contract 解析、路径读写、sha256 | 标准库 | — |
| `render_report.py` | `{{path|fmt}}` / `|list` / `|table` 回填；写 report_numbers.json（含 result_sha256） | 标准库 | 0 无缺失；2 有槽位无字段；1 未解析占位符 |
| `verify_result.py` | 质量门 S1–S12（含 S11 规则顺序/行数链/守恒、S12 z ddof） | 标准库 | 0 无 FAIL；1 有 FAIL |

## 4. 环境依赖与降级
| 组件 | 有 | 无 |
|---|---|---|
| pandas | 向量化读写与清洗 | `csv` + numpy 片段 + `patterns` |
| scipy | 精确分布函数（Welch、KW 等） | `ministats` 近似（t/F 经不完全贝塔，精度 ~1e-10；KW 卡方近似 + 结值校正），结果标 `approximate=true` |
| matplotlib | PNG 图 | `figures[].not_produced`，用表格替代 |
| numpy | 数值计算 | ministats 的纯 Python 分支 |
| sqlite3 | 读 `.db` | 记录 `database_error`，寻找 CSV 副本 |

## 5. 输出结构（`$OUT`）
```
result.json            # 唯一事实源（case_id、全部 contract 字段、status、sources、cleaning{rules,steps,rule_order,row_balance,exception_counts}、statistics、group_stats、pairwise、figures、uncertainty、change_records、verification）
report.md              # 由模板回填，数字与 result.json 同源
report_numbers.json    # 回填字段表 + result_sha256，供验证
verification.json      # verify_result.py --write 的摘要（渲染前生成）
cleaned.csv            # 清洗后数据（UTF-8）
cleaning_log.json      # rule_order / rules / steps(rows_before→rows_after) / exception_counts（先写 $WORK，再复制到 $OUT；S11 读 $OUT 副本）
stats.json / figures.json / profile.json   # 中间结果：先写 $WORK，再复制到 $OUT，并在 result.files 中声明 $OUT 副本
figures/*.png          # 图表
code/                  # clean.py、stats.py、make_figures.py、assemble_result.py
```
中间结果位置约定（与 SKILL.md 一致）：`cleaning_log.json`、`stats.json`、`figures.json`、`profile.json` 一律先写 `$WORK/<name>.json`，再复制到 `$OUT/<name>.json`；`result.files` 与 `verify_result.py` 引用的都是 `$OUT` 副本。所有 JSON 以 UTF-8（`ensure_ascii=False`）写出。

## 6. 自查清单（提交 result.json 前）
- [ ] `case_id` 与 case.json 一致；`status` 诚实
- [ ] 每个 `output_contract` 字段存在；success 时全部非空
- [ ] `sources` 每个文件有 sha256，与当前文件一致
- [ ] `cleaning_log.rule_order` = task.md 顺序；每条规则有 step；行数链与守恒成立；`cleaned.csv` 行数 = rows_final
- [ ] z 分数规则 `ddof=1`；分组数据用组内 z
- [ ] 每个统计条目有 n、方法、前提检验、p、效应量、校正、依据；两两比较有校正后 p
- [ ] `group_stats` 按 task.md 要求的分组给出；报告模板槽位全部有字段
- [ ] 每张图有轴标签（含量纲）、误差说明、`figures.json` 记录
- [ ] 报告无 `{{`；数字来自 `render_report.py`；渲染后未再改 result.json
- [ ] 最终 `verify_result.py`（只读）无 FAIL；WARN 已在 `uncertainty` 说明

## 7. 常见故障（≤2 次调用内解决，不要反复试错）
| 现象 | 原因 | 处置 |
|---|---|---|
| S4 报“contract 字段缺失”但字段明明存在 | 字段名含点/路径或 contract 形态特殊 | 看 `contract_fields.json` 的 `fields`；按原样（含点）用 `common.set_path` 写入 |
| S8 FAIL “result.json 指纹不同” | 渲染后改了 result.json | 重新运行 `render_report.py`，再只读校验 |
| render_report 退出码 2 | 模板槽位在 result.json 无字段（如 `pairwise`） | 补字段（无两两比较时写 `[]`）或删除槽位，重新渲染 |
| S11 FAIL “顺序与 rule_order 不一致” | 规则执行顺序与 task.md 不同 | 按 task.md 顺序重排 clean.py；映射/解析也算步骤 |
| S11 FAIL “行数不守恒” | 某步删除未记账或重复计数 | 每步记 rows_before/rows_after；被删行只计一次 |
| S12 FAIL “z 分数未写明 ddof” | 规则缺 `ddof` | 规则加 `"ddof": 1`，用 `patterns.group_zscores` |
| profile 把无表头 CSV 的列识别成 col1.. | 文件无表头 | `patterns.map_headerless_columns` 按字典命名，记录 `headerless_mapping` |
| S7 FAIL “files 声明的文件不存在” 但只有 report.md | 其他产物未复制到 `$OUT`，或 `files` 路径写错 | 把 `$WORK` 中的 cleaning_log/stats/figures/profile 复制到 `$OUT`，路径按相对 `$OUT` 写 |
| S7 WARN “报告尚未生成 report.md” | 渲染前已登记 `files.report`，属正常 | 忽略；步骤 7 渲染后用 `--report` 只读终验，此时缺失才会 FAIL |
| S7 WARN “图 … 元数据不齐全” | `figures[]` 条目两套键形态都不完整 | 补齐 `{file,type,shows,x_axis,y_axis}` 或 `{path,type,x,y}` 任一形态即可 |
| 报告需要的 result 键在模板中无槽位 | task.md 要求的结果键（回归系数、按组均值等）模板未预置 | 照 `{{group_stats|table}}` 写法在模板新增 `{{<键>|table}}`/`{{<键>|list}}`，渲染前完成 |
| 数值列大量“类型不符” | 千分位/单位后缀 | `patterns.parse_number`（P1） |

## 8. 维护信息
- 版本：V4（协议加固 + 经过测试的代码模式库）。相对 V2：contract 四形态解析、骨架含全部字段、步骤 6/7 顺序明确、报告分组统计表槽位、S11/S12 硬门、R5 ddof=1、`patterns.py`。
- 修改规则时同时改 `references/exception_table.md`、`references/code_patterns.md` 与 `scripts/patterns.py`，并重跑 `selftest/run_selftest.py`。
- 不包含任何数据集名称、列名、数值或预制答案；示例目录标注“示例”。
