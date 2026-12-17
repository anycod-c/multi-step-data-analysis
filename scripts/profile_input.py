#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""profile_input.py — 探测输入目录：CSV（编码/分隔符/表头/列类型/缺失/重复）、SQLite（表/列/行数）、字典文件。

只依赖标准库；有 pandas 时利用 pandas 加速 SQLite 读取。所有错误按类别记录，不静默。
退出码：0 = 至少读到一个数据文件；2 = 没有任何可读数据（profile 仍会写出）。

用法：
  python profile_input.py --inputs /input --out /app/work/profile.json [--max-rows 200000]
"""
import argparse, csv, datetime, json, os, re, sqlite3, sys, glob

ENCODINGS = ["utf-8-sig", "utf-8", "gbk", "latin-1"]
DELIMS = [",", ";", "\t", "|"]


def classify_error(e):
    name = type(e).__name__
    msg = str(e).lower()
    if isinstance(e, PermissionError) or "permission" in msg or "access is denied" in msg or "拒绝访问" in msg:
        return "permission_denied"
    if isinstance(e, UnicodeDecodeError) or "codec" in msg or "decode" in msg:
        return "encoding_error"
    if isinstance(e, sqlite3.Error):
        return "database_error"
    if isinstance(e, (FileNotFoundError, IsADirectoryError)):
        return "file_not_found"
    return "error:" + name


def parse_number(s):
    """数值解析：千分位、单位后缀（'28 days'）、NA 变体 → float；失败返回 None（与 patterns.parse_number 一致）。"""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from patterns import parse_number as _pn
        return _pn(s)
    except Exception:
        pass
    if s is None:
        return None
    t = str(s).strip().replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None


_COLN = re.compile(r"(?i)^(col(um)?n?|c|x)?\d+$")


def looks_headerless(header, second_row=None):
    """第一行像数据而不像表头：
    - 全部为 col1..colN / 纯数字；或
    - 第一行有可解析数值的单元格，且其“数值比例”不低于第二行（真正的表头几乎不含数值，而数据行含）。
    判定只是候选：执行 Agent 应结合数据字典的列数/列名确认（patterns.detect_headerless / map_headerless_columns）。"""
    cells = [str(h).strip() for h in header]
    if cells and all(c == "" or _COLN.match(c) for c in cells):
        return True
    def ratio(cs):
        cs = [c for c in cs if str(c).strip() != ""]
        return (sum(1 for c in cs if parse_number(c) is not None) / len(cs)) if cs else 0.0
    r1 = ratio(cells)
    if r1 <= 0:
        return False
    r2 = ratio(second_row) if second_row else 0.0
    return r1 >= r2 - 1e-9


def looks_numeric(s):
    return parse_number(s) is not None


def sniff_delim(sample_line):
    counts = {d: sample_line.count(d) for d in DELIMS}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def read_csv_any(path):
    """返回 (encoding, delimiter, header, rows(list of dict), error_category)"""
    last = None
    for enc in ENCODINGS:
        try:
            with open(path, "r", encoding=enc, newline="") as f:
                first = f.readline()
                if not first:
                    return enc, ",", [], [], "empty_file"
                delim = sniff_delim(first)
                f.seek(0)
                reader = csv.reader(f, delimiter=delim)
                header = next(reader, None)
                if header is None:
                    return enc, delim, [], [], "empty_file"
                rows = []
                for r in reader:
                    rows.append(r)
                return enc, delim, header, rows, None
        except UnicodeDecodeError as e:
            last = ("encoding_error", e)
            continue
        except Exception as e:
            return None, None, [], [], classify_error(e)
    return None, None, [], [], last[0] if last else "encoding_error"


def profile_csv(path, max_rows):
    enc, delim, header, rows, err = read_csv_any(path)
    rec = {"path": path, "kind": "csv", "encoding": enc, "delimiter": delim, "rows": len(rows), "columns": header, "error": err}
    if err:
        rec["empty_table"] = (err == "empty_file")
        return rec
    rec["empty_table"] = (len(rows) == 0)
    # 无表头：第一行其实是数据 → 列名记为 col1..colN，并把第一行并入数据
    rec["headerless"] = bool(looks_headerless(header, rows[0] if rows else None))
    if rec["headerless"]:
        rows = [header] + rows
        rec["first_row_as_data"] = True
        rec["raw_first_row"] = header[:10]
        header = ["col%d" % (i + 1) for i in range(len(header))]
        rec["columns"] = header
        rec["rows"] = len(rows)
    ncol = len(header)
    dup_header = sorted({h for h in header if header.count(h) > 1})
    rec["duplicate_column_names"] = dup_header
    cols = {}
    for j, name in enumerate(header):
        vals = [r[j] if j < len(r) else None for r in rows[:max_rows]]
        nonnull = [v for v in vals if v is not None and str(v).strip() != "" and str(v).strip().lower() not in ("na", "n/a", "nan", "null", "none")]
        numeric = [v for v in nonnull if looks_numeric(v)]
        ratio = (len(numeric) / len(nonnull)) if nonnull else 0.0
        cols[name] = {
            "non_null": len(nonnull),
            "missing": len(vals) - len(nonnull),
            "numeric_ratio": round(ratio, 4),
            "guessed_type": "numeric" if ratio >= 0.95 else "categorical",
            "n_unique": len(set(nonnull)),
        }
        if 0 < ratio < 0.95:
            cols[name]["mixed_type"] = True
    rec["column_profile"] = cols
    rec["ragged_rows"] = sum(1 for r in rows if len(r) != ncol)
    rec["duplicate_rows"] = len(rows) - len(set(tuple(r) for r in rows))
    return rec


def profile_sqlite(path):
    rec = {"path": path, "kind": "sqlite", "tables": [], "error": None}
    if not os.access(path, os.R_OK):
        rec["error"] = "permission_denied"
        return rec
    try:
        con = sqlite3.connect("file:%s?mode=ro" % path.replace("\\", "/"), uri=True)
        cur = con.cursor()
        tbls = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for t in tbls:
            try:
                cols = [{"name": r[1], "type": r[2]} for r in cur.execute('PRAGMA table_info("%s")' % t.replace('"', '""'))]
                n = cur.execute('SELECT COUNT(*) FROM "%s"' % t.replace('"', '""')).fetchone()[0]
                rec["tables"].append({"name": t, "rows": n, "columns": cols, "empty_table": n == 0})
            except sqlite3.Error as e:
                rec["tables"].append({"name": t, "error": classify_error(e), "detail": str(e)})
        con.close()
    except sqlite3.Error as e:
        rec["error"] = classify_error(e)
        rec["detail"] = str(e)
    return rec


def profile_text(path):
    for enc in ("utf-8-sig", "gbk", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                text = f.read()
            return {"path": path, "kind": "dictionary", "encoding": enc, "lines": text.count("\n") + 1, "chars": len(text), "error": None}
        except Exception as e:
            cat = classify_error(e)
            if cat != "encoding_error":
                return {"path": path, "kind": "dictionary", "error": cat}
    return {"path": path, "kind": "dictionary", "error": "encoding_error"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-rows", type=int, default=200000)
    a = ap.parse_args()

    profile = {"generated_at": datetime.datetime.now().isoformat(timespec="seconds"), "inputs_dir": a.inputs, "files": [], "errors": []}
    if not os.path.isdir(a.inputs):
        profile["errors"].append({"path": a.inputs, "category": "file_not_found"})
    else:
        for p in sorted(glob.glob(os.path.join(a.inputs, "**", "*"), recursive=True)):
            if not os.path.isfile(p):
                continue
            ext = os.path.splitext(p)[1].lower()
            try:
                if ext in (".db", ".sqlite", ".sqlite3"):
                    rec = profile_sqlite(p)
                elif ext in (".csv", ".tsv", ".txt"):
                    rec = profile_csv(p, a.max_rows)
                elif ext == ".json":
                    try:
                        with open(p, "r", encoding="utf-8-sig") as f:
                            obj = json.load(f)
                        rec = {"path": p, "kind": "json", "keys": list(obj.keys()) if isinstance(obj, dict) else None, "error": None}
                    except Exception as e:
                        rec = {"path": p, "kind": "json", "error": classify_error(e)}
                else:
                    rec = profile_text(p)
            except Exception as e:
                rec = {"path": p, "kind": ext, "error": classify_error(e), "detail": str(e)}
            profile["files"].append(rec)
            if rec.get("error"):
                profile["errors"].append({"path": p, "category": rec["error"], "detail": rec.get("detail")})
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)
    print("[profile_input] files=%d errors=%d -> %s" % (len(profile["files"]), len(profile["errors"]), a.out))
    for e in profile["errors"]:
        print("[profile_input][WARN] %s: %s" % (e["path"], e["category"]))
    readable = any(f.get("error") is None and (f.get("rows", 0) > 0 or f.get("tables")) for f in profile["files"])
    return 0 if readable else 2


if __name__ == "__main__":
    sys.exit(main())
