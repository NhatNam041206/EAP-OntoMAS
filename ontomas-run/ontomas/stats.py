import numpy as np
def qwk(a, b, step=0.5):
    a, b = np.rint(np.asarray(a) / step).astype(int), np.rint(np.asarray(b) / step).astype(int); n = int(9 / step) + 1
    o = np.zeros((n, n)); np.add.at(o, (a, b), 1); w = np.subtract.outer(np.arange(n), np.arange(n)) ** 2
    e = np.outer(o.sum(1), o.sum(0)) / len(a); d = (w * e).sum()
    return float(1 - (w * o).sum() / d) if d else float("nan")
def boot_ci(h, m, groups, fn, B=2000, seed=20261229):
    h, m, groups = map(np.asarray, (h, m, groups)); idx = [np.flatnonzero(groups == g) for g in np.unique(groups)]; r = np.random.default_rng(seed)
    v = [fn(h[i], m[i]) for i in (np.concatenate([idx[k] for k in r.integers(0, len(idx), len(idx))]) for _ in range(B))]
    return tuple(np.nanpercentile(v, [2.5, 97.5]))
def icc21(x):
    x = np.asarray(x, float); n, k = x.shape; g = x.mean()
    r = k * ((x.mean(1) - g) ** 2).sum() / (n - 1); c = n * ((x.mean(0) - g) ** 2).sum() / (k - 1)
    e = ((x - x.mean(1, keepdims=True) - x.mean(0) + g) ** 2).sum() / ((n - 1) * (k - 1)); d = r + (k - 1) * e + k * (c - e) / n
    return float((r - e) / d) if d else float("nan")
def r1_score(row):
    if int(row["unresolved_flag_count"]) > 0 or row["has_unverified_quote"] == "True": return 1.0
    return 0.5 if int(row["total_shacl_flags"]) > 0 or any(int(row[f"stage3_shift_{c}"]) for c in ("TR", "CC", "LR", "GRA")) else 0.0
def residual_mae(err, risk, budget):
    """MAE con lai neu bai duoc chuyen duoc nguoi cham dung. Dong hang: lay ky vong, khong phu thuoc thu tu dong."""
    err, risk = np.asarray(err, float), np.asarray(risk, float); k = int(np.floor(budget * len(err) + 1e-9)); left, removed = k, 0.0
    for v in sorted(set(risk), reverse=True):
        e = err[risk == v]; t = min(left, len(e)); removed += e.mean() * t; left -= t
    return float((err.sum() - removed) / len(err))
