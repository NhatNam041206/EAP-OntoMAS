"""Tham dinh noi dung 12 KU (dac ta 1.4, 2.2). Dau vao: CSV expert_id, ku_id, round (1|2), relevance (1-4)."""
import csv, json, sys
from collections import defaultdict
from math import comb
from pathlib import Path

def evaluate(rows, ku_ids, gate=.90):
    R = defaultdict(dict)
    for r in rows:
        v, k = int(r["relevance"]), (int(r["round"]), r["ku_id"])
        if not 1 <= v <= 4 or r["ku_id"] not in ku_ids or k[0] not in (1, 2): raise ValueError(f"dong sai: {r}")
        if r["expert_id"] in R[k]: raise ValueError(f"trung phieu: {r}")
        R[k][r["expert_id"]] = v
    ex1 = {e for (rd, _), v in R.items() if rd == 1 for e in v}
    if len(ex1) < 3: raise ValueError("can it nhat 3 chuyen gia")
    if any(set(R[1, k]) != ex1 for k in ku_ids): raise ValueError("vong 1 phai du moi chuyen gia cho ca 12 KU")
    def summary(rd):
        items = []
        for k in ku_ids:
            v = R.get((2, k)) if rd == 2 and (2, k) in R else R[1, k]  # KU khong sua o vong 2 giu diem vong 1
            n, a = len(v), sum(x >= 3 for x in v.values()); i, pc = a / n, comb(n, a) * .5 ** n; items.append({"ku_id": k, "n_experts": n, "i_cvi": round(i, 4), "modified_kappa": round((i - pc) / (1 - pc), 4)})
        return {"s_cvi_ave": round(sum(x["i_cvi"] for x in items) / len(items), 4), "s_cvi_ua": round(sum(x["i_cvi"] == 1 for x in items) / len(items), 4), "mean_modified_kappa": round(sum(x["modified_kappa"] for x in items) / len(items), 4), "items": items}
    r1 = summary(1); last = summary(2) if any(k[0] == 2 for k in R) else r1
    return {"n_kus": len(ku_ids), "n_experts": len(ex1), "round1_s_cvi_ave": r1["s_cvi_ave"], "round1_s_cvi_ua": r1["s_cvi_ua"], **{k: last[k] for k in ("s_cvi_ave", "s_cvi_ua", "mean_modified_kappa")}, "gate_threshold": gate, "gate_passed": last["s_cvi_ave"] >= gate, "items": last["items"]}

def from_file(path):
    from .rules import KUS
    return evaluate(list(csv.DictReader(Path(path).open(encoding="utf-8-sig"))), list(KUS))
