#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""render_report.py — 用 result.json 的值替换报告模板中的 {{path.to.field}} 占位符（数字同源）。

占位符语法：{{a.b.c}} 或带格式 {{a.b.c|.3f}}；{{a.b.c|list}} 把列表/字典渲染为 Markdown 列表；
{{a.b.c|table}} 把 list[dict] 渲染为 Markdown 表格（分组统计表槽位用这个）。
模板中字段缺失时渲染为“（本节无数据：<path>）”并打印 WARN、退出码 2（不会整段崩溃）；--strict 时缺失即退出码 1。
同时写出 report_numbers.json（key → 渲染文本 + result_sha256），供 verify_result.py 核对同源性。
只依赖标准库。渲染后不要再修改 result.json；若必须修改，重新渲染。

用法：
  python render_report.py --template work/report_template.md --result output/result.json --out output/report.md [--strict]
"""
import argparse, datetime, hashlib, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import get_path

PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_\-\.\[\]]+)\s*(?:\|([a-zA-Z0-9\.\-]+))?\s*\}\}")


def fmt_value(v, spec):
    if v is None:
        return "未提供"
    if spec == "list":
        if isinstance(v, list):
            return "\n".join("- %s" % (json.dumps(x, ensure_ascii=False) if isinstance(x, (dict, list)) else x) for x in v) or "- （无）"
        if isinstance(v, dict):
            return "\n".join("- **%s**：%s" % (k, json.dumps(x, ensure_ascii=False) if isinstance(x, (dict, list)) else x) for k, x in v.items()) or "- （无）"
        return str(v)
    if spec == "table":
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            keys = []
            for x in v:
                for k in x:
                    if k not in keys:
                        keys.append(k)
            def cell(x, maxlen=120):
                if isinstance(x, float):
                    return "%.6g" % x
                if isinstance(x, (dict, list)):
                    x = json.dumps(x, ensure_ascii=False)
                s = str(x)
                return s if len(s) <= maxlen else s[:maxlen - 1] + "…"
            lines = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
            for x in v:
                lines.append("| " + " | ".join(cell(x.get(k, "")) for k in keys) + " |")
            return "\n".join(lines)
        if isinstance(v, dict) and v and all(isinstance(x, dict) for x in v.values()):
            return fmt_value([dict(group=k, **x) if isinstance(x, dict) else {"group": k, "value": x} for k, x in v.items()], "table")
        return fmt_value(v, "list")
    if spec:
        try:
            return format(v, spec)
        except (ValueError, TypeError):
            pass
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, float):
        return ("%.6g" % v)
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--numbers", default=None, help="report_numbers.json 路径，默认与 out 同目录")
    ap.add_argument("--strict", action="store_true", help="任一占位符字段缺失即退出码 1（默认退出码 2，仅告警）")
    a = ap.parse_args()

    with open(a.result, "r", encoding="utf-8-sig") as f:
        result = json.load(f)
    with open(a.template, "r", encoding="utf-8-sig") as f:
        text = f.read()

    used, missing = {}, []
    def repl(m):
        path, spec = m.group(1), m.group(2)
        v, ok = get_path(result, path)
        if not ok:
            missing.append(path)
            return "（本节无数据：%s）" % path
        s = fmt_value(v, spec)
        used[path] = {"text": s, "spec": spec}
        return s
    rendered = PLACEHOLDER_RE.sub(repl, text)

    digest = hashlib.sha256(open(a.result, "rb").read()).hexdigest()
    footer = "\n\n---\n_数字来源：`%s`（sha256 `%s`），由 render_report.py 于 %s 回填；请勿手工修改正文数字。_\n" % (
        os.path.basename(a.result), digest, datetime.datetime.now().isoformat(timespec="seconds"))
    rendered = rendered.rstrip() + footer

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(rendered)
    nums_path = a.numbers or os.path.join(os.path.dirname(os.path.abspath(a.out)), "report_numbers.json")
    with open(nums_path, "w", encoding="utf-8") as f:
        json.dump({"result_sha256": digest, "fields": used, "missing": missing}, f, ensure_ascii=False, indent=2)

    leftover = re.findall(r"\{\{[^}]*\}\}", rendered)
    print("[render_report] fields=%d missing=%d unresolved=%d -> %s" % (len(used), len(missing), len(leftover), a.out))
    for p in missing:
        print("[render_report][WARN] missing path (渲染为“本节无数据”，请补 result.json 字段或删除该槽位):", p)
    if leftover:
        return 1
    if missing:
        return 1 if a.strict else 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
