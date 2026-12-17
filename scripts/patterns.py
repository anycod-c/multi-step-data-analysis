# -*- coding: utf-8 -*-
"""patterns.py — 经过测试的代码模式（每个函数都可直接复制到执行 Agent 的 clean.py / stats.py）。

与 references/code_patterns.md 的“经过测试的代码模式”一一对应；selftest/patterns_check.py 把每个函数
与 pandas / scipy 的结果对照到 1e-6。只依赖标准库 + 可选 numpy/scipy（通过 ministats）。

模式索引：
  P1 parse_number / to_numeric         数值解析：千分位、单位后缀（“28 days”）、NA 变体、小数逗号
  P2 detect_headerless / map_headerless_columns   无表头 CSV（col1..colN）按数据字典命名
  P3 normalize_labels                  标签映射（大小写/空格/下划线/变体 → 规范标签），未匹配计数
  P4 sqlite_left_join                  SQLite 映射表与左关联（未匹配计数，不静默丢行）
  P5 group_zscores                     分组内 z 分数（ddof=1，固定写法）
  P6 welch_holm                        两两 Welch t + Holm 校正
  P7 kruskal_wallis_ties               结值校正的 Kruskal–Wallis（有 scipy 用 scipy，无 scipy 标注近似）
"""
import math
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ministats

NA_VARIANTS = {"", "na", "n/a", "n\\a", "nan", "null", "none", "-", "--", "?", "missing", "缺失", "无", "#n/a", "#value!", "inf", "-inf", "+inf"}
_NUM_RE = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")     # 1,234 / 12,345,678.9
_UNIT_RE = re.compile(r"(?i)^\s*([+-]?[0-9][0-9.,\s]*(?:[eE][+-]?\d+)?)\s*([a-z%/°\u4e00-\u9fff][a-z0-9%/°\u4e00-\u9fff \-/]*)?$")


# ---------- P1 数值解析 ----------
def parse_number(s):
    """把单元格解析为 float；无法解析返回 None（不是 0，不抛异常）。
    支持：'1,234.5'（千分位）、'1 234,5'（空格千分位+小数逗号）、'28 days'、'12.5 mg/L'、'45%'、'(3.5)'→-3.5、
    NA 变体（大小写不敏感）。"""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s) if not (isinstance(s, float) and math.isnan(s)) else None
    t = str(s).strip()
    if t.lower() in NA_VARIANTS or t == "":
        return None
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1].strip()
    # 去单位后缀：只保留开头的数值部分
    m = _UNIT_RE.match(t)
    if not m:
        return None
    t = m.group(1).strip()
    if _NUM_RE.match(t):                       # 千分位
        t = t.replace(",", "")
    elif " " in t and "," in t and "." not in t:   # 1 234,5
        t = t.replace(" ", "").replace(",", ".")
    elif "," in t and "." not in t:            # 小数逗号 12,5
        t = t.replace(",", ".")
    else:
        t = t.replace(" ", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def to_numeric(values):
    """整列解析：返回 (float 或 None 的列表, 解析失败计数)。"""
    out, bad = [], 0
    for v in values:
        x = parse_number(v)
        if x is None and v is not None and str(v).strip().lower() not in NA_VARIANTS:
            bad += 1
        out.append(x)
    return out, bad


# ---------- P2 无表头 CSV 按字典命名 ----------
def detect_headerless(header):
    """表头每格都是空串或 col1..colN / c1 / x1 / 纯数字 → 无表头（第一行是数据或占位）。"""
    pat = re.compile(r"(?i)^(col(um)?n?|c|x)?\d+$")
    cells = [str(h).strip() for h in header]
    return bool(cells) and all(c == "" or pat.match(c) for c in cells)


def map_headerless_columns(header, dictionary_names):
    """把 col1..colN 按字典顺序映射为字段名。返回 (mapping{col: name}, problems[str])。
    dictionary_names：数据字典中的有序字段列表（与列数必须一致，否则记录问题并只映射前 min(n) 个）。"""
    mapping, problems = {}, []
    cells = [str(h).strip() for h in header]
    if len(cells) != len(dictionary_names):
        problems.append("column_count_mismatch: csv=%d dictionary=%d" % (len(cells), len(dictionary_names)))
    for i, c in enumerate(cells):
        name = dictionary_names[i] if i < len(dictionary_names) else None
        if name is None:
            problems.append("unmapped_column: %s" % c)
            continue
        mapping[c] = name
    return mapping, problems


# ---------- P3 标签映射 ----------
def _canon(s):
    return re.sub(r"[\s_\-]+", "", str(s)).strip().lower()


def normalize_labels(values, mapping, default="__unmapped__"):
    """mapping: {规范标签: [变体...]} 或 {变体: 规范标签}（自动识别：若 value 是 list 则视为变体表）。
    返回 (新标签列表, 统计{unmatched: n, unmatched_values: {...}}, 使用的映射表{变体: 规范})。"""
    lookup = {}
    for k, v in mapping.items():
        if isinstance(v, (list, tuple, set)):
            lookup[_canon(k)] = k
            for alt in v:
                lookup[_canon(alt)] = k
        else:
            lookup[_canon(k)] = v
    out, unmatched = [], {}
    for v in values:
        key = _canon(v)
        if key in lookup:
            out.append(lookup[key])
        else:
            out.append(default)
            unmatched[str(v)] = unmatched.get(str(v), 0) + 1
    return out, {"unmatched": sum(unmatched.values()), "unmatched_values": unmatched}, lookup


# ---------- P4 SQLite 映射表与左关联 ----------
def sqlite_left_join(db_path, left_rows, left_key, map_table, map_key, map_value, default=None):
    """left_rows: list[dict]；按 left_key 左关联 SQLite 映射表；未匹配行保留并把 map_value 置 default。
    返回 (rows, stats{matched, unmatched, match_rate})。错误分类：permission_denied / database_error。"""
    if not os.access(db_path, os.R_OK):
        raise PermissionError("permission_denied: %s" % db_path)
    try:
        con = sqlite3.connect("file:%s?mode=ro" % db_path.replace("\\", "/"), uri=True)
        cur = con.execute('SELECT "%s","%s" FROM "%s"' % (map_key.replace('"', '""'), map_value.replace('"', '""'), map_table.replace('"', '""')))
        lookup = {}
        for k, v in cur.fetchall():
            lookup[str(k)] = v
        con.close()
    except sqlite3.Error as e:
        raise RuntimeError("database_error: %s" % e)
    matched = 0
    for r in left_rows:
        k = r.get(left_key)
        k = str(k) if k is not None else None
        if k is not None and k in lookup:
            r[map_value] = lookup[k]
            matched += 1
        else:
            r[map_value] = default
    n = len(left_rows)
    return left_rows, {"matched": matched, "unmatched": n - matched, "match_rate": (matched / n if n else None)}


# ---------- P5 分组内 z 分数（ddof=1） ----------
def group_zscores(values, groups, ddof=1, threshold=3.0):
    """组内 z = (x - mean_g) / sd_g，sd 用样本标准差（ddof=1，固定，不写 ddof=0）。
    组内 n<2 或 sd=0 → z=None（避免除零）。返回 (z 列表, 统计, |z|>threshold 的布尔列表)。"""
    buckets = {}
    for i, g in enumerate(groups):
        buckets.setdefault(g, []).append(i)
    z = [None] * len(values)
    stats = {}
    for g, idx in buckets.items():
        xs = [values[i] for i in idx if values[i] is not None]
        if len(xs) < 2:
            stats[g] = {"n": len(xs), "mean": None, "sd": None, "z_available": False, "reason": "n<2" if xs else "empty"}
            continue
        mean = sum(xs) / len(xs)
        sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / (len(xs) - ddof))
        if sd == 0:
            stats[g] = {"n": len(xs), "mean": mean, "sd": 0.0, "z_available": False, "reason": "zero_variance"}
            continue
        stats[g] = {"n": len(xs), "mean": mean, "sd": sd, "z_available": True, "ddof": ddof}
        for i in idx:
            if values[i] is not None:
                z[i] = (values[i] - mean) / sd
    flags = [zi is not None and abs(zi) > threshold for zi in z]
    return z, stats, flags


# ---------- P6 Welch + Holm ----------
def holm(pvals):
    """Holm step-down：返回 (校正后 p, 拒绝列表, 比较数)。与 statsmodels multipletests(method='holm') 一致。"""
    m = len(pvals)
    ps = [p if p is not None else 1.0 for p in pvals]
    order = sorted(range(m), key=lambda i: ps[i])
    adj = [None] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * ps[i]))
        adj[i] = running
    reject = [ps[i] <= 0.05 and adj[i] <= 0.05 for i in range(m)]
    return adj, reject, m


def welch_holm(groups, labels=None, alpha=0.05):
    """groups: list[list[float]]；两两 Welch t（ministats.welch_t，有 scipy 用 scipy）+ Holm 校正。"""
    import itertools
    labels = labels or [str(i) for i in range(len(groups))]
    rows = []
    pairs = list(itertools.combinations(range(len(groups)), 2))
    raws = []
    for i, j in pairs:
        r = ministats.welch_t(groups[i], groups[j])
        raws.append(r.get("p_value"))
        rows.append({"pair": [labels[i], labels[j]], "n": [len(groups[i]), len(groups[j])], "method": "welch_t",
                     "statistic": r.get("statistic"), "df": r.get("df"), "p_raw": r.get("p_value"),
                     "effect_size_cohens_d": r.get("effect_size_cohens_d"), "approximate": bool(r.get("approximate")),
                     "warning": r.get("reason")})
    adj, reject, m = holm(raws)
    for r, q, rej in zip(rows, adj, reject):
        r["p_adjusted"] = q
        r["reject_h0"] = bool(rej)
        r["correction"] = "Holm"
    return rows, {"n_comparisons": m, "correction": "Holm", "alpha": alpha}


# ---------- P7 结值校正的 Kruskal–Wallis ----------
def kruskal_wallis_ties(groups):
    """有 scipy：scipy.stats.kruskal（自带结值校正）；无 scipy：ministats 近似（H/ C，C=1-Σ(t³-t)/(n³-n)）并标注 approximate。"""
    r = ministats.kruskal_wallis(groups)
    r["tie_correction"] = True
    r["implementation"] = "scipy.stats.kruskal" if ministats.HAVE_SCIPY else "ministats approximate (chi2, tie-corrected)"
    return r


if __name__ == "__main__":
    print("P1:", parse_number("1,234.5"), parse_number("28 days"), parse_number("  N/A "), parse_number("12,5"))
    print("P5:", group_zscores([1.0, 2.0, 3.0, 10.0, 10.0, 10.0], ["a", "a", "a", "b", "b", "b"])[1])
