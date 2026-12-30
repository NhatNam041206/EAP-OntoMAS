"""Ke hoach thong ke muc 2.3 cua dac ta. Moi ham nhan DataFrame log (cung cot voi CSV goc) va tra ve so, khong doc file.
Kiem chung: tests/test_reference.py chay lai cac ham nay tren log goc trong thu muc 'Ket qua' va so voi tables_locked.json."""
import warnings
import numpy as np, pandas as pd
from scipy import stats as ss
from . import CRIT, PASSES, stats
CR = list(CRIT); PS = list(PASSES); REPEAT = PS[:4]
TASK = {"P22": "opinion", "P23": "two_part_agree", "P24": "discussion_opinion", "P25": "two_part_eval"}
r4 = lambda x: None if x is None or not np.isfinite(x) else round(float(x), 4)

def bundle(h, y):
    e = y - h
    return {"qwk": stats.qwk(h, y), "mae": np.abs(e).mean(), "pearson_r": np.corrcoef(h, y)[0, 1] if np.std(h) and np.std(y) else np.nan, "bias": e.mean(), "within_05_acc": np.mean(np.abs(e) <= .5 + 1e-9)}

def agreement(df, B=2000):
    """RQ1. df = mot he, pass1. Band tong lam tron la chi so chinh; raw_mean va tung tieu chi bao cao kem."""
    h, y, g = df.human_rounded_band.to_numpy(float), df.rounded_band.to_numpy(float), df.student_id_anon.to_numpy()
    out = {k: r4(v) for k, v in bundle(h, y).items()}
    for k, f in (("qwk", stats.qwk), ("mae", lambda a, b: np.abs(a - b).mean()), ("bias", lambda a, b: (b - a).mean())):
        out[f"{k}_ci_95"] = [r4(v) for v in stats.boot_ci(h, y, g, f, B)] if B else None
    rh, ry = df.human_raw_mean.to_numpy(float), df.raw_mean.to_numpy(float)
    out["raw_mean"] = {"qwk_step_025": r4(stats.qwk(rh, ry, .25)), "mae": r4(np.abs(rh - ry).mean()), "bias": r4((ry - rh).mean())}
    out["traits"] = {c: {k: r4(v) for k, v in bundle(df[f"human_{c}"].to_numpy(float), df[c].to_numpy(float)).items()} for c in CR}
    out["constant_55"] = {"mae": r4(np.abs(h - 5.5).mean()), "within_05_acc": r4(np.mean(np.abs(h - 5.5) <= .5))}
    return out

def _wide(df, col): return df.pivot_table(index=["model_id", "essay_id"], columns="pass_id", values=col, aggfunc="first")

def stability(df):
    """RQ1. df = mot he, MOT model, moi luot. Theo bang goc: tinh tren band lam tron; ban tren raw_mean ghi kem."""
    w, b = _wide(df, "raw_mean"), _wide(df, "rounded_band"); out = {}
    if set(REPEAT) <= set(w):
        x, xb = w[REPEAT].dropna(), b[REPEAT].dropna()
        if len(x) >= 3: out |= {"icc_2_1": r4(stats.icc21(xb.to_numpy())), "icc_2_1_raw_mean": r4(stats.icc21(x.to_numpy())), "mean_within_essay_sd": r4(xb.std(axis=1, ddof=1).mean()), "n_icc": len(x)}
    for p, k in (("pass5_order_anchor", "pass5"), ("pass6_paraphrase", "pass6")):
        if {p, PS[0]} <= set(w):
            x, y = w[[PS[0], p]].dropna(), b[[PS[0], p]].dropna(); d = (y[p] - y[PS[0]]).abs()
            out |= {f"mad_{k}": r4(d.mean()), f"mad_{k}_raw_mean": r4((x[p] - x[PS[0]]).abs().mean()), f"flip_rate_ge_05_{k}": r4((d >= .5 - 1e-9).mean()), f"flip_rate_ge_10_{k}": r4((d >= 1 - 1e-9).mean()), f"qwk_vs_pass1_{k}": r4(stats.qwk(y[PS[0]], y[p]))}
    return out

def cochran_mcnemar(df, col, ref="M3"):
    """RQ2. df = pass1 moi he. Cap doi theo (model, bai). Chi giu bai co du moi he."""
    d = df[df[col].notna() & (df[col].astype(str) != "")]
    w = d.assign(v=d[col].astype(str).str.lower().isin(["true", "1", "1.0"]).astype(int)).pivot_table(index=["model_id", "essay_id"], columns="system_id", values="v", aggfunc="first")
    full = w.dropna().astype(int)
    if ref not in full or len(full) == 0 or full.shape[1] < 2: return None
    X = full.to_numpy(); k = X.shape[1]; cs, rs = X.sum(0), X.sum(1); den = (k * rs - rs ** 2).sum()
    q = (k - 1) * (k * (cs ** 2).sum() - cs.sum() ** 2) / den if den else 0.0
    pairs = []
    for s in full:
        if s == ref: continue
        n01, n10 = int(((full[ref] == 0) & (full[s] == 1)).sum()), int(((full[ref] == 1) & (full[s] == 0)).sum())
        pairs.append({"ref_system": ref, "comparator": s, "ref_rate": r4(full[ref].mean()), "comparator_rate": r4(full[s].mean()), "n_ref0_comp1": n01, "n_ref1_comp0": n10,
                      "p_raw": float(ss.binomtest(min(n01, n10), n01 + n10, .5).pvalue) if n01 + n10 else 1.0})
    m, run = len(pairs), 0.0
    for i, p in enumerate(sorted(pairs, key=lambda z: z["p_raw"])): run = max(run, min(1.0, (m - i) * p["p_raw"])); p["p_holm"] = run; p["significant"] = run < .05
    return {"n_paired_items": len(full), "n_dropped_incomplete": len(w) - len(full), "rates": {s: r4(full[s].mean()) for s in full}, "cochran_q": r4(q), "cochran_p": float(ss.chi2.sf(q, k - 1)), "pairwise_mcnemar_holm": pairs}

def _corr(x):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore"); c = np.corrcoef(np.asarray(x, float), rowvar=False)
    return np.nanmean(c[np.triu_indices(4, 1)])

def halo(df, threshold=1.0):
    """RQ2. df = mot he, pass1. comp_spread duong = he lam phang ho so diem."""
    H = df[[f"human_{c}" for c in CR]].to_numpy(float); hs = H.max(1) - H.min(1)
    hc, yc = _corr(H), _corr(df[CR])  # tuong quan giua 4 tieu chi tinh tren MOI bai, nhu bang goc
    d, H = df[hs >= threshold], H[hs >= threshold]; hs = hs[hs >= threshold]
    if not len(d): return {"spread_threshold": threshold, "n_essays": 0}
    Y = d[CR].to_numpy(float); ys = Y.max(1) - Y.min(1); far = np.abs(H - H.mean(1, keepdims=True)).argmax(1); i = np.arange(len(H))
    return {"spread_threshold": threshold, "n_essays": len(d), "comp_spread": r4((hs - ys).mean()), "spread_preservation_ratio": r4(ys.mean() / hs.mean()), "divergent_trait_mae": r4(np.abs(H[i, far] - Y[i, far]).mean()),
            "human_inter_trait_corr": r4(hc), "system_inter_trait_corr": r4(yc), "halo_corr_inflation": r4(yc - hc),
            "jagged_ge_2_cases": [{"essay_id": e, "model_id": m, "human_scores": dict(zip(CR, map(int, a))), "pred_scores": dict(zip(CR, map(int, b))), "human_spread": int(x), "pred_spread": int(z), "comp_spread": int(x - z)}
                                  for e, m, a, b, x, z in zip(d.essay_id, d.model_id, H, Y, hs, ys) if x >= 2]}

def stratum(x): return "low_below_55" if x < 5.5 else "intermediate_55_65" if x <= 6.5 else "high_70_plus"

def volatility(df):
    """RQ2. df = mot he, moi luot. Do nhay theo vung band nguoi cham."""
    band = _wide(df, "rounded_band"); p1 = df[df.pass_id == PS[0]].set_index(["model_id", "essay_id"]); st = p1.human_rounded_band.map(stratum); out = {}
    for s in ("low_below_55", "intermediate_55_65", "high_70_plus"):
        ix = st.index[st == s]
        if not len(ix): continue
        b, d = band.loc[ix], p1.loc[ix]
        flip = lambda c: r4(((b >= c).any(axis=1) & (b < c).any(axis=1)).mean())
        out[s] = {"n_essays": len(ix), "pass1_mae": r4((d.rounded_band - d.human_rounded_band).abs().mean()), "mean_within_essay_sd": r4(b.std(axis=1, ddof=1).mean()) if b.shape[1] > 1 else None,
                  "mean_max_min_range": r4((b.max(axis=1) - b.min(axis=1)).mean()), "cutoff_60_flip_rate": flip(6.0), "cutoff_65_flip_rate": flip(6.5), "shacl_flag_trigger_rate": r4((pd.to_numeric(d.total_shacl_flags) > 0).mean())}
    return out

def omitted_prf(pred, gold):
    """RQ2, D20. Hai dict essay_id -> bool. gold la nhan tay cua Layer 2."""
    k = [e for e in gold if e in pred]; tp = sum(pred[e] and gold[e] for e in k); fp = sum(pred[e] and not gold[e] for e in k); fn = sum(gold[e] and not pred[e] for e in k)
    p, r = tp / (tp + fp) if tp + fp else None, tp / (tp + fn) if tp + fn else None
    return {"n": len(k), "tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p and r else (0.0 if tp + fp + fn else None)}

def _fit(d, formula, prompt_re):
    """REML cho hieu ung ngau nhien cheo hoc vien + de (cong thuc sai lech rut gon cua lme4). Chi phi theo so hoc vien, khong theo so dong."""
    from patsy import dmatrices
    from scipy.optimize import minimize
    note = ""
    if prompt_re and "task_type" in formula and d.groupby("task_type").prompt_id.nunique().max() == 1:
        prompt_re, note = False, "Moi de la mot loai de rieng: hieu ung de da nam het trong task_type, nen phuong sai ngau nhien cua de khong uoc luong duoc va bi bo. He so cua he va model khong doi."
    d = d.reset_index(drop=True); y, X = dmatrices(formula, d, return_type="dataframe"); names = list(X.columns); y, X = y.to_numpy()[:, 0], X.to_numpy(); n, p = X.shape
    groups = ["student_id_anon"] + (["prompt_id"] if prompt_re else []); Zs = [pd.get_dummies(d[g]).to_numpy(float) for g in groups]; Z = np.hstack(Zs); size = [z.shape[1] for z in Zs]
    ZZ, ZX, Zy, XX, Xy, yy = Z.T @ Z, Z.T @ X, Z.T @ y, X.T @ X, X.T @ y, y @ y
    if np.linalg.matrix_rank(XX) < p: return {"converged": False, "formula": formula, "error": "ma tran X khong du hang"}
    def solve(th):
        s = np.repeat(np.abs(th), size); L = np.linalg.cholesky(np.eye(len(s)) + s[:, None] * ZZ * s); cu, RZX = np.linalg.solve(L, s * Zy), np.linalg.solve(L, s[:, None] * ZX)
        A = XX - RZX.T @ RZX; b = np.linalg.solve(A, Xy - RZX.T @ cu); r2 = max(yy - cu @ cu - b @ (Xy - RZX.T @ cu), 1e-12)
        return 2 * np.log(np.diag(L)).sum() + np.linalg.slogdet(A)[1] + (n - p) * (1 + np.log(2 * np.pi * r2 / (n - p))), b, r2 / (n - p), A
    fits = [minimize(lambda t: solve(t)[0], np.array([a] * len(size)), method="Nelder-Mead", options={"xatol": 1e-6, "fatol": 1e-8, "maxiter": 2000}) for a in (.3, 3.0)]
    o = min(fits, key=lambda f: f.fun); _, b, s2, A = solve(o.x); se = np.sqrt(np.diag(np.linalg.inv(A)) * s2); z = b / se
    return {"converged": bool(o.success), "formula": formula, "random_effects": groups, "n_obs": n, "n_students": d.student_id_anon.nunique(), "n_prompts": d.prompt_id.nunique(), "variance_components": dict(zip(groups, [r4(t * t * s2) for t in o.x])) | {"residual": r4(s2)}, "reml_deviance": r4(o.fun), "note": note,
            "fixed_effects": {k: {"beta": r4(v), "se": r4(e), "p_value": float(2 * ss.norm.sf(abs(w)))} for k, v, e, w in zip(names, b, se, z)}}

def mixedlm(df):
    """RQ1, D11. df = pass1 moi he. |sai so band| ~ he + model + loai de, ngau nhien cheo hoc vien va de; kem do nhay P25 va P22-P24."""
    d = df.assign(abs_err=(df.rounded_band - df.human_rounded_band).abs(), task_type=df.prompt_id.map(TASK).fillna("khac"))
    def f(x):
        t = ["C(system_id, Treatment(reference='M3'))"] if x.system_id.nunique() > 1 else []
        t += [f"C({c})" for c in ("model_id", "task_type") if x[c].nunique() > 1]; return "abs_err ~ " + (" + ".join(t) or "1")
    p25 = d.prompt_id == "P25"; out = {"full_model": _fit(d, f(d), d.prompt_id.nunique() > 1), "prompt_imbalance_sensitivity": {}}
    for k, x in (("P25_only", d[p25]), ("P22_to_P24", d[~p25])):
        if x.student_id_anon.nunique() > 2: out["prompt_imbalance_sensitivity"][k] = _fit(x, f(x), x.prompt_id.nunique() > 1)
    return out

def cost(df):
    n = lambda c: pd.to_numeric(df[c]); return {"mean_agent_calls_per_essay": r4(n("agent_calls").mean()), "mean_tokens_per_essay": r4(n("tokens_used").mean()), "total_calls": int(n("agent_calls").sum()), "total_tokens": int(n("tokens_used").sum()), "mean_latency_ms": r4(n("latency_ms").mean())}
