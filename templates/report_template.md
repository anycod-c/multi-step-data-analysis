# {{case_id}} 数据分析报告

> 状态：{{status}}　｜　生成时间：{{environment.started_at}}　｜　数字来源：`result.json`（经 render_report.py 回填，勿手改）

## 1. 任务与数据
- 任务摘要：（一句话复述 task.md 的核心问题与要求交付的字段）
- 输入文件与指纹：
{{sources|table}}
- 数据剖面：原始行数 {{data_profile.rows_raw}}；列数 {{data_profile.n_columns}}；空表：{{data_profile.empty_table}}；列缺失：{{data_profile.column_missing}}；类型不符列：{{data_profile.type_mismatch}}；无表头列映射：{{data_profile.headerless_mapping}}

## 2. 清洗规则与行数变化（按 task.md 顺序执行）
规则表（顺序 = `rule_order`，解析/标签映射也是规则步骤）：
{{cleaning.rules|table}}

执行账本（每步 rows_before → rows_after）：
{{cleaning.steps|table}}

行数守恒：原始 {{cleaning.row_balance.rows_raw}} = 删除 {{cleaning.row_balance.rows_removed_total}} + 保留 {{cleaning.row_balance.rows_final}}。

异常计数：
{{cleaning.exception_counts|list}}

## 3. 统计方法
### 3.1 方法选择依据
{{statistics|table}}

### 3.2 前提检验结果
（逐条写：正态性检验方法与 p、方差齐性方法与 p、独立性判断依据、样本量是否满足；来源 statistics[].prechecks）

### 3.3 分组统计表（按 task.md 要求的分组；均值±SD、中位数[IQR]、n、标记数）
{{group_stats|table}}

### 3.4 两两比较（Welch t + Holm 校正，若有）
{{pairwise|table}}

## 4. 结果
### 4.1 主要结果（对应 output_contract 字段）
{{contract_summary|list}}

### 4.2 统计结果解读
（对每个问题写 2–4 句：效应方向与大小、CI、校正后 p、是否显著；不要写“证明”）

## 5. 图表
{{figures|table}}

![主图]({{main_figure_file}})

## 6. 局限与不确定性
{{uncertainty|list}}

## 7. 复现说明
- 代码：`code/`（clean.py、stats.py、make_figures.py、assemble_result.py）；清洗后数据：`cleaned.csv`；中间结果：`cleaning_log.json`、`stats.json`、`figures.json`
- 运行顺序：profile_input → make_partial_result → clean → stats → figures → 组装 result.json → verify(--write) 并写回摘要 → render_report → verify（只读）
- 环境：pandas={{environment.pandas}} scipy={{environment.scipy}} matplotlib={{environment.matplotlib}} python={{environment.python}}

## 8. 变更记录
{{change_records|table}}
