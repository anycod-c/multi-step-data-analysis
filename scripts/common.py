# -*- coding: utf-8 -*-
"""common.py — 各脚本共用的纯标准库工具：output_contract 四种形态解析、点路径读写、sha256。

output_contract 兼容以下四种形态（字段名一律原样返回，不改名、不翻译）：
  A. list[str]                 ["n_rows", "group_stats"]
  B. list[dict]                [{"name": "n_rows", "type": "int", ...}] / [{"field": ...}] / [{"key": ...}]
  C. dict                      {"n_rows": "说明", "group_stats": {...}}
  D. {"fields": <A|B|C>}       或 {"fields": [...], "other": ...}
外层键名依次尝试 CONTRACT_KEYS；找不到时返回 []。
"""
import hashlib
import json
import os

CONTRACT_KEYS = ("output_contract", "outputContract", "contract", "outputs", "required_fields")
_NAME_KEYS = ("name", "field", "key", "id", "column", "output_field")


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                b = f.read(chunk)
                if not b:
                    break
                h.update(b)
    except Exception as e:  # 权限不足等
        return None, "%s: %s" % (type(e).__name__, e)
    return h.hexdigest(), None


def _names_from_list(items):
    names = []
    for x in items:
        if isinstance(x, str):
            names.append(x)
        elif isinstance(x, dict):
            nm = None
            for k in _NAME_KEYS:
                if isinstance(x.get(k), str) and x[k].strip():
                    nm = x[k].strip()
                    break
            if nm is None and x:
                nm = next(iter(x)).strip()  # {"n_rows": {...}} 形态
            if nm:
                names.append(nm)
    return names


def contract_names(contract):
    """从 contract 对象（已是 CONTRACT_KEYS 对应的值）解析字段名列表。"""
    if contract is None:
        return []
    if isinstance(contract, dict):
        if "fields" in contract and isinstance(contract["fields"], (list, dict)):
            return contract_names(contract["fields"])
        return [k for k in contract.keys()]
    if isinstance(contract, list):
        return _names_from_list(contract)
    if isinstance(contract, str):
        return [contract]
    return []


def find_contract(case):
    """返回 (字段名列表, contract 所在键, 原始 contract 对象)。"""
    if not isinstance(case, dict):
        return [], None, None
    for k in CONTRACT_KEYS:
        if k in case and case[k] not in (None, "", [], {}):
            return contract_names(case[k]), k, case[k]
    return [], None, None


def get_path(d, dotted):
    cur = d
    for p in str(dotted).split("."):
        p = p.strip()
        if isinstance(cur, list):
            try:
                cur = cur[int(p)]
                continue
            except (ValueError, IndexError):
                return None, False
        if not isinstance(cur, dict) or p not in cur:
            return None, False
        cur = cur[p]
    return cur, True


def set_path(d, dotted, value):
    parts = str(dotted).split(".")
    cur = d
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
        if not isinstance(cur, dict):
            return False
    cur[parts[-1]] = value
    return True


def write_json_atomic(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=float)
    os.replace(tmp, path)
