#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ministats.py — 无 scipy 时的统计后备实现（numpy 即可；无 numpy 时退化为纯 Python）。

有 scipy 则自动优先调用 scipy，保证结果与主流实现一致；无 scipy 时使用下列近似：
  - Welch t 检验：t 分布 p 值通过正则化不完全贝塔函数（连分式，精度 ~1e-10）
  - Mann-Whitney U：正态近似（含并列校正与连续性校正），小样本时标注 approximate=True
  - 单因素 ANOVA：F 分布 p 值通过不完全贝塔函数
  - Kruskal-Wallis：卡方近似（df=k-1），带结值校正 C=1-Σ(t³-t)/(n³-n)；有 scipy 时直接用 scipy.stats.kruskal
  - Jarque-Bera 正态性：卡方近似（df=2）
  - Levene 方差齐性：Brown-Forsythe 版（以中位数为中心）+ F 近似
  - 多重比较：bh_fdr / bonferroni / holm（纯 Python，与 statsmodels 一致）
所有函数返回 dict，并带 "method" 与 "approximate" 字段，方便写入 stats.json。
"""
import math

try:
    import numpy as np
    HAVE_NUMPY = True
except Exception:  # pragma: no cover
    HAVE_NUMPY = False
try:
    from scipy import stats as _sps
    HAVE_SCIPY = True
except Exception:  # pragma: no cover
    HAVE_SCIPY = False


# ---------- 分布函数 ----------
def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 300, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    return h


def betainc(a, b, x):
    """正则化不完全贝塔函数 I_x(a,b)。"""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def t_sf(t, df):
    """t 分布单侧上尾概率 P(T>t)。"""
    t = abs(t)
    return 0.5 * betainc(df / 2.0, 0.5, df / (df + t * t))


def t_two_sided(t, df):
    return min(1.0, 2 * t_sf(t, df))


def f_sf(f, d1, d2):
    if f <= 0:
        return 1.0
    return betainc(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


def chi2_sf(x, df):
    """卡方上尾；df 为整数时用级数，否则用不完全伽马的连分式。"""
    if x <= 0:
        return 1.0
    if float(df).is_integer():
        k = int(df) // 2
        if df % 2 == 0:
            return math.exp(-x / 2) * sum((x / 2) ** i / math.factorial(i) for i in range(k))
        # 奇数 df：P = 2*(1-Phi(sqrt x)) + exp(-x/2) * sum
        p = math.erfc(math.sqrt(x / 2))
        s = 0.0
        for i in range((df - 1) // 2):
            s += (x / 2) ** (i + 0.5) / math.gamma(i + 1.5)
        return p + math.exp(-x / 2) * s
    return _gammainc_upper(df / 2.0, x / 2.0)


def _gammainc_upper(a, x):
    """上不完全伽马 Γ(a,x)/Γ(a)，连分式。"""
    FPMIN, EPS, MAXIT = 1e-300, 3e-14, 500
    b, c, d = x + 1 - a, 1 / FPMIN, 1 / (x + 1 - a)
    h = d
    for i in range(1, MAXIT):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        if abs(d) < FPMIN:
            d = FPMIN
        c = b + an / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1 / d
        de = d * c
        h *= de
        if abs(de - 1) < EPS:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


# ---------- 基础 ----------
def _arr(x):
    if HAVE_NUMPY:
        return np.asarray([v for v in x if v is not None and not (isinstance(v, float) and math.isnan(v))], dtype=float)
    return [float(v) for v in x if v is not None and not (isinstance(v, float) and math.isnan(v))]


def describe(x):
    a = _arr(x)
    n = len(a)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "median": None, "q1": None, "q3": None, "min": None, "max": None}
    if HAVE_NUMPY:
        mean = float(np.mean(a)); sd = float(np.std(a, ddof=1)) if n > 1 else None
        q1, med, q3 = (float(v) for v in np.percentile(a, [25, 50, 75]))
        return {"n": n, "mean": mean, "sd": sd, "median": med, "q1": q1, "q3": q3, "min": float(a.min()), "max": float(a.max()), "skew": float(((a - mean) ** 3).mean() / (((a - mean) ** 2).mean() ** 1.5)) if n > 2 else None}
    s = sorted(a)
    mean = sum(s) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in s) / (n - 1)) if n > 1 else None
    def pct(p):
        k = (n - 1) * p
        f, c = math.floor(k), math.ceil(k)
        return s[f] if f == c else s[f] + (s[c] - s[f]) * (k - f)
    return {"n": n, "mean": mean, "sd": sd, "median": pct(0.5), "q1": pct(0.25), "q3": pct(0.75), "min": s[0], "max": s[-1]}


def welch_t(a, b):
    a, b = _arr(a), _arr(b)
    if len(a) < 2 or len(b) < 2:
        return {"method": "welch_t", "statistic": None, "p_value": None, "reason": "sample too small (n<2)"}
    ma, mb = float(np.mean(a)), float(np.mean(b))
    va, vb = float(np.var(a, ddof=1)), float(np.var(b, ddof=1))
    se2 = va / len(a) + vb / len(b)
    if se2 == 0:
        return {"method": "welch_t", "statistic": None, "p_value": None, "reason": "zero variance (division by zero avoided)"}
    t = (ma - mb) / math.sqrt(se2)
    df = se2 ** 2 / ((va / len(a)) ** 2 / (len(a) - 1) + (vb / len(b)) ** 2 / (len(b) - 1))
    sp = math.sqrt(((len(a) - 1) * va + (len(b) - 1) * vb) / (len(a) + len(b) - 2))
    d = (ma - mb) / sp if sp and sp > 0 else None
    if HAVE_SCIPY:
        r = _sps.ttest_ind(a, b, equal_var=False)
        return {"method": "welch_t", "statistic": float(r.statistic), "p_value": float(r.pvalue), "df": float(df),
                "effect_size_cohens_d": d, "approximate": False, "implementation": "scipy.stats.ttest_ind(equal_var=False)"}
    return {"method": "welch_t", "statistic": t, "p_value": t_two_sided(t, df), "df": df, "effect_size_cohens_d": d, "approximate": True}


def mann_whitney(a, b):
    a, b = _arr(a), _arr(b)
    if len(a) == 0 or len(b) == 0:
        return {"method": "mann_whitney_u", "statistic": None, "p_value": None, "reason": "empty group"}
    if HAVE_SCIPY:
        r = _sps.mannwhitneyu(a, b, alternative="two-sided")
        return {"method": "mann_whitney_u", "statistic": float(r.statistic), "p_value": float(r.pvalue), "approximate": False}
    # 合并秩（并列取平均秩）
    allv = list(a) + list(b)
    order = sorted(range(len(allv)), key=lambda i: allv[i])
    ranks = [0.0] * len(allv)
    i = 0
    tie_term = 0.0
    while i < len(order):
        j = i
        while j + 1 < len(order) and allv[order[j + 1]] == allv[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        tie_term += (j - i + 1) ** 3 - (j - i + 1)
        i = j + 1
    n1, n2 = len(a), len(b)
    r1 = sum(ranks[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2
    u2 = n1 * n2 - u1
    u = min(u1, u2)
    mu = n1 * n2 / 2
    n = n1 + n2
    sigma2 = n1 * n2 / 12 * ((n + 1) - tie_term / (n * (n - 1))) if n > 1 else 0
    if sigma2 <= 0:
        return {"method": "mann_whitney_u", "statistic": u, "p_value": None, "reason": "zero variance in ranks"}
    z = (u - mu + 0.5) / math.sqrt(sigma2)  # 连续性校正
    p = min(1.0, 2 * (1 - 0.5 * (1 + math.erf(abs(z) / math.sqrt(2)))))
    rb = r1 / n1  # 秩二列相关作为效应量
    effect = abs(2 * rb / (n1 + n2) - 1)
    return {"method": "mann_whitney_u", "statistic": u, "p_value": p, "approximate": True, "effect_size_rank_biserial": effect, "note": "normal approximation with tie & continuity correction"}


def anova_oneway(groups):
    groups = [_arr(g) for g in groups]
    groups = [g for g in groups if len(g) > 0]
    k = len(groups)
    if k < 2:
        return {"method": "anova_oneway", "statistic": None, "p_value": None, "reason": "need >=2 non-empty groups"}
    if HAVE_SCIPY:
        r = _sps.f_oneway(*groups)
        return {"method": "anova_oneway", "statistic": float(r.statistic), "p_value": float(r.pvalue), "approximate": False}
    allv = np.concatenate(groups)
    n = len(allv)
    gm = allv.mean()
    ssb = sum(len(g) * (g.mean() - gm) ** 2 for g in groups)
    ssw = sum(((g - g.mean()) ** 2).sum() for g in groups)
    dfb, dfw = k - 1, n - k
    if dfw <= 0 or ssw <= 0:
        return {"method": "anova_oneway", "statistic": None, "p_value": None, "reason": "zero within-group variance or df<=0"}
    f = (ssb / dfb) / (ssw / dfw)
    return {"method": "anova_oneway", "statistic": float(f), "p_value": float(f_sf(f, dfb, dfw)), "df": [dfb, dfw], "approximate": True}


def kruskal_wallis(groups):
    groups = [_arr(g) for g in groups]
    groups = [g for g in groups if len(g) > 0]
    k = len(groups)
    if k < 2:
        return {"method": "kruskal_wallis", "statistic": None, "p_value": None, "reason": "need >=2 non-empty groups"}
    if HAVE_SCIPY:
        r = _sps.kruskal(*groups)
        return {"method": "kruskal_wallis", "statistic": float(r.statistic), "p_value": float(r.pvalue), "df": k - 1,
                "tie_correction": True, "approximate": False, "implementation": "scipy.stats.kruskal"}
    allv = np.concatenate(groups)
    n = len(allv)
    ranks = _rankdata(allv)
    h = 12 / (n * (n + 1)) * sum(ranks[sum(len(g) for g in groups[:i]):sum(len(g) for g in groups[:i + 1])].sum() ** 2 / len(g) for i, g in enumerate(groups)) - 3 * (n + 1)
    # 并列校正
    _, counts = np.unique(allv, return_counts=True)
    c = 1 - (counts ** 3 - counts).sum() / (n ** 3 - n) if n > 1 else 1
    h = h / c if c > 0 else h
    return {"method": "kruskal_wallis", "statistic": float(h), "p_value": float(chi2_sf(h, k - 1)), "df": k - 1,
            "tie_correction": True, "tie_factor_c": float(c), "approximate": True,
            "implementation": "ministats approximate (chi2, tie-corrected)"}


def _rankdata(a):
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(len(a), dtype=float)
    sa = a[order]
    i = 0
    while i < len(a):
        j = i
        while j + 1 < len(a) and sa[j + 1] == sa[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def pearson(x, y):
    x, y = _arr(x), _arr(y)
    n = min(len(x), len(y))
    if n < 3:
        return {"method": "pearson_r", "statistic": None, "p_value": None, "reason": "n<3"}
    x, y = x[:n], y[:n]
    if HAVE_SCIPY:
        r, p = _sps.pearsonr(x, y)
        return {"method": "pearson_r", "r": float(r), "p_value": float(p), "n": n, "approximate": False}
    r = float(np.corrcoef(x, y)[0, 1])
    if not (abs(r) < 1):
        return {"method": "pearson_r", "r": r, "p_value": 0.0 if abs(r) >= 1 else None, "n": n, "approximate": True}
    t = r * math.sqrt((n - 2) / (1 - r * r))
    return {"method": "pearson_r", "r": r, "p_value": t_two_sided(t, n - 2), "n": n, "approximate": True}


def spearman(x, y):
    x, y = _arr(x), _arr(y)
    n = min(len(x), len(y))
    if n < 3:
        return {"method": "spearman_rho", "statistic": None, "p_value": None, "reason": "n<3"}
    return dict(pearson(_rankdata(x[:n]), _rankdata(y[:n])), method="spearman_rho")


def normality(x):
    """Jarque-Bera（或 scipy 的 Shapiro-Wilk，n<=5000）。返回 statistic, p_value, normal_at_0_05。"""
    a = _arr(x)
    n = len(a)
    if n < 3:
        return {"method": None, "statistic": None, "p_value": None, "normal": None, "reason": "n<3"}
    if HAVE_SCIPY:
        if n <= 5000:
            r = _sps.shapiro(a)
            return {"method": "shapiro_wilk", "statistic": float(r.statistic), "p_value": float(r.pvalue), "normal": bool(r.pvalue > 0.05), "approximate": False}
        r = _sps.normaltest(a)
        return {"method": "dagostino_k2", "statistic": float(r.statistic), "p_value": float(r.pvalue), "normal": bool(r.pvalue > 0.05), "approximate": False}
    m = float(np.mean(a)); s = float(np.std(a, ddof=0))
    if s == 0:
        return {"method": "jarque_bera", "statistic": None, "p_value": None, "normal": None, "reason": "zero variance"}
    z = (a - m) / s
    sk = float((z ** 3).mean()); ku = float((z ** 4).mean())
    jb = n / 6 * (sk ** 2 + (ku - 3) ** 2 / 4)
    p = chi2_sf(jb, 2)
    return {"method": "jarque_bera", "statistic": jb, "p_value": p, "normal": bool(p > 0.05), "skew": sk, "kurtosis": ku, "approximate": True}


def levene(groups):
    """Brown-Forsythe（中位数中心）方差齐性检验。"""
    groups = [_arr(g) for g in groups]
    groups = [g for g in groups if len(g) > 1]
    if len(groups) < 2:
        return {"method": "levene", "statistic": None, "p_value": None, "reason": "need >=2 groups with n>=2"}
    if HAVE_SCIPY:
        r = _sps.levene(*groups, center="median")
        return {"method": "levene_brown_forsythe", "statistic": float(r.statistic), "p_value": float(r.pvalue), "equal_var": bool(r.pvalue > 0.05), "approximate": False}
    z = [np.abs(g - np.median(g)) for g in groups]
    r = anova_oneway(z)
    r["method"] = "levene_brown_forsythe"
    r["equal_var"] = bool(r["p_value"] is not None and r["p_value"] > 0.05)
    return r


def bh_fdr(pvals):
    """Benjamini-Hochberg 校正，返回校正后 p（与 R p.adjust(method='BH') 一致）。"""
    ps = [p if p is not None else 1.0 for p in pvals]
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    adj = [1.0] * m
    running = 1.0
    for rank, i in reversed(list(enumerate(order, start=1))):
        running = min(running, ps[i] * m / rank)
        adj[i] = min(1.0, running)
    return adj


def bonferroni(pvals):
    m = len(pvals)
    return [min(1.0, p * m) if p is not None else None for p in pvals]


def holm(pvals, alpha=0.05):
    """Holm step-down 校正：返回 (校正后 p 列表, 拒绝列表)，与 statsmodels multipletests(method='holm') 一致。"""
    m = len(pvals)
    ps = [p if p is not None else 1.0 for p in pvals]
    order = sorted(range(m), key=lambda i: ps[i])
    adj, running = [None] * m, 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * ps[i]))
        adj[i] = running
    return adj, [bool(ps[i] <= alpha and adj[i] <= alpha) for i in range(m)]


def iqr_outliers(x, k=1.5):
    a = _arr(x)
    d = describe(a)
    if d["n"] == 0:
        return {"n_outliers": 0, "mask": [], "bounds": None}
    lo, hi = d["q1"] - k * (d["q3"] - d["q1"]), d["q3"] + k * (d["q3"] - d["q1"])
    mask = [(v < lo or v > hi) for v in a]
    return {"n_outliers": int(sum(mask)), "mask": mask, "bounds": [lo, hi], "method": "iqr", "k": k}


def zscore_outliers(x, z=3.0):
    a = _arr(x)
    d = describe(a)
    if d["n"] < 3 or not d["sd"]:
        return {"n_outliers": 0, "mask": [], "bounds": None, "method": "zscore", "z": z}
    mask = [abs(v - d["mean"]) > z * d["sd"] for v in a]
    return {"n_outliers": int(sum(mask)), "mask": mask, "bounds": [d["mean"] - z * d["sd"], d["mean"] + z * d["sd"]], "method": "zscore", "z": z}


def mean_ci95(x):
    a = _arr(x)
    d = describe(a)
    if d["n"] < 2 or d["sd"] is None:
        return None
    se = d["sd"] / math.sqrt(d["n"])
    # 二分法求 t_{0.975, df}
    lo, hi = 0.0, 50.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if t_sf(mid, d["n"] - 1) > 0.025:
            lo = mid
        else:
            hi = mid
    tcrit = (lo + hi) / 2
    return [d["mean"] - tcrit * se, d["mean"] + tcrit * se]


if __name__ == "__main__":
    # 自检：与已知值对比（t 分布 df=10, t=2.0 两侧 p≈0.0734；F(2,20)=3.5 p≈0.0507）
    print("numpy=%s scipy=%s" % (HAVE_NUMPY, HAVE_SCIPY))
    print("t_two_sided(2,10)=%.4f (expect 0.0734)" % t_two_sided(2, 10))
    print("f_sf(3.5,2,20)=%.4f (expect 0.0497)" % f_sf(3.5, 2, 20))
    print("chi2_sf(5.99,2)=%.4f (expect 0.0500)" % chi2_sf(5.99, 2))
    print("bh_fdr([0.01,0.04,0.03])=%s (expect [0.03,0.04,0.04])" % bh_fdr([0.01, 0.04, 0.03]))
    print("welch:", welch_t([1, 2, 3, 4, 5], [2, 3, 4, 5, 6]))
    print("mean_ci95:", mean_ci95([1, 2, 3, 4, 5, 6]))
