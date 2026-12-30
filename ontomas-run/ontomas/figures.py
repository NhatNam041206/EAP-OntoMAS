"""5 hinh cua bai bao, 300 DPI. Hinh 3-5 chi ve so co trong tables_locked.json; che do gia lap duoc ghi ngay tren hinh."""
from pathlib import Path
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, numpy as np
C = ["#257de0", "#f47230", "#00b894"]; INK, INK2, GRID, MUTE = "#191919", "#666666", "#e4e4e4", "#b5b5b5"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": MUTE, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2, "text.color": INK, "axes.spines.top": False, "axes.spines.right": False, "axes.titlesize": 10, "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.axisbelow": True})
SHORT = {"M0_1_SingleLLM": "M0-1", "M0_SelfConsistency": "M0", "M1_PlainJSON_MAS": "M1", "M2_OntoMAS_NoReview": "M2", "M3_EAP_OntoMAS": "M3", "P1_AutoSCORE": "P1", "P2_MATE": "P2"}

def _save(fig, p, T=None):
    if T and T["paper_mode"] != "authentic_locked": fig.text(.995, -.05, f"NOT FINAL: {T['paper_mode']}", ha="right", va="bottom", fontsize=8, color="#dc3c3d", weight="bold")
    fig.savefig(p, dpi=300, facecolor="white", bbox_inches="tight", pad_inches=.15); plt.close(fig); return "figures/" + Path(p).name

def _boxes(fig, ax, boxes, arrows):
    ax.axis("off"); ax.set_xlim(-1, 101); ax.set_ylim(0, 100)
    for x, y, w, h, head, body, hi in boxes:
        ax.add_patch(plt.Rectangle((x, y), w, h, fc="#eaf3fe" if hi else "white", ec=C[0] if hi else MUTE, lw=1.3)); ax.text(x + w / 2, y + h - 3, head, ha="center", va="top", weight="bold", fontsize=9); ax.text(x + w / 2, y + h - 11, body, ha="center", va="top", fontsize=8, color=INK2, linespacing=1.4)
    for a, b, t in arrows:
        ax.annotate("", b, a, arrowprops=dict(arrowstyle="-|>", color=INK2, lw=1.1, shrinkA=0, shrinkB=0))
        if t: ax.text((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + 1.5, t, ha="center", fontsize=7, color=INK2, backgroundcolor="white")

def fig1(p):
    fig, ax = plt.subplots(figsize=(9, 3.5))
    _boxes(fig, ax, [(1, 55, 29, 40, "Construct", "IELTS Task 2 descriptors\nTR, CC, LR, GRA\n12 knowledge units\n(CommonKADS, ECD)", 0), (36, 55, 28, 40, "Evidence", "OWL 2 classes\nVerbatim quotes, NFC check\nPROV-O lineage", 0), (70, 55, 29, 40, "Constraint", "SHACL, closed world\nRules apply from band 7\nSame-trait review only", 0),
        (18, 5, 29, 36, "Scoring claim", "Four isolated trait scores\nMean, IELTS rounding\n(Kane: scoring inference)", 1), (53, 5, 29, 36, "Use claim", "CoT-free audit card\nRisky essays go to a teacher\n(Kane: use inference)", 1)],
        [((30, 75), (36, 75), ""), ((64, 75), (70, 75), ""), ((84, 55), (67, 41), ""), ((50, 55), (36, 41), ""), ((47, 23), (53, 23), "")]); return _save(fig, p)

def fig2(p):
    fig, ax = plt.subplots(figsize=(11, 3.4)); y, h = 48, 42
    _boxes(fig, ax, [(0, y, 13, h, "Input", "Essay\nPrompt parts\nNo human scores", 0), (17, y, 18, h, "Stage 1", "Extract quotes, flags\nExact match (NFC)\nAt most 1 repair\nFreeze evidence", 1), (39, y, 18, h, "Stage 2", "4 isolated scorers\nTR, CC, LR, GRA\nOwn evidence only", 1), (61, y, 18, h, "Stage 3", "12 SHACL rules\nFlag: same-trait review\nNo flag: score kept", 1), (83, y, 17, h, "Stage 4", "Mean, rounding\n15-key audit card", 1), (61, 4, 18, 28, "Router R0, R1, R2", "15, 20, 25, 30%\nof essays", 0), (83, 4, 17, 28, "Teacher", "Final decision\non risky essays", 0)],
        [((13, y + 21), (17, y + 21), ""), ((35, y + 21), (39, y + 21), ""), ((57, y + 21), (61, y + 21), ""), ((79, y + 21), (83, y + 21), ""), ((88, y), (74, 32), ""), ((79, 18), (83, 18), "")]); return _save(fig, p)

def _dots(ax, T, key, title, xl, zero=False):
    ms = T["methods"]; models = sorted({m for s in ms for m in T["summary_values"][s]["by_model"]}); multi = len(models) > 1; y = np.arange(len(ms))[::-1]
    for i, s in zip(y, ms):
        v = [T["summary_values"][s]["by_model"][m].get(key) for m in models if m in T["summary_values"][s]["by_model"]]; v = [q for q in v if q is not None]
        if not v: ax.text(.02, i, "no data", transform=ax.get_yaxis_transform(), va="center", fontsize=7.5, color=INK2); continue
        c = C[0] if s.startswith("M3") else MUTE
        if multi: ax.plot([min(v), max(v)], [i, i], color=c, lw=2, zorder=1, alpha=.6); ax.scatter(v, [i] * len(v), s=26, color=c, edgecolor="white", linewidth=.8, zorder=2)
        else: ax.barh(i, v[0], height=.5, color=c)
        ax.annotate(f"{np.median(v):.2f}", (max(v + [0]), i), xytext=(6, 0), textcoords="offset points", va="center", fontsize=7.5, color=INK)
    ax.set_yticks(y, [SHORT[s] for s in ms]); ax.set_title(title); ax.set_xlabel(xl + (" (dot: one model, number: median)" if multi else "")); ax.grid(axis="x", color=GRID, lw=.7); ax.margins(x=.14); ax.tick_params(length=0)
    if zero: ax.axvline(0, color=INK2, lw=.9)

def fig3(T, p):
    fig, a = plt.subplots(1, 3, figsize=(12, 3.8))
    _dots(a[0], T, "icc_2_1", "A. Repeatability, passes 1-4", "ICC(2,1)"); _dots(a[1], T, "mad_pass5", "B. Order and anchor change", "MAD, band"); _dots(a[2], T, "mad_pass6", "C. Paraphrased prompt", "MAD, band"); fig.tight_layout(w_pad=2.5); return _save(fig, p, T)

def fig4(T, p):
    fig, a = plt.subplots(1, 3, figsize=(12.5, 4)); _dots(a[0], T, "comp_spread_ge_1", "A. Spread compression (spread >= 1)", "Human minus system spread", True)
    vol = T["ablation_variants"]["band_volatility_M3"]; st = ["low_below_55", "intermediate_55_65", "high_70_plus"]
    for j, (k, lab) in enumerate((("pass1_mae", "MAE, pass 1"), ("mean_within_essay_sd", "Within-essay SD"))):
        v = [[q[s][k] for q in vol.values() if s in q and q[s][k] is not None] for s in st]; m = [np.median(q) if q else 0 for q in v]; b = a[1].bar(np.arange(3) + (j - .5) * .36, m, .33, color=C[j], label=lab)
        for r, q, z in zip(b, v, m): a[1].annotate(f"{z:.2f}" if q else "no data", (r.get_x() + r.get_width() / 2, z), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=7.5)
    a[1].set_xticks(range(3), ["Below 5.5", "5.5 to 6.5", "7.0 and above"]); a[1].set_title("B. M3 error and volatility by band"); a[1].set_ylabel("Band (median of models)"); a[1].legend(frameon=False, fontsize=7.5, loc="upper right"); a[1].grid(axis="y", color=GRID, lw=.7); a[1].margins(y=.22); a[1].tick_params(length=0)
    y = np.arange(len(T["methods"]))[::-1]
    for j, (k, lab) in enumerate((("unverified_quote_rate", "Unverified quote"), ("descriptor_contradiction_rate", "Descriptor contradiction"))):
        v = [[q[k] for q in T["summary_values"][s]["by_model"].values() if q.get(k) is not None] for s in T["methods"]]; a[2].barh(y - (j - .5) * .36, [np.median(q) if q else 0 for q in v], .33, color=C[j], label=lab)
    a[2].set_yticks(y, [SHORT[s] for s in T["methods"]]); a[2].set_xlim(0, 1); a[2].set_title("C. Evidence integrity"); a[2].set_xlabel("Share of essays (median of models)"); a[2].legend(frameon=False, fontsize=7.5, loc="upper center", bbox_to_anchor=(.5, -.17), ncol=2); a[2].grid(axis="x", color=GRID, lw=.7); a[2].tick_params(length=0)
    fig.tight_layout(w_pad=2.5); return _save(fig, p, T)

def fig5(T, p):
    q = T["pairwise_tests"]["router_rq3"]; main = [m for m in T["pairwise_tests"]["models_pooled"] if m in q] or list(q); fig, a = plt.subplots(1, 2, figsize=(12, 4.2))
    if not main: [ax.text(.5, .5, "no data", ha="center") for ax in a]; return _save(fig, p, T)
    r = q[main[0]]
    for (n, s), c, w in zip(r["routers"].items(), (MUTE, C[1], C[0]), ("--", "-", "-")): a[0].plot(s["curve_coverage"], s["curve_selective_risk"], w, color=c, lw=2, label=f"{n}, AURC {s['aurc_high_risk']:.3f}")
    [a[0].axvline(1 - b, color=GRID, lw=1, zorder=0) for b in (.15, .2, .25, .3)]; a[0].set_ylim(0, 1); a[0].set_xlabel("Share of essays scored without a teacher"); a[0].set_ylabel("High-risk share among them"); a[0].set_title(f"A. Risk and coverage, {main[0]}"); a[0].legend(frameon=False, fontsize=8, loc="lower right"); a[0].grid(axis="y", color=GRID, lw=.7)
    o = r["r2_odds_ratios"]
    if o:
        y = np.arange(7)[::-1]; a[1].hlines(y, [f["ci_95_low"] for f in o], [f["ci_95_high"] for f in o], color=C[0], lw=2); a[1].scatter([f["odds_ratio"] for f in o], y, s=42, color=C[0], edgecolor="white", zorder=3); a[1].axvline(1, color=INK2, lw=.9); a[1].set_xscale("log"); a[1].set_yticks(y, [f["feature"].replace("_", " ") for f in o]); a[1].grid(axis="x", color=GRID, lw=.7)
        a[1].xaxis.set_major_locator(matplotlib.ticker.LogLocator(subs=(1, 2, 5))); a[1].xaxis.set_major_formatter(matplotlib.ticker.FormatStrFormatter("%g")); a[1].xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    a[1].set_title(f"B. R2 features (exploratory, {r['events_per_feature']:.1f} events per feature)"); a[1].set_xlabel("Odds ratio per SD, Wald 95% CI, log scale"); fig.tight_layout(w_pad=2.5); return _save(fig, p, T)

def draw_all(T, folder):
    f = Path(folder); f.mkdir(parents=True, exist_ok=True)
    return {"fig1_theoretical_framework": fig1(f / "fig1_theoretical_framework.png"), "fig2_ontomas_workflow": fig2(f / "fig2_ontomas_workflow.png"), "fig3_perturbation_stability": fig3(T, f / "fig3_perturbation_stability.png"), "fig4_halo_and_volatility": fig4(T, f / "fig4_halo_and_volatility.png"), "fig5_risk_coverage_and_hitl": fig5(T, f / "fig5_risk_coverage_and_hitl.png")}
