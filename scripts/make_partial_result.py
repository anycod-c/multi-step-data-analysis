#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""make_partial_result.py — 尽早写出 status=partial 的 result.json 骨架。

只依赖标准库。已存在的 result.json 不会被覆盖：仅补齐缺失的 contract 字段、
sources（sha256）和 change_records，保证幂等。
contract 字段按 common.find_contract 解析（兼容 list[str] / list[dict(name)] / dict / {fields:[...]}），
骨架顶层一定包含**每一个**字段（值为 null），并列出 output_contract_fields 供验证器核对。
编码：所有写出文件（result.json、contract_fields.json）一律 UTF-8（ensure_ascii=False，中文路径/说明原样保留）；
Windows 控制台默认 GBK，脚本启动时把 stdout/stderr 重配置为 UTF-8，避免中文路径/说明在输出中乱码。

用法：
  python make_partial_result.py --case /input/case.json --out /app/output/result.json \
      [--work /app/work] [--inputs /input] [--note "..."] [--fields-from-task "a,b,c"]
"""
import argparse, datetime, glob, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import find_contract, get_path, set_path, load_json, sha256_file, write_json_atomic


def utf8_stdio():
    """Windows 控制台默认代码页（GBK）会把中文路径/说明输出成乱码或抛 UnicodeEncodeError：统一按 UTF-8 输出。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main():
    utf8_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default=None)
    ap.add_argument("--inputs", default=None)
    ap.add_argument("--note", default="骨架由 make_partial_result.py 生成，分析尚未开始")
    ap.add_argument("--fields-from-task", default=None, help="case.json 无 contract 时，用逗号分隔的 task.md 字段名兜底")
    a = ap.parse_args()

    errors, uncertainty = [], []
    case_id, names, contract_key, contract_raw = "unknown", [], None, None
    try:
        case = load_json(a.case)
        case_id = str(case.get("case_id", case.get("id", "unknown")))
        names, contract_key, contract_raw = find_contract(case)
        if names:
            uncertainty.append("contract 形态：%s%s；字段 %d 个已原样抄录为占位 null" % (
                contract_key, "（fields 包装）" if isinstance(contract_raw, dict) and "fields" in contract_raw else "", len(names)))
        else:
            uncertainty.append("case.json 未找到 output_contract 字段列表，需从 task.md 手工抄录")
    except Exception as e:
        errors.append("case.json 读取失败: %s: %s" % (type(e).__name__, e))
        uncertainty.append("case.json 不可用，case_id 置为 unknown，contract 字段需从 task.md 抄录")
    if not names and a.fields_from_task:
        names = [s.strip() for s in a.fields_from_task.split(",") if s.strip()]
        if names:
            uncertainty.append("contract 字段来自 --fields-from-task（task.md 抄录），请核对拼写")

    sources = []
    in_dir = a.inputs or os.path.dirname(os.path.abspath(a.case))
    if os.path.isdir(in_dir):
        for p in sorted(glob.glob(os.path.join(in_dir, "**", "*"), recursive=True)):
            if not os.path.isfile(p):
                continue
            ext = os.path.splitext(p)[1].lower()
            role = "db" if ext in (".db", ".sqlite", ".sqlite3") else ("dictionary" if ext in (".md", ".txt") else ("case" if ext == ".json" else "raw"))
            digest, err = sha256_file(p)
            entry = {"path": p, "role": role, "bytes": os.path.getsize(p) if os.path.exists(p) else None, "sha256": digest, "rows": None}
            if err:
                entry["error"] = err
                uncertainty.append("无法计算输入指纹: %s (%s)" % (p, err))
            sources.append(entry)
    else:
        uncertainty.append("输入目录不存在: %s" % in_dir)

    now = datetime.datetime.now().isoformat(timespec="seconds")
    result = None
    if os.path.isfile(a.out):
        try:
            result = load_json(a.out)
            if not isinstance(result, dict):
                result = None
        except Exception as e:
            uncertainty.append("已有 result.json 无法解析，已重建: %s" % e)
            result = None
    created = result is None
    if result is None:
        result = {
            "case_id": case_id, "status": "partial", "sources": [], "data_profile": {},
            "cleaning": {"rules": [], "steps": [], "row_balance": {}, "exception_counts": {}},
            "statistics": [], "figures": [], "uncertainty": [], "change_records": [],
            "environment": {"started_at": now, "python": sys.version.split()[0]},
            "files": {}, "verification": {},
        }
    result.setdefault("case_id", case_id)
    if not result.get("case_id") or result["case_id"] == "unknown":
        result["case_id"] = case_id
    result.setdefault("status", "partial")
    result.setdefault("sources", [])
    result.setdefault("uncertainty", [])
    if not result["uncertainty"]:
        result["uncertainty"].append("骨架阶段：清洗、统计、图表与报告尚未完成；contract 字段为占位 null")
    result.setdefault("change_records", [])
    result.setdefault("environment", {}).setdefault("started_at", now)
    result.setdefault("files", {})

    have = {s.get("path") for s in result["sources"] if isinstance(s, dict)}
    result["sources"].extend([s for s in sources if s["path"] not in have])

    # 补齐 contract 字段（顶层键；含点视为嵌套路径）
    filled = []
    for name in names:
        val, ok = get_path(result, name)
        if not ok:
            set_path(result, name, None)
            filled.append(name)
    if names:
        existing = result.get("output_contract_fields")
        result["output_contract_fields"] = sorted(set(existing or []) | set(names)) if isinstance(existing, list) else list(names)

    for u in uncertainty:
        if u not in result["uncertainty"]:
            result["uncertainty"].append(u)
    if filled or created:
        result["change_records"].append({"time": now, "step": "skeleton", "action": "make_partial_result",
                                         "detail": a.note, "fields_added": filled})

    write_json_atomic(a.out, result)

    work = a.work or os.path.join(os.path.dirname(os.path.abspath(a.out)), "..", "work")
    try:
        os.makedirs(work, exist_ok=True)
        with open(os.path.join(work, "contract_fields.json"), "w", encoding="utf-8") as f:
            json.dump({"case_id": case_id, "fields": names, "contract_key": contract_key}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        errors.append("写入 contract_fields.json 失败: %s" % e)

    print("[make_partial_result] written (utf-8):", a.out)
    print("[make_partial_result] case_id=%s contract_fields=%d added=%d sources=%d" % (case_id, len(names), len(filled), len(result["sources"])))
    missing = [n for n in names if get_path(result, n)[1] is False]
    for e in errors:
        print("[make_partial_result][ERROR]", e, file=sys.stderr)
    return 0 if (names and not missing) or result.get("output_contract_fields") else 0


if __name__ == "__main__":
    sys.exit(main())
