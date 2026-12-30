"""Lop kiem tra co nguoi: Layer 2 (12 cot), Layer 3 (19 cot, 2x2 Latin square) va phan tich (dac ta 2.2, 2.3)."""
import csv, hashlib, json, random, threading, time
from pathlib import Path
import numpy as np, pandas as pd
from . import CRIT, stats
from .data import ielts_round, load
from .evaluate import _fit, r4, stratum
L2 = ["record_id", "timestamp_utc", "auditor_id", "essay_id", "blind_system_code", "span_id", "criterion", "quote_status", "descriptor_status", "substring_match_auto", "notes", "row_sha256"]
L3 = ["trial_id", "timestamp_utc", "teacher_id", "period", "block_id", "condition", "essay_id", "tr_score", "cc_score", "lr_score", "gra_score", "teacher_raw_mean", "teacher_rounded_band", "ai_provisional_band", "override_action", "review_time_sec", "confidence_1_to_5", "notes", "row_sha256"]
SQUARE = {"T1": (("Block_A", "unaided_blind"), ("Block_B", "audit_card")), "T2": (("Block_A", "audit_card"), ("Block_B", "unaided_blind")), "T3": (("Block_B", "unaided_blind"), ("Block_A", "audit_card")), "T4": (("Block_B", "audit_card"), ("Block_A", "unaided_blind"))}
QUOTE = ("correct", "wrong"); DESC = ("consistent", "contradiction", "unsure"); PART = ("covered", "omitted")

def row_hash(row, cols): return hashlib.sha256("\x1f".join(str(row[c]) for c in cols[:-1]).encode()).hexdigest()

class Sheet:
    """CSV chi ghi them, moi dong co ma bam, ca tep co .sha256."""
    lock = threading.Lock()
    def __init__(self, path, cols):
        self.path, self.cols = Path(path), cols; self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists(): self.path.write_text(",".join(cols) + "\n", "utf-8", newline="")
    def rows(self): return list(csv.DictReader(self.path.open(encoding="utf-8", newline="")))
    def add(self, row, key):
        with self.lock:
            if any(all(str(r[k]) == str(row[k]) for k in key) for r in self.rows()): raise ValueError("Mục này đã được ghi trước đó")
            row = {**row, "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}; row["row_sha256"] = row_hash(row, self.cols)
            with self.path.open("a", encoding="utf-8", newline="") as f: csv.DictWriter(f, self.cols, lineterminator="\n").writerow(row)
            self.path.with_name(self.path.name + ".sha256").write_text(hashlib.sha256(self.path.read_bytes()).hexdigest() + "  " + self.path.name + "\n", "utf-8")
        return row

def verify_sheet(path, cols):
    path = Path(path); sig = path.with_name(path.name + ".sha256"); bad = []
    if not sig.exists() or sig.read_text("utf-8").split()[0] != hashlib.sha256(path.read_bytes()).hexdigest(): bad.append("ma bam ca tep khong khop")
    with path.open(encoding="utf-8", newline="") as f:
        for i, r in enumerate(csv.DictReader(f), 2):
            if row_hash(r, cols) != r["row_sha256"]: bad.append(f"dong {i} da bi sua")
    return bad

def pick_layer2(meta, n=36, seed=20261229):
    """30-40 bai test, chia theo vung band ty le voi tap test (phan du lon nhat)."""
    t = {e: stratum(ielts_round(sum(m["human"].values()) / 4)) for e, m in meta.items() if m["split"] == "test"}; g = {}
    for e, s in sorted(t.items()): g.setdefault(s, []).append(e)
    n = min(n, len(t)); q = {s: n * len(v) / len(t) for s, v in g.items()}; k = {s: int(x) for s, x in q.items()}
    for s in sorted(q, key=lambda s: k[s] - q[s])[: n - sum(k.values())]: k[s] += 1
    r = random.Random(seed); out = [e for s in sorted(g) for e in r.sample(g[s], k[s])]; r.shuffle(out); return out

def layer2_items(essays, spans, ids, systems, seed=20261229):
    """Moi muc la mot trich dan cua mot he, chi lo ma mu. Them moi ve de mot muc de gan nhan tay omitted_prompt_part."""
    r = random.Random(seed); code = [f"SYS_{c}" for c in "ABCDEFG"[: len(systems)]]; r.shuffle(code); key = dict(zip(systems, code)); E = {e.essay_id: e for e in essays}; items = []
    for e in ids:
        items += [{"essay_id": e, "blind_system_code": "PROMPT", "span_id": f"part_{p}", "criterion": "TR", "kind": "part", "text": d} for p, d in E[e].parts]; block = []
        for s in systems: block += [{"essay_id": e, "blind_system_code": key[s], "span_id": f"q{i:02d}", "kind": "quote", **q} for i, q in enumerate(spans.get(f"{s}|{e}", []))]
        r.shuffle(block); items += block
    return items, key

def schedule(ids, bands, seed=20261229):
    """Moi bai duoc cham dung 2 lan: mot lan mu, mot lan co the, boi hai giao vien khac nhau (tong 2 x N_esc luot, nhu dac ta).
    T1/T2 dung chung nua dau, T3/T4 dung chung nua sau; bai trai deu theo band tam."""
    ids = sorted(ids, key=lambda e: (bands[e], e)); ids = ids[: len(ids) // 4 * 4]; r = random.Random(seed); part = {(h, b): [] for h in (0, 1) for b in ("Block_A", "Block_B")}
    for i in range(0, len(ids), 4):
        slot = list(part); r.shuffle(slot)
        for s, e in zip(slot, ids[i:i + 4]): part[s].append(e)
    out = []
    for t, plan in SQUARE.items():
        for period, (block, cond) in enumerate(plan, 1):
            es = list(part[0 if t in ("T1", "T2") else 1, block]); r.shuffle(es); out += [{"trial_id": f"{t}_P{period}_{i:02d}", "teacher_id": t, "period": period, "block_id": block, "condition": cond, "essay_id": e} for i, e in enumerate(es, 1)]
    return out

def layer2_summary(path, key_path, omitted_pred=None):
    from .evaluate import omitted_prf
    bad = verify_sheet(path, L2)
    if bad: raise SystemExit(f"Layer 2 khong toan ven: {bad[:3]}")
    d = pd.read_csv(path, keep_default_na=False); name = {v: k for k, v in json.loads(Path(key_path).read_text("utf-8")).items()}; q, p = d[d.blind_system_code != "PROMPT"], d[d.blind_system_code == "PROMPT"]
    out = {name[c]: {"n": len(g), "wrong_quote_rate": r4((g.quote_status == "wrong").mean()), "contradiction_rate": r4((g.descriptor_status == "contradiction").mean()), "auto_vs_human_agreement": r4(((g.substring_match_auto.astype(str) == "True") == (g.quote_status == "correct")).mean())} for c, g in q.groupby("blind_system_code")}
    gold = {e: bool((g.descriptor_status == "omitted").any()) for e, g in p.groupby("essay_id")}
    return {"by_system": out, "omitted_prompt_part": omitted_prf(omitted_pred, gold) if omitted_pred else None, "n_essays_labelled": len(gold)}

def analyze_layer3(path, corpus):
    """time_mixedlm, error_mixedlm, muc giam thoi gian, QWK sau khi xem, ti le sua dung va sua nham. 'AI sai' = lech >= 1.0 band (cung nguong voi D08)."""
    bad = verify_sheet(path, L3)
    if bad: raise SystemExit(f"Layer 3 khong toan ven: {bad[:3]}")
    d = pd.read_csv(path); _, meta, _ = load(corpus); d["gold"] = [ielts_round(sum(meta[e]["human"].values()) / 4) for e in d.essay_id]; d["abs_err"] = (d.teacher_rounded_band - d.gold).abs(); d["ai_err"] = (d.ai_provisional_band - d.gold).abs()
    d["student_id_anon"], d["prompt_id"] = d.essay_id, "x"; rhs = "C(condition, Treatment(reference='unaided_blind')) + C(period)" + (" + C(teacher_id)" if d.teacher_id.nunique() > 1 else ""); g = {c: x for c, x in d.groupby("condition")}; A, U = g.get("audit_card"), g.get("unaided_blind")
    if A is None or U is None: raise SystemExit("Layer 3 can du ca hai dieu kien.")
    wrong, ok = A[A.ai_err >= 1 - 1e-9], A[A.ai_err < 1 - 1e-9]
    return {"n_trials": len(d), "n_essays": d.essay_id.nunique(), "cluster": "essay_id", "time_mixedlm": _fit(d, "review_time_sec ~ " + rhs, False), "error_mixedlm": _fit(d, "abs_err ~ " + rhs, False),
            "relative_time_reduction_pct": r4(100 * (U.review_time_sec.mean() - A.review_time_sec.mean()) / U.review_time_sec.mean()), "median_time_sec": {c: r4(x.review_time_sec.median()) for c, x in g.items()},
            "post_review_qwk": {c: r4(stats.qwk(x.gold.to_numpy(float), x.teacher_rounded_band.to_numpy(float))) for c, x in g.items()} | {"ai_alone": r4(stats.qwk(A.gold.to_numpy(float), A.ai_provisional_band.to_numpy(float)))},
            "ai_error_override_accuracy": r4((wrong.abs_err < wrong.ai_err).mean()) if len(wrong) else None, "n_ai_error": len(wrong), "ai_clean_false_override_rate": r4((ok.abs_err > ok.ai_err).mean()) if len(ok) else None, "n_ai_clean": len(ok)}
