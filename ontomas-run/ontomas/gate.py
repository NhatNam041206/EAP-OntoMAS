"""Cong du lieu (dac ta 1.2, A1) va khoa cau hinh (ke hoach giai doan 5)."""
import hashlib, json, time
from collections import defaultdict
from pathlib import Path
import numpy as np
from . import CRIT, prompts, stats
from .data import clean, count_paragraphs, ielts_round
ROOT = Path(__file__).resolve().parent.parent
KEYS = {"essay_id", "student_id_anon", "split", "prompt_id", "prompt_text", "prompt_parts", "essay_text", "word_count", "paragraph_count", "human_scores", "rater_scores", "strata_flags", "provenance"}

def check_corpus(path):
    """Tra ve danh sach (muc, dat, ghi chu). Nhom A1 ap dung cho moi ban; nhom V2 la 5 dieu kien cua ban v2."""
    path = Path(path); raw = path.read_bytes(); recs = [json.loads(l) for l in raw.decode("utf-8").splitlines() if l.strip()]; sha = hashlib.sha256(raw).hexdigest(); out = []
    add = lambda k, ok, note="": out.append((k, bool(ok), note)); sig = path.with_name(path.name + ".sha256")
    signed = sig.exists() and sig.read_text("utf-8").split()[0].lower() == sha
    add("A1 chu ky sha256" if sig.exists() else "V2 chu ky sha256", signed, sha if sig.exists() else f"khong co file .sha256; ma bam tinh duoc: {sha}")
    add("A1 du 13 khoa, khong rong", all(KEYS <= set(r) and all(r[k] is not None for k in KEYS) for r in recs)); add("A1 essay_id khong trung", len({r["essay_id"] for r in recs}) == len(recs), f"{len(recs)} bai")
    who = defaultdict(set); [who[r["student_id_anon"]].add(r["split"]) for r in recs]; bad = [s for s, v in who.items() if len(v) > 1]; add("A1 hoc vien khong nam o ca dev va test", not bad, f"trung: {len(bad)}")
    add("A1 dev 30, test 120", [sum(r["split"] == s for r in recs) for s in ("dev", "test")] == [30, 120])
    add("A1 diem la so nguyen 0-9", all(type(r["human_scores"][c]) is int and 0 <= r["human_scores"][c] <= 9 for r in recs for c in CRIT))
    wc = [r["essay_id"] for r in recs if len(clean(r["essay_text"]).split()) != r["word_count"]]; add("A1 word_count khop", not wc, f"lech {len(wc)} bai")
    ov = [r["essay_id"] for r in recs if ielts_round(sum(r["human_scores"][c] for c in CRIT) / 4) != r["human_scores"].get("overall")]; add("A1 overall khop quy tac lam tron", not ov, f"lech {len(ov)} bai (pipeline luon tinh lai tu 4 tieu chi)")
    pc = [count_paragraphs(clean(r["essay_text"])) for r in recs]; add("V2.1 co ngat doan \\n\\n va paragraph_count khop", max(pc) > 1 and all(a == r["paragraph_count"] for a, r in zip(pc, recs)), f"{sum(p == 1 for p in pc)}/{len(pc)} bai chi co 1 doan")
    add("V2.1 van ban da NFC", all(clean(r["essay_text"]) == r["essay_text"] for r in recs)); rs = [r["rater_scores"] for r in recs]; two = all({"rater_1", "rater_2", "adjudicated"} <= set(x) for x in rs)
    add("V2.2 hai nguoi cham va co adjudicated", two, "" if two else f"khoa hien co: {sorted(set().union(*rs))}")
    if two:
        mean = lambda s: ielts_round(sum(s[c] for c in CRIT) / 4)
        need = [bool(max(*(abs(x["rater_1"][c] - x["rater_2"][c]) for c in CRIT), abs(mean(x["rater_1"]) - mean(x["rater_2"]))) > 1.0) for x in rs]
        miss = sum(n and not x["adjudicated"] for n, x in zip(need, rs)); add("V2.2 moi bai lech > 1.0 band da co trong tai", miss == 0, f"thieu {miss}")
        add("V2.3 QWK hai nguoi cham", True, f"{stats.qwk([mean(x['rater_1']) for x in rs], [mean(x['rater_2']) for x in rs]):.3f}")
    else: add("V2.3 QWK hai nguoi cham", False, "chi co mot nguoi cham")
    def strata(r):
        v = [r["human_scores"][c] for c in CRIT]; b = ielts_round(sum(v) / 4); s = max(v) - min(v); f = r["strata_flags"]
        return f["trait_spread"] == s and f["is_jagged_l2"] == (s >= 2) and f["band_stratum"] == ("low_below_55" if b < 5.5 else "intermediate_55_65" if b <= 6.5 else "high_70_plus")
    bad = [r["essay_id"] for r in recs if not strata(r)]; add("V2.4 strata_flags khop diem", not bad, f"lech {len(bad)} bai"); add("V2.5 khac ban v1", sha != "8c7191d5234a11b248cc94e118a6e670bd8d233ef7df387735c12a4c6caf7351")
    return out

def config_hash(prompt, model_file, models, offsets=None):
    """Ma bam cua moi thu co the lam doi diem: code, luat, prompt, tham so model, muc hieu chinh."""
    h = hashlib.sha256(); files = {}
    for p in sorted([*(ROOT / "ontomas").glob("*.py"), *(ROOT / "rules").glob("*")]):
        if p.name in ("rules.py", "systems.py", "prompts.py", "llm.py", "data.py", "graph.py", "__init__.py") or p.parent.name == "rules": files[p.name] = hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    files[f"prompts/{prompt}"] = prompts.sha(prompt)
    cfg = json.loads(Path(model_file).read_text("utf-8")); body = {"files": files, "prompt": prompt, "models": {m: cfg[m] for m in sorted(models)}, "offsets": offsets or {}}
    h.update(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()); return h.hexdigest(), body

def write_lock(path, prompt, model_file, models, offsets, corpus_sha, note):
    d, body = config_hash(prompt, model_file, models, offsets); Path(path).write_text(json.dumps({"config_sha256": d, "corpus_sha256": corpus_sha, "locked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "note": note, **body}, ensure_ascii=False, indent=1), "utf-8"); return d

def verify_lock(path, prompt, model_file, models, corpus_sha):
    """Tra ve chuoi loi, rong neu khop."""
    if not Path(path).exists(): return f"chua co file khoa {path}"
    L = json.loads(Path(path).read_text("utf-8")); d, body = config_hash(prompt, model_file, L["models"], L["offsets"])
    if d != L["config_sha256"]: return "cau hinh da doi sau khi khoa: " + ", ".join([k for k in body["files"] if body["files"][k] != L["files"].get(k)] + [k for k in ("prompt", "models") if body[k] != L[k]])
    if set(models) - set(L["models"]): return f"model chua khoa: {sorted(set(models) - set(L['models']))}"
    return "" if corpus_sha in (None, L["corpus_sha256"]) else "du lieu khac ban da khoa"
