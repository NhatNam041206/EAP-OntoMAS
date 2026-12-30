"""R3, lop kiem tra bo sung (KHONG co trong dac ta): dem loi bang LanguageTool, khong dung AI, de tim bai AI cham LR va GRA thap bat thuong.
Khong sua diem cua M3. Trong so hoc tu ELLIPSE (CC BY 4.0), khong dung diem nguoi cham cua du an."""
import csv, hashlib, json, math, re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
WEIGHTS = Path(__file__).resolve().parent.parent / "rules" / "r3_weights.json"; LT = "6.8"
FAST = {"pipelineCaching": True, "maxPipelinePoolSize": 8, "pipelineExpireTimeInSeconds": 3600, "maxSpellingSuggestions": 1}  # giu bo phan tich giua cac bai, nhanh khoang 10 lan, khong doi ket qua
SKIP = ("TYPOGRAPHY", "STYLE", "REDUNDANCY", "PLAIN_ENGLISH", "REPETITIONS_STYLE")  # trinh bay va van phong, khong phai loi
FEATS = ("spelling_per_100_log", "grammar_per_100_log", "ttr_50", "long_words_pct", "sentence_len_log")  # khong dung do dai bai: mo ta LR va GRA khong cham do dai
sha = lambda t: hashlib.sha256(t.encode()).hexdigest()[:16]

def spans(matches):  # chinh ta = nhom TYPOS cua LanguageTool; con lai (ngu phap, dau cau, viet hoa, nham tu) = ngu phap
    return {(m.offset, m.error_length, m.category == "TYPOS") for m in matches if m.category not in SKIP}

def count(texts, workers=4):
    """{id: van ban} -> {id: (chinh ta, ngu phap)}. Chi tinh loi khi ca tieng Anh My va Anh Anh deu bao. May chu LanguageTool chay tren chinh may nay, bai khong gui di dau."""
    try: import language_tool_python as L
    except ImportError: raise SystemExit("Chua co LanguageTool. Chay: pip install language_tool_python (can Java 17 tro len)")
    ids, found = list(texts), []
    with L.LanguageTool("en-US", language_tool_download_version=LT, config=FAST) as t:  # khong truyen remote_server: khong bao gio dung may chu cong cong
        if t.is_remote or not re.match(r"http://(127\.0\.0\.1|localhost|\[::1\]):", t.url): raise SystemExit("LanguageTool khong chay tren may nay, dung lai de khong gui bai ra ngoai.")
        for lang in ("en-US", "en-GB"):
            t.language = lang
            with ThreadPoolExecutor(workers) as ex: found.append(list(ex.map(lambda i: spans(t.check(texts[i])), ids)))
    return {i: (sum(s[2] for s in a & b), sum(not s[2] for s in a & b)) for i, a, b in zip(ids, *found)}

def cached(texts, path):
    path = Path(path); old = {r["essay_id"]: r for r in csv.DictReader(path.open(encoding="utf-8"))} if path.exists() else {}
    ok = {i: (int(old[i]["spelling"]), int(old[i]["grammar"])) for i, t in texts.items() if i in old and old[i]["text_sha"] == sha(t) and old[i]["lt"] == LT}; new = {i: t for i, t in texts.items() if i not in ok}
    if new:
        ok.update(count(new)); path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as f: w = csv.writer(f); w.writerow(["essay_id", "text_sha", "lt", "spelling", "grammar"]); w.writerows([r[k] for k in ("essay_id", "text_sha", "lt", "spelling", "grammar")] for i, r in old.items() if i not in texts); w.writerows([i, sha(t), LT, *ok[i]] for i, t in texts.items())  # giu bai cua lan dem truoc
    return ok

def features(text, spelling, grammar):
    w = re.findall(r"[a-z']+", text.lower().replace("’", "'")); n = max(1, len(w)); ttr = np.mean([len(set(w[k:k + 50])) / min(50, n) for k in range(max(1, n - 49))])
    return [math.log1p(100 * spelling / n), math.log1p(100 * grammar / n), float(ttr), 100 * sum(len(x) >= 7 for x in w) / n, math.log(max(1, n / max(1, len(re.findall(r"[.!?]+", text)))))]

def ridge(X, y, lam=5.0):
    m, s = X.mean(0), X.std(0); Z = (X - m) / s; return {"mean": m.tolist(), "std": s.tolist(), "coef": np.linalg.solve(Z.T @ Z + lam * np.eye(Z.shape[1]), Z.T @ (y - y.mean())).tolist(), "intercept": float(y.mean())}

def predict(w, X): return w["intercept"] + (np.asarray(X, float) - w["mean"]) / w["std"] @ np.array(w["coef"])

def tool_score(texts, counts, weights=None):
    """Trung binh hai diem Vocabulary va Grammar du doan, thang 1 den 5 cua ELLIPSE. Chi dung de so thu tu, khong phai band IELTS."""
    w = weights or json.loads(WEIGHTS.read_text("utf-8")); X = np.array([features(texts[i], *counts[i]) for i in texts]); return dict(zip(texts, (predict(w["Vocabulary"], X) + predict(w["Grammar"], X)) / 2))

def learn_scale(tool, ai):  # hoc tren dev, khoa lai truoc khi chay test
    t, a = np.asarray(tool, float), np.asarray(ai, float); return {"n_dev": len(t), "tool_mean": float(t.mean()), "tool_std": float(t.std()), "ai_mean": float(a.mean()), "ai_std": float(a.std())}

def r3(tool, ai, s):
    """Duong = cong cu thay bai tot hon AI thay (don vi: do lech chuan). ai = trung binh LR va GRA cua AI."""
    z = lambda v, m, d: (np.asarray(v, float) - m) / (d or 1.0); return z(tool, s["tool_mean"], s["tool_std"]) - z(ai, s["ai_mean"], s["ai_std"])

def load_scale(path):
    d = json.loads(Path(path).read_text("utf-8")); now = hashlib.sha256(WEIGHTS.read_bytes()).hexdigest()
    if d["weights_sha256"] != now: raise SystemExit("Trong so R3 da doi sau khi hoc thang tren dev. Chay lai r3 --split dev.")
    return d

def risk(essays, counts, ai, scale):
    """essays: {id: van ban}, ai: {id: (LR, GRA)} -> {id: R3}. Khong am: cong cu khong cao hon AI thi khong bao gi."""
    ids = [i for i in ai if i in counts]; t = tool_score({i: essays[i] for i in ids}, counts); return {i: max(0.0, float(v)) for i, v in zip(ids, r3([t[i] for i in ids], [sum(ai[i]) / 2 for i in ids], scale))}

def cmd_r3(a):
    """So R3 voi R0, R1, R2 cua dac ta. dev: hoc thang va luu lai. test: chi dung thang da luu, khong hoc them."""
    import pandas as pd
    from . import CRIT, router, stats
    from .data import load
    E, _, _ = load(a.corpus); L = pd.concat([pd.read_csv(p) for p in sorted(Path(a.out).glob(f"log_{a.mode}_*.csv"))] or [pd.DataFrame({"system_id": []})]); L = L[L.system_id == "M3"]
    if len(L): L = L[(L.split == a.split) & (L.pass_id == "pass1_t0") & L.human_TR.notna()]
    if not len(L): raise SystemExit(f"Chua co log M3 cua {a.split} trong {a.out}.")
    ids = set(L.essay_id); T = {e.essay_id: e.text for e in E if e.essay_id in ids}; N = cached(T, a.counts); tool = tool_score(T, N); sp = Path(a.scale)
    if a.split == "dev":
        S = {"weights_sha256": hashlib.sha256(WEIGHTS.read_bytes()).hexdigest(), "languagetool": LT, "models": {m: learn_scale([tool[i] for i in d.essay_id], d[["LR", "GRA"]].mean(axis=1)) for m, d in L.groupby("model_id")}}; sp.parent.mkdir(parents=True, exist_ok=True); sp.write_text(json.dumps(S, indent=1), "utf-8")
    elif not sp.exists(): raise SystemExit("Chua co thang R3 hoc tu dev. Chay r3 --split dev truoc.")
    S = load_scale(sp)["models"]; b = a.budget; O = [f"# R3 tren {a.split}, che do {a.mode}", ""] + (["**Diem gia lap, khong duoc dung de ket luan.**", ""] if a.mode == "mock" else [])
    O += [f"R3 la phan bo sung, khong co trong dac ta va khong doi diem M3. Muc chuyen {b:.0%}. Dong hang tinh theo gia tri trung binh.", "", "| Model | Cach chon | Bai chuyen | Bat bai AI thap tu 1 band | Bat bai rui ro cao (D08) | MAE con lai | AURC rui ro cao |", "|---|---|---|---|---|---|---|"]
    for m, d in L.groupby("model_id"):
        if m not in S: O.append(f"| {m} | chua hoc thang tren dev | | | | | |"); continue
        d = d.reset_index(drop=True); hi = router.high_risk(d); low = (d.human_rounded_band - d.rounded_band >= 1 - 1e-9).to_numpy(int); err = (d.rounded_band - d.human_rounded_band).abs().to_numpy(float)
        q = risk(T, N, dict(zip(d.essay_id, zip(d.LR, d.GRA))), S[m]); v = np.array([q[i] for i in d.essay_id]); r1 = np.array([stats.r1_score({k: str(x) for k, x in r.items()}) for r in d.to_dict("records")])
        ways = {"Ngau nhien": np.zeros(len(d)), "R1": r1, "R3": v, "R1 roi R3": r1 * 100 + v, "Tot nhat co the": err}
        if len(d) >= 20: ways["R2"] = router.r2_oof(router.features(d), hi, d.student_id_anon.to_numpy())
        for n in ("Ngau nhien", "R1", "R2", "R3", "R1 roi R3", "Tot nhat co the"):
            if n in ways: s = ways[n]; x, y = router.at_budget(s, low, err, b), router.at_budget(s, hi, err, b); O.append(f"| {m} | {n} | {x['n_escalated']} | {x['tp_high_risk']:.1f} / {low.sum()} | {y['tp_high_risk']:.1f} / {hi.sum()} | {y['hybrid_system_mae']:.3f} | {router.aurc(s, hi)[0]:.3f} |")
    p = Path(a.out) / f"bao_cao_r3_{a.mode}_{a.split}.md"; p.write_text("\n".join(O) + "\n", "utf-8"); print("\n".join(O)); print(p)
