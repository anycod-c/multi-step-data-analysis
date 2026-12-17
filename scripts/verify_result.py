#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""verify_result.py — 质量门脚本：校验 result.json 的结构与证据链（只读；--write 才写 verification.json）。

检查项（PASS/WARN/FAIL）：
  S1 JSON 可解析且为对象
  S2 case_id 存在且与 case.json 一致
  S3 status ∈ {success, partial, failed}
  S4 output_contract 的每个字段都存在（兼容 list[str] / list[dict(name)] / dict / {fields:[...]} 四种形态）；
     success 时必须非空；partial 时为空只能 WARN
  S5 contract 数值字段是 JSON number 而非字符串（字符串数字 → WARN）
  S6 sources 非空，sha256 为 64 位十六进制，且与输入文件重新计算结果一致
  S7 files 中列出的文件存在；figures 的 PNG 存在、非空、文件头为 PNG，元数据接受两套键形态之一
      （A: file/type/shows/x_axis/y_axis；B: name/path/type/x/y/group/note；任一形态齐全即通过，不要求并存）；
      files 中已登记但尚未渲染的 report.md：--write 阶段只 WARN，带 --report 的只读终验才 FAIL
  S8 报告：无未解析 {{...}}；report_numbers.json 的每个值与 result.json 当前值一致且出现在报告中
  S9 uncertainty / change_records 为列表；partial/failed 时 uncertainty 非空
  S10 environment.started_at、files、verification 等可核验字段存在（缺失 → WARN）
  S11 清洗账本硬门（读取 cleaning_log.json）：
      a. rule_order 存在（= task.md 规则顺序，含解析/标签映射步骤）
      b. 每条规则都有 step 记录（被跳过也要记 action=skip, rows_affected=0）
      c. step 顺序 = rule_order 顺序（乱序 → FAIL）
      d. 每步有 rows_before/rows_after，链式一致：steps[i].rows_after == steps[i+1].rows_before，首尾接 rows_raw/rows_final
      e. 守恒：rows_raw == Σ(drop 步骤的 rows_before-rows_after) + rows_final
      f. cleaned.csv 行数 == rows_final（存在时）
  S12 z 分数规则必须写明 ddof=1（规则或统计条目提到 z 分数却未标 ddof → FAIL）
用法：
  python verify_result.py --result output/result.json --case input/case.json [--allow-partial] \
       [--out-dir output] [--report output/report.md] [--cleaning-log output/cleaning_log.json] \
       [--rule-order "r1,r2,r3"] [--write]
退出码：0 无 FAIL；1 有 FAIL。渲染报告后的最终校验**不要**加 --write。
"""
import argparse, csv, datetime, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import find_contract, get_path, sha256_file
from render_report import fmt_value

Z_RULE_RE = re.compile(r"(?i)(\bz[\s_\-]?score|z[\s_\-]*分数|standardized|zscore)")
DROP_ACTIONS = {"drop", "remove", "delete", "filter"}


def is_empty(v):
    return v is None or v == "" or v == [] or v == {}


def count_csv_rows(path):
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            n = sum(1 for _ in csv.reader(f))
        return max(0, n - 1), None
    except Exception as e:  # 编码/权限等
        return None, "%s: %s" % (type(e).__name__, e)


def check_cleaning_log(add, log, result, out_dir, rule_order_override, strict=True):
    """S11：规则顺序 + 行数账本 + 守恒。log 为 None 时尝试 result.cleaning。
    strict=False（骨架阶段 --allow-partial）：账本缺失/为空只 WARN；一旦提供了账本，顺序/守恒错误仍然 FAIL。"""
    missing_level = "FAIL" if strict else "WARN"
    if not isinstance(log, dict):
        log = result.get("cleaning") if isinstance(result.get("cleaning"), dict) else None
    if not log or not (log.get("steps") or (log.get("log") or {}).get("steps")):
        add(missing_level, "S11", "未找到 cleaning_log.json（或账本 steps 为空）：清洗完成后必须提供 rule_order 与每步 rows_before/rows_after")
        return
    steps = log.get("steps") or []
    rules = log.get("rules") or []
    order = rule_order_override or log.get("rule_order") or []
    if isinstance(order, str):
        order = [s.strip() for s in order.split(",") if s.strip()]
    rows_raw, rows_final = log.get("rows_raw"), log.get("rows_final")
    if isinstance(log.get("log"), dict):  # 兼容 V2 的 {"log": {...}} 形态
        inner = log["log"]
        steps = inner.get("steps") or steps
        rows_raw = inner.get("rows_raw", rows_raw)
        rows_final = inner.get("rows_final", rows_final)
    # a. rule_order
    if not isinstance(order, list) or not order:
        add("FAIL", "S11", "cleaning_log.rule_order 缺失：必须按 task.md 顺序列出全部规则（含数值解析/标签映射）")
    else:
        add("PASS", "S11", "rule_order 已记录（%d 条，含解析/映射步骤）: %s" % (len(order), ", ".join(map(str, order))))
    if not steps:
        add("FAIL", "S11", "cleaning_log.steps 为空：每条规则都必须有 rows_before/rows_after 记录（跳过的记 action=skip）")
        return
    # b. 每条规则都有 step
    seen = [s.get("rule") for s in steps if isinstance(s, dict)]
    missing_steps = [r for r in order if r not in seen]
    if missing_steps:
        add("FAIL", "S11", "以下规则没有执行记录（必须按 task.md 执行或记 action=skip 并说明）: %s" % missing_steps)
    else:
        add("PASS", "S11", "rule_order 中 %d 条规则均有 step 记录" % len(order))
    # c. 顺序
    if order:
        pos = {r: i for i, r in enumerate(order)}
        seq = [pos[s["rule"]] for s in steps if s.get("rule") in pos]
        if seq != sorted(seq):
            add("FAIL", "S11", "step 执行顺序与 rule_order 不一致: 实际 %s" % [s.get("rule") for s in steps])
        else:
            add("PASS", "S11", "step 顺序与 rule_order 一致")
    # d. 链式行数
    bad = []
    for i, s in enumerate(steps):
        if not isinstance(s.get("rows_before"), int) or not isinstance(s.get("rows_after"), int):
            bad.append(s.get("rule"))
            continue
        if s["rows_after"] > s["rows_before"] and not str(s.get("action", "")).lower().startswith(("keep", "add", "impute", "parse", "map")):
            bad.append(s.get("rule"))
    if bad:
        add("FAIL", "S11", "以下 step 缺少整数 rows_before/rows_after 或行数异常增加: %s" % bad)
    else:
        chain_ok = (steps[0].get("rows_before") == rows_raw) and (steps[-1].get("rows_after") == rows_final)
        for a, b in zip(steps, steps[1:]):
            if a.get("rows_after") != b.get("rows_before"):
                chain_ok = False
                break
        if chain_ok:
            add("PASS", "S11", "行数链一致: %s" % " → ".join("%s(%d→%d)" % (s.get("rule"), s["rows_before"], s["rows_after"]) for s in steps))
        else:
            add("FAIL", "S11", "行数链断裂或首尾不接 rows_raw=%s / rows_final=%s: %s" % (rows_raw, rows_final, [(s.get("rule"), s.get("rows_before"), s.get("rows_after")) for s in steps]))
    # e. 守恒
    removed = sum(max(0, s["rows_before"] - s["rows_after"]) for s in steps if isinstance(s.get("rows_before"), int))
    if isinstance(rows_raw, int) and isinstance(rows_final, int) and rows_raw == removed + rows_final:
        add("PASS", "S11", "行数守恒: %d = 删除 %d + 保留 %d" % (rows_raw, removed, rows_final))
    else:
        add("FAIL", "S11", "行数不守恒: rows_raw=%s, 删除=%d, rows_final=%s" % (rows_raw, removed, rows_final))
    rb = (result.get("cleaning") or {}).get("row_balance") if isinstance(result.get("cleaning"), dict) else None
    if isinstance(rb, dict) and rb:
        tot = rb.get("rows_removed_total", rb.get("rows_removed"))
        if isinstance(rb.get("rows_raw"), int) and isinstance(rb.get("rows_final"), int) and tot is not None:
            if rb["rows_raw"] != tot + rb["rows_final"]:
                add("FAIL", "S11", "result.cleaning.row_balance 不守恒: %s" % rb)
            elif rb["rows_raw"] != rows_raw or rb["rows_final"] != rows_final:
                add("FAIL", "S11", "result.cleaning.row_balance 与 cleaning_log 不一致: %s vs raw=%s final=%s" % (rb, rows_raw, rows_final))
    # f. cleaned.csv 行数
    files = result.get("files") or {}
    rel = files.get("cleaned") or files.get("cleaned_csv")
    if rel:
        p = rel if os.path.isabs(rel) else os.path.join(out_dir, rel)
        n, err = count_csv_rows(p)
        if err:
            add("WARN", "S11", "无法读取 cleaned.csv 核对行数: %s" % err)
        elif isinstance(rows_final, int) and n != rows_final:
            add("FAIL", "S11", "cleaned.csv 数据行数 %d ≠ cleaning_log.rows_final %d" % (n, rows_final))
        else:
            add("PASS", "S11", "cleaned.csv 行数 %d 与账本一致" % n)
    # 解析/映射步骤若在 rule_order 中，必须是 step（已在 b 检查）；额外提示它们应记 rows_before/after
    # S12 z 分数 ddof
    z_rules = [r for r in rules if isinstance(r, dict) and Z_RULE_RE.search(json.dumps(r, ensure_ascii=False))]
    z_stats = [s for s in (result.get("statistics") or []) if isinstance(s, dict) and Z_RULE_RE.search(json.dumps({k: v for k, v in s.items() if k != "justification"}, ensure_ascii=False))]
    for r in z_rules:
        if r.get("ddof") != 1 and r.get("sd_ddof") != 1:
            add("FAIL", "S12", "z 分数规则 %s 未写明 ddof=1（样本标准差），结果不可复算" % r.get("id"))
    if z_rules and all(r.get("ddof") == 1 or r.get("sd_ddof") == 1 for r in z_rules):
        add("PASS", "S12", "z 分数规则已指定 ddof=1")
    for s in z_stats:
        if s.get("ddof") != 1:
            add("WARN", "S12", "统计条目 %s 涉及 z 分数但未标 ddof=1" % s.get("question"))
    if not z_rules and not z_stats:
        add("PASS", "S12", "无 z 分数规则，跳过 ddof 检查")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True)
    ap.add_argument("--case", default=None)
    ap.add_argument("--allow-partial", action="store_true")
    ap.add_argument("--out-dir", default=None, help="result 所在目录，用于解析相对文件路径")
    ap.add_argument("--report", default=None)
    ap.add_argument("--numbers", default=None)
    ap.add_argument("--cleaning-log", default=None, help="默认取 <out-dir>/cleaning_log.json 或 result.files.cleaning")
    ap.add_argument("--rule-order", default=None, help='逗号分隔的 task.md 规则顺序，覆盖 cleaning_log.rule_order')
    ap.add_argument("--write", action="store_true", help="把校验摘要写到 <out-dir>/verification.json（报告渲染后不要用）")
    a = ap.parse_args()

    checks = []
    def add(level, code, msg):
        checks.append({"level": level, "code": code, "message": msg})
        print("[%s] %s: %s" % (level, code, msg))

    if not os.path.isfile(a.result):
        add("FAIL", "S1", "result.json 不存在: %s" % a.result)
        return finish(checks, a)
    try:
        with open(a.result, "r", encoding="utf-8-sig") as f:
            result = json.load(f)
        if not isinstance(result, dict):
            raise ValueError("顶层不是 JSON 对象")
        add("PASS", "S1", "result.json 可解析，顶层为对象，共 %d 个顶层键" % len(result))
    except Exception as e:
        add("FAIL", "S1", "result.json 无法解析: %s" % e)
        return finish(checks, a)

    out_dir = a.out_dir or os.path.dirname(os.path.abspath(a.result))

    # S2 case_id + contract 解析
    case, names, shape = None, [], None
    if a.case and os.path.isfile(a.case):
        try:
            with open(a.case, "r", encoding="utf-8-sig") as f:
                case = json.load(f)
            names, key, raw = find_contract(case)
            if isinstance(raw, dict) and "fields" in raw:
                shape = "{fields:[...]}"
            elif isinstance(raw, dict):
                shape = "dict"
            elif isinstance(raw, list):
                shape = "list[dict]" if raw and isinstance(raw[0], dict) else "list[str]"
        except Exception as e:
            add("WARN", "S2", "case.json 无法解析: %s" % e)
    cid = result.get("case_id")
    if cid in (None, "", "unknown"):
        add("WARN", "S2", "case_id 缺失或为 unknown")
    elif case is not None and str(case.get("case_id", case.get("id"))) != str(cid):
        add("FAIL", "S2", "case_id=%r 与 case.json 的 %r 不一致" % (cid, case.get("case_id", case.get("id"))))
    else:
        add("PASS", "S2", "case_id=%s" % cid)

    status = result.get("status")
    add("PASS" if status in ("success", "partial", "failed") else "FAIL", "S3", "status=%r" % status)

    # S4 contract
    if not names:
        names = result.get("output_contract_fields") or []
        if names:
            add("WARN", "S4", "未提供可解析的 case.json contract，使用 result.output_contract_fields（%d 个）" % len(names))
    if not names:
        add("WARN", "S4", "无法确定 output_contract 字段列表，跳过字段检查")
    missing_fields, empty_fields = [], []
    for n in names:
        v, ok = get_path(result, n)
        if not ok:
            missing_fields.append(n)
        elif is_empty(v):
            empty_fields.append(n)
        elif isinstance(v, str) and re.fullmatch(r"\s*-?\d+(\.\d+)?([eE][-+]?\d+)?\s*", v):
            add("WARN", "S5", "contract 字段 %s 是数字字符串，应为 JSON number: %r" % (n, v))
    if names:
        for n in missing_fields:
            add("FAIL", "S4", "contract 字段缺失: %s" % n)
        if not missing_fields:
            add("PASS", "S4", "contract 解析为 %s，%d 个字段全部存在" % (shape, len(names)))
        for n in empty_fields:
            if status == "success" and not a.allow_partial:
                add("FAIL", "S4", "status=success 但 contract 字段为空: %s（应降级为 partial 或补齐）" % n)
            else:
                add("WARN", "S4", "contract 字段为空（允许 partial）: %s" % n)

    # S6 sources
    sources = result.get("sources")
    if not isinstance(sources, list) or not sources:
        add("FAIL", "S6", "sources 缺失或为空")
    else:
        bad, checked = 0, 0
        for s in sources:
            if not isinstance(s, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(s.get("sha256", ""))):
                bad += 1
                add("FAIL", "S6", "source 缺少合法 sha256: %s" % s)
                continue
            p = s.get("path")
            if p and os.path.isfile(p):
                try:
                    checked += 1
                    if sha256_file(p)[0] != s["sha256"]:
                        bad += 1
                        add("FAIL", "S6", "sha256 与当前文件不一致: %s" % p)
                except Exception as e:
                    add("WARN", "S6", "无法重新计算 sha256 (%s): %s" % (p, e))
        if bad == 0:
            add("PASS", "S6", "sources %d 个，sha256 格式合法%s" % (len(sources), "，%d 个文件指纹重算一致" % checked if checked else ""))

    # S7 files & figures
    files = result.get("files") or {}
    if not isinstance(files, dict):
        add("WARN", "S7", "files 不是对象")
        files = {}
    def resolve(p):
        return p if os.path.isabs(p) else os.path.join(out_dir, p)
    missing_files, pending_report = [], []
    for k, p in files.items():
        if not isinstance(p, str) or os.path.exists(resolve(p)):
            continue
        if k == "report" or os.path.basename(p.replace("\\", "/")) == "report.md":
            pending_report.append(p)  # 渲染前登记 report.md 属正常顺序：--write 阶段 WARN，--report 终验 FAIL
        else:
            missing_files.append(p)
    for m in missing_files:
        add("FAIL", "S7", "files 声明的文件不存在: %s" % m)
    for m in pending_report:
        add("FAIL" if a.report else "WARN", "S7", "files 声明的报告尚未生成: %s%s" % (
            m, "（--report 终验要求报告存在，请先渲染）" if a.report else "（渲染前属正常，步骤 7 渲染后用 --report 终验）"))
    figs = result.get("figures")
    if not isinstance(figs, list):
        add("WARN", "S7", "figures 不是列表")
        figs = []
    # 两套键形态任一齐全即可：A（figures.json 写法）/ B（output_contract 的 figures 字段写法）
    FIG_FORMS = (("file/shows/x_axis/y_axis", ("file", "type", "shows", "x_axis", "y_axis")),
                 ("name/path/type/x/y", ("path", "type", "x", "y")))

    def fig_form(fg):
        """返回 (是否齐全, 最接近形态的名称, 该形态缺失键)。"""
        best = None
        for label, keys in FIG_FORMS:
            lack = [k for k in keys if not fg.get(k)]
            if not lack:
                return True, label, []
            if best is None or len(lack) < len(best[2]):
                best = (label, keys, lack)
        return False, best[0], best[2]

    n_ok = 0
    for fg in figs:
        if not isinstance(fg, dict):
            continue
        p = fg.get("file") or fg.get("path")
        if not p:
            if fg.get("not_produced"):
                add("WARN", "S7", "图表未生成（已声明）: %s" % fg.get("not_produced"))
            continue
        fp = resolve(p)
        if not os.path.isfile(fp) or os.path.getsize(fp) == 0:
            add("FAIL", "S7", "图文件缺失或为空: %s" % p)
            continue
        with open(fp, "rb") as f:
            head = f.read(8)
        if head[:8] != b"\x89PNG\r\n\x1a\n":
            add("FAIL", "S7", "不是有效 PNG: %s" % p)
            continue
        complete, label, lack = fig_form(fg)
        if not complete:
            add("WARN", "S7", "图 %s 元数据不齐全：按 %s 形态缺 %s（两套键形态任一齐全即可，不必并存）" % (p, label, lack))
        n_ok += 1
    level = "FAIL" if missing_files else ("WARN" if pending_report else "PASS")
    add(level, "S7", "files=%d figures_ok=%d/%d%s" % (len(files), n_ok, len(figs), ("，report.md 待渲染 %s" % pending_report[0]) if pending_report else ""))

    # S8 report
    rep = a.report
    if rep and os.path.isfile(rep):
        with open(rep, "r", encoding="utf-8-sig") as f:
            rtext = f.read()
        unresolved = re.findall(r"\{\{[^}]*\}\}", rtext)
        if unresolved:
            add("FAIL", "S8", "报告含未解析占位符 %d 个，如 %s" % (len(unresolved), unresolved[0]))
        else:
            add("PASS", "S8", "报告无未解析占位符")
        nums_path = a.numbers or os.path.join(os.path.dirname(os.path.abspath(rep)), "report_numbers.json")
        if os.path.isfile(nums_path):
            with open(nums_path, "r", encoding="utf-8-sig") as f:
                nums = json.load(f)
            stale, absent = [], []
            for k, ent in nums.get("fields", {}).items():
                v, ok = get_path(result, k)
                if not ok or fmt_value(v, ent.get("spec")) != ent.get("text"):
                    stale.append(k)
                elif str(ent.get("text", "")).split("\n")[0][:40] not in rtext:
                    absent.append(k)
            if stale:
                add("FAIL", "S8", "报告数字与 result.json 不同源（值已变化）: %s" % stale[:5])
            elif absent:
                add("WARN", "S8", "以下字段值未在报告中找到（可能被截断或手工改动）: %s" % absent[:5])
            else:
                add("PASS", "S8", "报告中 %d 个回填字段与 result.json 同源" % len(nums.get("fields", {})))
            if nums.get("result_sha256"):
                import hashlib
                cur = hashlib.sha256(open(a.result, "rb").read()).hexdigest()
                add("PASS" if cur == nums["result_sha256"] else "FAIL", "S8", "result.json 指纹与渲染时%s" % ("一致" if cur == nums["result_sha256"] else "不同（渲染后改过 result.json，请重新渲染）"))
        else:
            add("WARN", "S8", "未找到 report_numbers.json，无法核对数字同源")
    elif rep:
        add("FAIL", "S8", "--report 指定的报告不存在（只读终验要求已渲染）: %s" % rep)  # 报告未渲染时 S7 对 files.report 只 WARN
    else:
        add("WARN" if status != "failed" else "PASS", "S8", "未提供报告（渲染前的 --write 阶段属正常）")

    # S9
    for key in ("uncertainty", "change_records"):
        v = result.get(key)
        if not isinstance(v, list):
            add("FAIL", "S9", "%s 不是列表" % key)
        elif status in ("partial", "failed") and key == "uncertainty" and not v:
            add("FAIL", "S9", "status=%s 但 uncertainty 为空：部分结果必须说明边界" % status)
        else:
            add("PASS", "S9", "%s: %d 条" % (key, len(v)))

    # S10
    env = result.get("environment") or {}
    add("PASS" if env.get("started_at") else "WARN", "S10", "environment.started_at=%s" % env.get("started_at"))

    # S11/S12 cleaning log
    if status == "failed":
        add("PASS", "S11", "status=failed，跳过清洗账本检查")
    else:
        lp = a.cleaning_log
        if not lp:
            rel = files.get("cleaning_log")
            lp = resolve(rel) if rel else os.path.join(out_dir, "cleaning_log.json")
        log = None
        if os.path.isfile(lp):
            try:
                with open(lp, "r", encoding="utf-8-sig") as f:
                    log = json.load(f)
            except Exception as e:
                add("FAIL", "S11", "cleaning_log.json 无法解析: %s" % e)
        check_cleaning_log(add, log, result, out_dir, a.rule_order, strict=not a.allow_partial)
    return finish(checks, a)


def finish(checks, a):
    n_fail = sum(1 for c in checks if c["level"] == "FAIL")
    n_warn = sum(1 for c in checks if c["level"] == "WARN")
    print("[verify_result] FAIL=%d WARN=%d PASS=%d" % (n_fail, n_warn, len(checks) - n_fail - n_warn))
    if a.write and a.out_dir:
        os.makedirs(a.out_dir, exist_ok=True)
        with open(os.path.join(a.out_dir, "verification.json"), "w", encoding="utf-8") as f:
            json.dump({"fail": n_fail, "warn": n_warn, "checked_at": datetime.datetime.now().isoformat(timespec="seconds"), "checks": checks}, f, ensure_ascii=False, indent=2)
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
