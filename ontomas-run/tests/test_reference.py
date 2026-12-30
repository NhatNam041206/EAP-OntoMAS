"""Chay cac ham thong ke tren log goc cua du an va so voi tables_locked.json goc. Dat bien ONTOMAS_REF = thu muc 'Ket qua'. Khong co thi bo qua."""
import json, os
from pathlib import Path
import pandas as pd, pytest
from ontomas import evaluate as ev, router
D = Path(os.environ.get("ONTOMAS_REF", "khong co")); pytestmark = pytest.mark.skipif(not (D / "tables_locked.json").exists(), reason="khong co log goc")

@pytest.fixture(scope="module")
def ref():
    df = pd.concat([pd.read_csv(f) for f in sorted(D.glob("*.csv")) if len(pd.read_csv(f, nrows=1).columns) == 37]); return df, json.loads((D / "tables_locked.json").read_text("utf-8"))
def test_every_summary_number(ref):
    df, T = ref; assert len(T["summary_values"]) == 7; n = 0
    for s, R in T["summary_values"].items():
        d = df[df.system_long_id == s]; p = d[d.pass_id == "pass1_t0"]; a = ev.agreement(p, 0) | {"unverified_quote_rate": ev.r4(p.has_unverified_quote.mean()), "descriptor_contradiction_rate": ev.r4(p.has_descriptor_contradiction.mean())}
        g = d[d.model_id.str.startswith("gpt")]; h = ev.halo(g[g.pass_id == "pass1_t0"]); b = ev.stability(g) | {"comp_spread_ge_1": h["comp_spread"], "halo_corr_inflation": h["halo_corr_inflation"]}
        for k, v in R.items():
            if k != "qwk_ci_95": assert (b if k in b else a)[k] == v, (s, k); n += 1
    assert n == 7 * 12
def test_cochran_mcnemar(ref):
    df, T = ref; p = df[df.pass_id == "pass1_t0"]
    for c in ("unverified_quote", "descriptor_contradiction"):
        a, R = ev.cochran_mcnemar(p, f"has_{c}"), T["pairwise_tests"][f"cochran_q_{c}s"]; assert a["cochran_q"] == R["cochran_q"] and a["rates"] == R["rates"]
        for x, y in zip(a["pairwise_mcnemar_holm"], R["pairwise_mcnemar_holm"]): assert (x["n_ref0_comp1"], x["n_ref1_comp0"]) == (y["n_ref0_comp1"], y["n_ref1_comp0"]) and abs(x["p_holm"] - y["p_holm"]) < 1e-4
def test_halo_volatility_router_coefficients(ref):
    df, T = ref; g = df[(df.system_id == "M3") & df.model_id.str.startswith("gpt")]; p = g[g.pass_id == "pass1_t0"]; A = T["ablation_variants"]; h, v = ev.halo(p), ev.volatility(g)
    assert all(h[k] == A["halo_M3_detail"][k] for k in h if k != "jagged_ge_2_cases") and all(v[s][k] == A["band_volatility_M3"][s][k] for s in v for k in v[s])
    o, R = router.evaluate(p, 0)[0], T["pairwise_tests"]["router_rq3"]; assert o["high_risk_prevalence"] == R["high_risk_prevalence"]
    for x, y in zip(o["r2_odds_ratios"], R["r2_odds_ratios"]): assert x["feature"] == y["feature"] and abs(x["coef"] - y["coef"]) < 2e-3 and abs(x["se"] - y["se"]) < 2e-3
def test_mixedlm_fixed_effects(ref):
    df, T = ref; m, R = ev.mixedlm(df[df.pass_id == "pass1_t0"]), T["pairwise_tests"]["mixedlm"]
    for k, v in m["full_model"]["fixed_effects"].items():
        if "system_id" in k or "model_id" in k: assert abs(v["beta"] - R["full_model"]["fixed_effects"][k]["beta"]) < 1e-3
