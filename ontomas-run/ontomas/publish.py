"""Dung bang, log theo ten goc, goi the giao vien va doi chieu 3 chieu (dac ta 3.1, 3.3, 3.4). Chi doc log, khong goi model."""
import csv, json, re
from pathlib import Path
import numpy as np, pandas as pd
from . import CRIT, PASSES, SYSTEMS, calibrate, evaluate as ev, router
LONG = ["M0_1_SingleLLM", "M0_SelfConsistency", "M1_PlainJSON_MAS", "M2_OntoMAS_NoReview", "M3_EAP_OntoMAS", "P1_AutoSCORE", "P2_MATE"]; P1 = "pass1_t0"
V1 = "8c7191d5234a11b248cc94e118a6e670bd8d233ef7df387735c12a4c6caf7351"

def read_logs(out, mode):
    fs = sorted(Path(out).glob(f"log_{mode}_*.csv"))
    if not fs: raise SystemExit(f"Khong co log {mode} trong {out}")
    d = pd.concat([pd.read_csv(f, keep_default_na=False).assign(model_key=f.stem.split("_", 2)[2]) for f in fs], ignore_index=True)
    for c in (*CRIT, "raw_mean", "rounded_band", "predicted_trait_spread", *[f"human_{c}" for c in CRIT], "human_raw_mean", "human_rounded_band"): d[c] = pd.to_numeric(d[c], errors="coerce")
    return d

def check_complete(d, split, no_temperature=()):
    """Ke hoach giai doan 6: khong thieu dong, khong trung dong."""
    x = d[d.split == split]; dup = int(x.duplicated(["model_id", "system_id", "pass_id", "essay_id"]).sum()); n = x.essay_id.nunique(); miss = []
    for (m, s, p), g in x.groupby(["model_id", "system_id", "pass_id"]):
        if g.essay_id.nunique() != n: miss.append(f"{m} {s} {p}: {g.essay_id.nunique()}/{n}")
    return {"n_essays": n, "duplicates": dup, "incomplete_cells": miss, "mixed_corpus": x.corpus_sha256.nunique() > 1, "mixed_prompt": x.prompt_version.nunique() > 1}

def tables(d, split="test", B=2000, main=None, cvi=None, mode="mock", no_temp=(), gate_ok=False):
    x = d[d.split == split].reset_index(drop=True); models = sorted(x.model_id.unique()); main = [m for m in (main or models) if m in models] or models; pooled = lambda q: q[~((q.system_id == "M0") & q.model_id.isin(no_temp))]
    S, cost = {}, {}
    for s in LONG:
        g = x[x.system_long_id == s]
        if not len(g): continue
        S[s], cost[s] = {"by_model": {}}, ev.cost(g) | {"by_model": {m: ev.cost(g[g.model_id == m]) for m in models if len(g[g.model_id == m])}}
        for m in models:
            q = g[g.model_id == m]; p = q[q.pass_id == P1]
            if not len(p): continue
            h = ev.halo(p); fl = p[p.has_descriptor_contradiction.astype(str) != ""]
            S[s]["by_model"][m] = ev.agreement(p, B) | ev.stability(q) | {"unverified_quote_rate": ev.r4(p.has_unverified_quote.astype(str).eq("True").mean()), "initial_unverified_quote_rate": ev.r4((pd.to_numeric(p.initial_unverified_quote_count) > 0).mean()),
                "descriptor_contradiction_rate": ev.r4(fl.has_descriptor_contradiction.astype(str).eq("True").mean()) if len(fl) else None, "comp_spread_ge_1": h.get("comp_spread"), "halo_corr_inflation": h.get("halo_corr_inflation"),
                "p25_only": ev.agreement(p[p.prompt_id == "P25"], 0) if (p.prompt_id == "P25").sum() > 2 else None, "p22_to_p24": ev.agreement(p[p.prompt_id != "P25"], 0) if (p.prompt_id != "P25").sum() > 2 else None, "temperature_note": "M0 chay o nhiet do mac dinh, khong dua vao so sanh chinh" if s == "M0_SelfConsistency" and m in no_temp else ""}
    p1 = pooled(x[x.pass_id == P1]); m3 = x[x.system_id == "M3"]
    rq3 = {m: router.evaluate(m3[(m3.model_id == m) & (m3.pass_id == P1)], B)[0] for m in models if len(m3[(m3.model_id == m) & (m3.pass_id == P1)]) >= 5}
    pm = p1[p1.model_id.isin(main)]
    pw = {"mixedlm": ev.mixedlm(pm) if pm.student_id_anon.nunique() > 2 else None, "cochran_q_unverified_quotes": ev.cochran_mcnemar(pm, "has_unverified_quote"), "cochran_q_descriptor_contradictions": ev.cochran_mcnemar(pm, "has_descriptor_contradiction"),
          "cochran_by_model": {m: {k: ev.cochran_mcnemar(p1[p1.model_id == m], k) for k in ("has_unverified_quote", "has_descriptor_contradiction")} for m in models}, "router_rq3": rq3, "models_pooled": main,
          "cvi_rubric_validation": cvi or {"n_kus": 12, "n_experts": 0, "gate_threshold": .9, "gate_passed": False, "provenance": "pending_3_expert_panel"}}
    ab = {s: S[s] for s in ("M1_PlainJSON_MAS", "M2_OntoMAS_NoReview", "M3_EAP_OntoMAS") if s in S} | {"band_volatility_M3": {m: ev.volatility(m3[m3.model_id == m]) for m in models if len(m3[m3.model_id == m])}, "halo_M3_detail": {m: ev.halo(m3[(m3.model_id == m) & (m3.pass_id == P1)]) for m in models if len(m3[m3.model_id == m])}}
    v1 = V1 in set(x.corpus_sha256); pm = f"mock_{'v1' if v1 else 'v2'}_pretest" if mode == "mock" else "authentic_locked" if gate_ok and not v1 and split == "test" else f"live_{split}_exploratory"
    return {"schema_version": "2.1.0", "paper_mode": pm, "proposed_method": "M3_EAP_OntoMAS", "primary_metric": "qwk", "higher_is_better": True, "min_seeds": 1, "methods": [s for s in LONG if s in S], "summary_values": S, "pairwise_tests": pw, "ablation_variants": ab, "compute_cost": cost, "figures": {}}

def extension(d, B=2000):
    """Ket qua cua lop bo sung, de rieng khoi tables_locked.json: hieu chinh hoc tren dev, ap len test."""
    out = {}
    for m in sorted(d.model_id.unique()):
        q = d[(d.model_id == m) & (d.system_id == "M3") & (d.pass_id == P1)]; dev, test = q[q.split == "dev"], q[q.split == "test"]
        if len(dev) < 3: continue
        c = calibrate.learn(dev); out[m] = {"learned_on_dev": c} | ({"test_before_after": calibrate.compare(test, c["offset"], B)} if len(test) else {})
    return out

f3 = lambda v: "--" if v is None else f"{v:.3f}"
def tex(T):
    e = lambda s: str(s).replace("_", r"\_"); L = [f"% Sinh tu tables_locked.json | mode: {T['paper_mode']} | schema {T['schema_version']}"]
    def table(cap, lab, cols, rows): L.extend(["", r"\begin{table}[t]", r"\centering", rf"\caption{{{cap}}}", rf"\label{{{lab}}}", rf"\begin{{tabular}}{{ll{'c' * (len(cols) - 2)}}}", r"\toprule", " & ".join(cols) + r" \\", r"\midrule", *[" & ".join(r) + r" \\" for r in rows], r"\bottomrule", r"\end{tabular}", r"\end{table}"])
    it = [(m, s, v) for s in T["methods"] for m, v in T["summary_values"][s]["by_model"].items()]; it.sort(key=lambda t: t[0])
    table("RQ1: Human-AI agreement and perturbation stability.", "tab:rq1", ["Model", "System", "QWK", "MAE", "Pearson $r$", "Bias", "ICC(2,1)", r"$\mathrm{MAD}_{p5}$", r"$\mathrm{MAD}_{p6}$"], [[e(m), e(s)] + [f3(v.get(k)) for k in ("qwk", "mae", "pearson_r", "bias", "icc_2_1", "mad_pass5", "mad_pass6")] for m, s, v in it])
    table("RQ2: Unverified quotes, descriptor contradictions and spread preservation.", "tab:rq2", ["Model", "System", "Unverified", "Contradiction", r"$\mathrm{Comp}_{\mathrm{spread}}$", "Halo infl."], [[e(m), e(s)] + [f3(v.get(k)) for k in ("unverified_quote_rate", "descriptor_contradiction_rate", "comp_spread_ge_1", "halo_corr_inflation")] for m, s, v in it])
    table("RQ3: Selective escalation at a 20\\% referral budget.", "tab:rq3", ["Model", "Router", r"$\mathrm{AURC}_{HR}$", r"$\mathrm{AURC}_{MAE}$", "Sens", "Prec", "F1", "Hybrid MAE"],
          [[e(m), n, f3(r["aurc_high_risk"]), f3(r["aurc_residual_mae"])] + [f3(r["budgets"]["20%"][k]) for k in ("sensitivity", "precision", "f1", "hybrid_system_mae")] for m, q in T["pairwise_tests"]["router_rq3"].items() for n, r in q["routers"].items()])
    return "\n".join(L) + "\n"

def verify_three_way(folder, B=0):
    """Tinh lai tu CSV, so voi JSON, roi so tung chu so trong tex. Tra ve danh sach sai lech."""
    folder = Path(folder); T = json.loads((folder / "tables/tables_locked.json").read_text("utf-8")); bad = []
    d = pd.concat([pd.read_csv(f, keep_default_na=False) for f in sorted((folder / "experiments/logs").glob("*.csv"))], ignore_index=True)
    for s, v in T["summary_values"].items():
        for m, w in v["by_model"].items():
            q = d[(d.system_long_id == s) & (d.model_id == m)]; g = ev.agreement(q[q.pass_id == P1], 0) | ev.stability(q)
            bad += [f"{s} {m} {k}: json {w[k]} csv {g[k]}" for k in ("qwk", "mae", "pearson_r", "bias", "icc_2_1", "mad_pass5", "mad_pass6") if k in g and w.get(k) != g[k]]
    if (folder / "tables/tables_generated.tex").read_text("utf-8") != tex(T): bad.append("tables_generated.tex khac noi dung sinh tu JSON")
    return bad

ALLOWED = ("essay_id", "word_count", "paragraph_count", "provisional_scores", "provisional_raw_mean", "provisional_rounded_band", "prompt_part_coverage", "verified_spans", "shacl_flags_by_criterion", "triggered_ku_ids", "stage3_shifts", "unresolved_flag_count", "router_risk_score", "router_priority_tier", "escalation_triggers")
FORBIDDEN = ("cot", "chain_of_thought", "free_text_rationale", "persuasive_explanation", "reasoning_trace", "debate_transcript", "llm_explanation")
def sanitize(card):
    """Bo loc sanitize_cot_free_audit_card: chi giu 15 khoa, va dung han neu khoa cam nam o bat ky tang nao."""
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in FORBIDDEN: raise ValueError(f"khoa cam trong the: {k}")
                walk(v)
        elif isinstance(o, list): [walk(v) for v in o]
    walk(card); miss = set(ALLOWED) - set(card)
    if miss: raise ValueError(f"the thieu khoa {sorted(miss)}")
    return {k: card[k] for k in ALLOWED}

def build(out, dest, mode, split, cfgs, B=2000, cvi=None, gate_ok=False, figures=True, layer3=None):
    d = read_logs(out, mode); dest = Path(dest); L = dest / "experiments/logs"; T_ = dest / "tables"; [p.mkdir(parents=True, exist_ok=True) for p in (L, T_)]
    names = {c["model"]: c for c in cfgs.values()}; main = [m for m, c in names.items() if c["group"] == "main"]; nt = [m for m, c in names.items() if not c["temperature"]]
    comp = check_complete(d, split); T = tables(d, split, B, main, cvi, mode, nt, gate_ok); x = d[d.split == split]
    for s in LONG: x[x.system_long_id == s].drop(columns="model_key").to_csv(L / f"{s}.csv", index=False, encoding="utf-8")
    cards = []
    for f in sorted(Path(out).glob(f"audit_cards_{mode}_*.json")): cards += [{"model_key": f.stem.split("_", 3)[3], **sanitize(c)} for c in json.loads(f.read_text("utf-8"))["items"].values()]
    (L / "audit_app_bundle.json").write_text(json.dumps({"cot_free_enforced": True, "allowed_card_keys": ALLOWED, "mode": mode, "cards": cards}, ensure_ascii=False, indent=1), "utf-8")
    if figures:
        from .figures import draw_all
        T["figures"] = draw_all(T, dest / "figures")
    if layer3: T["pairwise_tests"]["layer3_crossover"] = layer3
    (T_ / "tables_locked.json").write_text(json.dumps(T, ensure_ascii=False, indent=1), "utf-8"); (T_ / "tables_generated.tex").write_text(tex(T), "utf-8", newline="\n")
    (T_ / "extension.json").write_text(json.dumps({"note": "Phan tich phu. Diem goc trong tables_locked.json la ket qua chinh.", "calibration": extension(d, B), "completeness": comp}, ensure_ascii=False, indent=1), "utf-8")
    return T, comp, verify_three_way(dest)
