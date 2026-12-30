"""R0, R1, R2 va AURC (dac ta A5, D05, D08, D09, D10, D12)."""
import numpy as np, pandas as pd
from scipy.optimize import minimize
from scipy.special import expit
from . import CRIT, stats
FEATURES = ["unresolved_shacl_flags", "stage3_abs_shift", "quote_repair_or_recovery", "intermediate_band_volatility", "rounding_boundary_ambiguity", "jagged_trait_spread", "evidence_sparsity"]
BUDGETS = (.15, .20, .25, .30); r4 = lambda x: round(float(x), 4)

def features(df):
    n = lambda c: pd.to_numeric(df[c]).to_numpy(float); raw = n("raw_mean"); Y = df[list(CRIT)].to_numpy(float); frac = raw - np.floor(raw)
    return np.column_stack([n("unresolved_flag_count"), sum(np.abs(n(f"stage3_shift_{c}")) for c in CRIT), 2 * n("unverified_quote_count") + n("recovered_span_count"), np.maximum(0, 1.5 - np.abs(raw - 6)) / 1.5,
                            (np.isclose(frac, .25) | np.isclose(frac, .75)).astype(float), Y.max(1) - Y.min(1), np.maximum(0, 7 - n("verified_quote_count"))])

def high_risk(df):  # D08: |band - band nguoi| >= 1.0 hoac lech >= 2.0 o mot tieu chi
    a = (df.rounded_band - df.human_rounded_band).abs().to_numpy(float) >= 1 - 1e-9
    return (a | (np.abs(df[list(CRIT)].to_numpy(float) - df[[f"human_{c}" for c in CRIT]].to_numpy(float)).max(1) >= 2)).astype(int)

def fit_logit(X, z, l2=1.0):  # khong phat he so chan
    A = np.column_stack([X, np.ones(len(X))]); R = np.diag([l2] * X.shape[1] + [0.0])
    def f(w): m = A @ w; p = expit(m); return np.logaddexp(0, m).sum() - z @ m + .5 * w @ R @ w, A.T @ (p - z) + R @ w
    w = minimize(f, np.zeros(A.shape[1]), jac=True, method="L-BFGS-B").x; p = expit(A @ w)
    return w, np.linalg.pinv((A * (p * (1 - p))[:, None]).T @ A + R)

def _z(X, m, s): return (X - m) / np.where(s > 0, s, 1)

def folds(groups, k=5, seed=20261229):  # moi hoc vien nam tron trong mot fold
    g = np.unique(groups); np.random.default_rng(seed).shuffle(g); w = {x: i % k for i, x in enumerate(g)}; return np.array([w[x] for x in groups])

def r2_oof(X, z, groups, k=5):
    f = folds(groups, k); p = np.full(len(z), np.nan)
    for i in range(k):
        tr = f != i; m, s = X[tr].mean(0), X[tr].std(0)
        p[~tr] = z[tr].mean() if len(set(z[tr])) < 2 else expit(np.column_stack([_z(X[~tr], m, s), np.ones((~tr).sum())]) @ fit_logit(_z(X[tr], m, s), z[tr])[0])
    return p

def odds(X, z):
    w, V = fit_logit(_z(X, X.mean(0), X.std(0)), z); se = np.sqrt(np.diag(V))
    return [{"feature": n, "coef": r4(b), "se": r4(s), "odds_ratio": r4(np.exp(b)), "ci_95_low": r4(np.exp(b - 1.959964 * s)), "ci_95_high": r4(np.exp(b + 1.959964 * s))} for n, b, s in zip(FEATURES, w, se)]

def _expected(score, v):
    """Tong luy ke cua v theo rui ro TANG dan. Bai dong hang nhan gia tri trung binh cua nhom, nen khong phu thuoc thu tu dong."""
    o = np.argsort(score, kind="stable"); s, x = np.asarray(score)[o], np.asarray(v, float)[o].copy(); a = 0
    while a < len(s):
        b = a
        while b < len(s) and s[b] == s[a]: b += 1
        x[a:b] = x[a:b].mean(); a = b
    return np.cumsum(x)

def aurc(score, loss):
    """Hinh thang tren do bao phu 0..1; diem tai 0 lay bang diem dau (khop bang goc). loss = rui ro cao (0/1) hoac |sai so band|, D10."""
    n = len(score); cov = np.arange(1, n + 1) / n; r = _expected(score, loss) / np.arange(1, n + 1); return float(np.trapezoid(np.r_[r[0], r], np.r_[0, cov])), cov, r

def at_budget(score, z, err, b, refer=True):
    n, k = len(z), int(np.floor(b * len(z) + 1e-9)) if refer else 0; keep = n - k
    auto = lambda v: _expected(score, v)[keep - 1] if keep else 0.0
    tp = z.sum() - auto(z); s, p = (tp / z.sum() if z.sum() else 0.0), (tp / k if k else 0.0)
    return {"budget": b, "n_escalated": k, "n_auto": keep, "tp_high_risk": r4(tp), "sensitivity": r4(s), "precision": r4(p), "f1": r4(2 * p * s / (p + s) if p + s else 0), "selective_risk": r4(auto(z) / keep), "residual_mae": r4(auto(err) / keep), "hybrid_system_mae": r4(auto(err) / n)}

def evaluate(df, B=2000, fixed=None):
    """df = M3, pass1, MOT model. fixed = (mean, std, w) neu R2 da hoc tu truoc."""
    df = df.reset_index(drop=True); X, z, g = features(df), high_risk(df), df.student_id_anon.to_numpy(); err = (df.rounded_band - df.human_rounded_band).abs().to_numpy(float)
    risk = {"R0": np.zeros(len(df)), "R1": np.array([stats.r1_score({k: str(v) for k, v in r.items()}) for r in df.to_dict("records")]), "R2": r2_oof(X, z, g) if len(df) >= 20 else None}
    out = {"n_essays": len(df), "n_unique_students": len(set(g)), "n_folds": 5, "l2_penalty": 1.0, "high_risk_rule": "overall_ge_1.0_or_trait_ge_2.0", "high_risk_prevalence": r4(z.mean()), "feature_names": FEATURES, "events_per_feature": r4(min(z.sum(), len(z) - z.sum()) / 7),
           "r2_odds_ratios": odds(X, z) if len(set(z)) > 1 else None, "routers": {}}
    idx = [np.flatnonzero(g == s) for s in np.unique(g)]; rng = np.random.default_rng(20261229); draws = [np.concatenate([idx[j] for j in rng.integers(0, len(idx), len(idx))]) for _ in range(B)]
    for name, s in risk.items():
        if s is None: continue
        a, cov, sel = aurc(s, z); m, _, res = aurc(s, err); ci = lambda v: [r4(q) for q in np.percentile([aurc(s[i], v[i])[0] for i in draws], [2.5, 97.5])] if B else None
        out["routers"][name] = {"router_name": name, "aurc_high_risk": r4(a), "aurc_high_risk_ci_95": ci(z), "aurc_residual_mae": r4(m), "aurc_residual_mae_ci_95": ci(err), "n_distinct_scores": len(set(np.round(s, 12))),
                                "curve_coverage": [r4(v) for v in cov], "curve_selective_risk": [r4(v) for v in sel], "curve_residual_mae": [r4(v) for v in res], "budgets": {f"{b:.0%}": at_budget(s, z, err, b, name != "R0") for b in BUDGETS}}
    # moc: chuyen ngau nhien cung so bai, va chuyen dung nhung bai sai nhieu nhat
    out["random_same_budget"] = {f"{b:.0%}": at_budget(np.zeros(len(z)), z, err, b) for b in BUDGETS}; out["oracle_same_budget"] = {f"{b:.0%}": at_budget(err, z, err, b) for b in BUDGETS}
    return out, risk
