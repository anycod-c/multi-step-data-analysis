# SUBMISSION — 多步骤数据分析 Skill

## 好任务：解决什么真实问题

科研人员交给 Agent 的通常是一批原始表加一句需求：缺失和重复怎么处理、分组之间有没有差异、画什么图、能否给出一份可用于组会材料的说明。这条链路由导入、字段核对、清洗、统计、作图和报告组成，任何一步口径走偏，后面的数字与图形都会失真。现有 Agent 在这条链路上的典型失败是：规则与实际执行不一致（例如先去重再做标签归一）、过程不可复核（只剩结论与截图）、异常被静默处理、报告数字与结果表不同源。

本作品把这条链路做成一个可被 Agent 调用的 Skill：每一步记录输入、规则、行数前后与产物，汇总数字可回溯到计算代码与数据行，报告中的数字由 `result.json` 回填，异常按类别计数并写明处置。

## 好作品：Skill 怎么用

### 结构

- `SKILL.md`：执行协议。步骤 0 读题与输入指纹 → 步骤 1 立即写出 `status=partial` 的骨架 `result.json`（含 `case.json` 中 `output_contract` 的全部字段）→ 步骤 2 数据剖面 → 步骤 3 按 `task.md` 顺序清洗并记行数账本 → 步骤 4 统计（前提检验 → 方法选择 → 多重比较校正）→ 步骤 4b 图表 → 步骤 5 完整化 `result.json` → 步骤 6 验证并固化 → 步骤 7 报告回填与只读终验。每一步给出目的、输入、必须产物、质量门与失败回退；给出 64 次请求 / 900 秒的预算分配与“最少调用路径”。
- `scripts/make_partial_result.py`：生成骨架结果，保证任何时刻 `/app/output/result.json` 存在且含全部契约字段。
- `scripts/profile_input.py`：CSV 编码/分隔符/表头/列类型/重复、SQLite 表与行数、空表与错误分类；识别千分位与单位后缀。
- `scripts/patterns.py`：经测试的代码模式——数值解析、无表头列按字典命名、SQLite 标签映射与左关联（含未匹配计数）、分组内 z 分数（ddof=1）、Welch + Holm、结值校正的 Kruskal–Wallis。
- `scripts/ministats.py`：无 scipy 时的降级实现（有 scipy 时自动优先）。
- `scripts/verify_result.py`：质量门 S1–S12——契约字段完整性（兼容四种 `output_contract` 形态）、数值类型、输入 sha256 重算、PNG 文件头、报告数字与 `result.json` 同源（sha256）、行数守恒与规则顺序校验（读取 `cleaning_log.json`）、状态诚实性。
- `scripts/render_report.py`：用 `{{path|fmt}}` 占位符从 `result.json` 回填报告，并写出 `report_numbers.json` 供同源校验。
- `references/`：结果契约说明、异常分类与处置表（缺失、重复、无效值、异常值、未匹配关联、空表、列缺失、类型不符、除零、编码错误、数据库失败、权限不足）、统计方法选择表、图表选型表、代码模式。
- `templates/report_template.md`、`docs/USAGE.md`、`examples/`（标注为示例）。

### 调用方式

```bash
S=/skills/weekly-skill; IN=/input; WORK=/app/work; OUT=/app/output
python $S/scripts/make_partial_result.py --case $IN/case.json --out $OUT/result.json --work $WORK --inputs $IN
python $S/scripts/profile_input.py --inputs $IN --out $WORK/profile.json
# 按 SKILL.md 步骤 3–5 写 clean.py / stats.py / make_figures.py（可调用 patterns.py），产出 cleaning_log.json、stats.json、figures/*.png，并组装 result.json
python $S/scripts/verify_result.py --result $OUT/result.json --case $IN/case.json --out-dir $OUT --write
python $S/scripts/render_report.py --template $WORK/report_template.md --result $OUT/result.json --out $OUT/report.md
python $S/scripts/verify_result.py --result $OUT/result.json --case $IN/case.json --out-dir $OUT --report $OUT/report.md
```

### 适用条件与边界

- 适用于 CSV（有/无表头、千分位、单位后缀、多种缺失标记）与 SQLite 数据库、带数据字典与明确规则的表格型科研数据；分析类型覆盖描述统计、分组比较（含前提检验与替代检验）、相关、线性回归与常见图表。
- 复杂 SQL 聚合、配对设计、混合模型等不在脚本覆盖范围内时，由执行 Agent 按 `references/code_patterns.md` 自行编写代码，并仍通过同一验证器。
- 无 scipy 时部分检验为近似实现（结果中标注）；无 matplotlib 时不出图，`figures` 中写明原因。
- 本 Skill 不含任何数据集专属答案、数值或预制输出。

## 好效果：对照与结果

对照方式：按题面描述构造 3 个镜像案例（UCI Concrete 1030 行 + SQLite 实验室表；UCI Iris bezdek 150 行 + SQLite 标签映射表；UCI Wine 178 行无表头快照 + SQLite 类别表），各自注入缺失、重复、无效值、类型混淆与标签变体，并由独立参考实现生成金标准。每个运行由一个独立的、未参与 Skill 构建的 Agent 在单个案例上执行，预算 40 次工具调用 / 25 分钟；“基础 Agent”不给 Skill，“Skill Agent”只额外获得 Skill 目录。评分使用按题面五维度自拟的 16 项代理 rubric：数值、行数账本、契约字段、文件、输入哈希与报告同源性由脚本自动核对，其余由主进程判读。

两轮迭代共 22 次独立运行（基线 3 次，Skill 19 次）。最终版本（本提交）的结果：

| 案例 | 契约字段 | 数值与金标准一致 | 清洗行数账本一致 | 报告数字与 result.json 同源 | 验证器终检 |
|---|---|---|---|---|---|
| Concrete | 17/17 | 16/16 | 1040 → 987，各规则计数一致 | 16/16 | FAIL=0 |
| Iris | 17/17 | 32/32 | 155 → 140，各规则计数一致 | 32/32 | FAIL=0 |
| Wine | 17/17 | 26/26 | 184 → 168，各规则计数一致 | 24/25 | FAIL=0 |

与基础 Agent 的差异：基础 Agent 在三个案例上的数值与契约字段同样完整（16/16、32/32、26/26），但报告结构与证据链依赖其自身发挥——三个基线报告中一份缺少方法与局限段落；第一轮协议版本在 Iris 案例上出现“先去重后归一标签”的顺序错误（行数 143 vs 140），促成第二轮把“规则顺序与行数守恒”做成验证器硬门，此后 10 次 Skill Agent 运行未再出现。效率方面，本地测试中 Skill Agent 的工具调用为 31–39 次，高于基础 Agent 的 14–23 次，主要用于读取协议、运行验证器和按质量门修补；本作品在本地的收益体现在过程可复核与异常处置的可核验性，而非调用次数。以上均为本地镜像案例上的测量结果，不是平台评分；官方评分以平台固定案例与基础 Agent 对照为准。
