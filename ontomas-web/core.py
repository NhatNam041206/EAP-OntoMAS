"""Doc trang thai pipeline OntoMAS tu tep. Khong sua gi trong ontomas-run, khong tra gia tri khoa API ra ngoai."""
import csv, json, math, os, re, sys, threading, time, urllib.request
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
CFG = {"pipeline": "../ontomas-run", "corpus": "../EAP_OntoMAS_IELTS/corpus.jsonl", "port": 8780, "ollama": "http://127.0.0.1:11434"}
if (HERE / "config.json").exists(): CFG |= json.loads((HERE / "config.json").read_text("utf-8-sig"))
CFG |= {k: os.environ[v] for k, v in (("pipeline", "ONTOMAS_PIPELINE"), ("corpus", "ONTOMAS_CORPUS")) if os.environ.get(v)}
PIPE = (HERE / CFG["pipeline"]).resolve(); OUT = PIPE / "out"; LOCK = PIPE / "config.lock.json"
STATE = Path(os.environ.get("ONTOMAS_STATE") or HERE / "state").resolve(); OWN = STATE / "bai_cua_toi"
if not (PIPE / "ontomas" / "__main__.py").exists(): sys.exit(f"Khong thay pipeline o {PIPE}. Sua muc \"pipeline\" trong config.json.")
sys.path.insert(0, str(PIPE))
import numpy as np
from ontomas import CRIT, PASSES, SYSTEMS, prompts as PR, stats
from ontomas.data import load
from ontomas.gate import check_corpus, verify_lock
from ontomas.rules import KUS

for d in (STATE, OWN, OUT): d.mkdir(parents=True, exist_ok=True)

# ---------- prompt: pipeline giu chu va kiem tra, web chi hien va gui ban nhap
DAU = {"Mo ta band cua b1, cach trich dan va dat co cua b2": "Mô tả band của b1, cách trích dẫn và đặt cờ của b2",   # ghi chu goc cua pipeline viet khong dau
       "b3, them ba muc thap, vua, cao de xac dinh muc truoc roi moi uoc luong band": "b3, thêm ba mức thấp, vừa, cao để xác định mức trước rồi mới ước lượng band",
       "b3, them cau noi ro chuan: nguoi hoc tieng Anh, khong so voi nguoi ban ngu": "b3, thêm câu nói rõ chuẩn: người học tiếng Anh, không so với người bản ngữ"}
def versions():
    if not hasattr(PR, "versions"): return [{"name": v, "base": None, "note": "", "created": "", "builtin": True} for v in PR.VERSIONS]
    return [x | {"note": DAU.get(x.get("note"), x.get("note"))} for x in PR.versions()]
def prompt_view(v):
    if not hasattr(PR, "fields"): raise ValueError("Pipeline trên máy chưa có phần sửa prompt. Hãy cập nhật thư mục ontomas-run.")
    if v not in [x["name"] for x in versions() if not x.get("error")]: raise ValueError("Không có bản prompt này")
    return {"name": v, "fields": PR.fields(v)}
def texts(d):
    if not isinstance(d, dict) or not all(isinstance(k, str) and isinstance(t, str) for k, t in d.items()): raise ValueError("Bản sửa không hợp lệ")
    return {k: t.replace("\r\n", "\n") for k, t in d.items()}
def prompt_preview(d):
    v = prompt_view(d.get("version"))["name"]; e = next((e for e in opened(corpus(d.get("corpus")))[0] if e.essay_id == d.get("id")), None)
    if not e: raise ValueError("Không có bài này")
    return PR.preview(v, e, d.get("role"), texts(d.get("changes") or {}))
def prompt_save(d):
    v = prompt_view(d.get("base"))["name"]; c = texts(d.get("changes"))
    if not c: raise ValueError("Bạn chưa sửa câu nào")
    return {"name": PR.save(v, c, str(d.get("note") or "").strip()[:300])}

# ---------- du lieu
CHECKS = {"chu ky sha256": "Chữ ký sha256 của tệp", "du 13 khoa, khong rong": "Đủ 13 trường, không trường nào rỗng", "essay_id khong trung": "Mã bài không trùng", "hoc vien khong nam o ca dev va test": "Không học viên nào nằm ở cả dev và test", "dev 30, test 120": "Đúng 30 bài dev và 120 bài test", "diem la so nguyen 0-9": "Điểm là số nguyên từ 0 đến 9", "word_count khop": "Số từ khớp với bài", "overall khop quy tac lam tron": "Band tổng khớp quy tắc làm tròn", "co ngat doan \\n\\n va paragraph_count khop": "Còn ngắt đoạn, số đoạn khớp",
          "van ban da NFC": "Văn bản đã chuẩn hóa NFC", "hai nguoi cham va co adjudicated": "Có hai người chấm và điểm trọng tài", "moi bai lech > 1.0 band da co trong tai": "Mọi bài lệch hơn 1 band đã có trọng tài", "QWK hai nguoi cham": "Độ khớp giữa hai người chấm", "strata_flags khop diem": "Nhãn phân tầng khớp điểm", "khac ban v1": "Đã khác bản v1"}
def vn(k): g, _, r = k.partition(" "); return f"{g}: {CHECKS.get(r, r)}"
def note(t):
    m = re.fullmatch(r"(lech|trung:|thieu) ?(\d+).*", t)
    if m: return f"{ {'lech': 'Lệch', 'trung:': 'Trùng', 'thieu': 'Thiếu'}[m[1]]} {m[2]} bài"
    return t.replace("bai chi co 1 doan", "bài chỉ có 1 đoạn").replace("chi co mot nguoi cham", "Chỉ có một người chấm").replace("khoa hien co:", "Hiện có:").replace("khong co file .sha256; ma bam tinh duoc:", "Không có tệp .sha256. Mã tính được:").replace(" bai", " bài")
_memo, _ml = {}, threading.RLock()
def by_mtime(kind, path, fn):
    st = Path(path).stat(); k, sig = (kind, str(path)), (st.st_mtime_ns, st.st_size)
    with _ml:
        if _memo.get(k, (None,))[0] != sig: _memo[k] = (sig, fn())
        return _memo[k][1]

def corpora():
    main = (HERE / CFG["corpus"]).resolve(); L = []
    if main.exists(): L.append({"id": "main", "name": "Bộ bài IELTS chính", "path": main, "kind": "main"})
    p = PIPE / "probe" / "probe.jsonl"
    if p.exists(): L.append({"id": "probe", "name": "2 bài thử tự viết", "path": p, "kind": "probe"})
    for f in sorted(OUT.glob("*/corpus*.jsonl")): L.append({"id": "out:" + f.relative_to(OUT).as_posix(), "name": f"Bài mẫu: {f.stem}", "path": f, "kind": "sample"})
    for f in sorted(OWN.glob("*.jsonl"), reverse=True): L.append({"id": "own:" + f.stem, "name": f"Bài tự nhập {f.stem}", "path": f, "kind": "own"})
    return L

def corpus(cid):
    c = next((c for c in corpora() if c["id"] == cid), None)
    if not c: raise ValueError("Không có bộ bài này")
    return c

def opened(c): return by_mtime("load", c["path"], lambda: load(c["path"]))

def find_corpus(sha):
    for c in corpora():
        try:
            if opened(c)[2] == sha: return c
        except (Exception, SystemExit): continue

def band(h): from ontomas.data import ielts_round; return ielts_round(sum(h.values()) / 4) if h else None

def corpus_view(cid):
    c = corpus(cid); essays, meta, sha = opened(c); rows = []
    for e in essays:
        m = meta[e.essay_id]; rows.append({"id": e.essay_id, "split": m["split"], "prompt": m["prompt_id"], "words": e.word_count, "human": m["human"], "band": band(m["human"])})
    try: checks = by_mtime("check", c["path"], lambda: [{"id": k, "name": vn(k), "ok": bool(o), "note": note(str(n))} for k, o, n in check_corpus(c["path"])]) if c["kind"] == "main" else []
    except Exception as x: checks = [{"name": "Đọc dữ liệu", "ok": False, "note": f"{type(x).__name__}: {x}"}]
    prompts = {}
    for e in essays: prompts.setdefault(meta[e.essay_id]["prompt_id"] or "Đề thử", {"text": e.prompt_text, "parts": [d for _, d in e.parts], "n": 0})["n"] += 1
    return {"id": cid, "name": c["name"], "path": str(c["path"]), "sha": sha, "paragraphs_ok": bool(essays and essays[0].paragraphs_ok), "essays": rows, "checks": checks, "a1": all(c["ok"] for c in checks if c.get("id", "A1").startswith("A1") and "overall" not in c.get("id", "")), "prompts": prompts}

def essay_view(cid, eid):
    essays, meta, _ = opened(corpus(cid)); e = next((e for e in essays if e.essay_id == eid), None)
    if not e: raise ValueError("Không có bài này")
    return {"id": eid, "prompt": e.prompt_text, "parts": [d for _, d in e.parts], "text": e.text, "words": e.word_count, "human": meta[eid]["human"], "band": band(meta[eid]["human"])}

def split_paragraphs(t):
    """Pipeline tach doan theo dong trong. Bai dan tu web hay chi xuong dong mot lan: neu dong nao cung ket thuc bang dau cau thi moi dong la mot doan."""
    t = re.sub(r"[ \t]+\n", "\n", t.replace("\r\n", "\n").replace("\r", "\n")).strip(); L = [l for l in t.split("\n") if l.strip()]
    return "\n\n".join(L) if "\n\n" not in t and len(L) > 1 and all(re.search(r"[.!?…][\"'”’)]*$", l) for l in L) else t

def add_own(d):
    text, prompt = split_paragraphs(str(d.get("essay", ""))), str(d.get("prompt", "")).strip(); parts = [p.strip() for p in str(d.get("parts", "")).splitlines() if p.strip()]
    if len(text.split()) < 20: raise ValueError("Bài viết cần ít nhất 20 từ")
    if len(prompt) < 10: raise ValueError("Bạn chưa nhập đề bài")
    if not parts: raise ValueError("Cần ít nhất một yêu cầu của đề")
    i = time.strftime("N%y%m%d-%H%M%S")
    if (OWN / f"{i}.jsonl").exists(): raise ValueError("Bạn bấm quá nhanh, thử lại sau một giây")
    r = {"essay_id": i, "prompt_text": prompt, "prompt_parts": [{"part_id": f"P{k}", "description": p} for k, p in enumerate(parts, 1)], "essay_text": text}
    (OWN / f"{i}.jsonl").write_text(json.dumps(r, ensure_ascii=False) + "\n", "utf-8"); return "own:" + i

# ---------- model
def env_keys():
    """Chi tra ve TEN cac khoa da co gia tri."""
    have = {k for k in os.environ if k.endswith("_KEY") and os.environ[k].strip()}; p = PIPE / ".env"
    if p.exists():
        for l in p.read_text("utf-8-sig").splitlines():
            if "=" in l and not l.lstrip().startswith("#"):
                k, v = l.split("=", 1)
                if v.strip().strip('"'): have.add(k.strip())
    return have

def ollama_get(path, body=None):
    q = urllib.request.Request(CFG["ollama"] + path, data=json.dumps(body).encode() if body else None, headers={"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(q, timeout=1.5) as r: return json.load(r)

_ol = [0.0, None]
def ollama():
    """Model dang co trong Ollama, kem do dai ngu canh da dat. None: Ollama khong chay."""
    if time.time() - _ol[0] < 15: return _ol[1]
    try:
        L = []
        for m in ollama_get("/api/tags").get("models", []):
            if "embed" in m["name"]: continue
            ctx = None
            try: x = re.search(r"^num_ctx\s+(\d+)", ollama_get("/api/show", {"model": m["name"]}).get("parameters") or "", re.M); ctx = int(x[1]) if x else None
            except Exception: pass
            L.append({"tag": m["name"], "size": m.get("size", 0), "params": (m.get("details") or {}).get("parameter_size", ""), "ctx": ctx})
    except Exception: L = None
    _ol[:] = [time.time(), L]; return L

API_FILE, LOCAL_FILE = PIPE / "models.json", STATE / "models.ollama.json"
def model_sets():
    """(model API, model cuc bo). Model cuc bo duoc ghi vao state/, khong dong vao tep cua pipeline."""
    api = json.loads(API_FILE.read_text("utf-8")); f = PIPE / "models.local.json"; loc = json.loads(f.read_text("utf-8")) if f.exists() else {}
    if loc:
        base = next(iter(loc.values())); known = {c["model"].removesuffix(":latest") for c in loc.values()}
        for m in ollama() or []:
            t = m["tag"].removesuffix(":latest")
            if t not in known: loc["ol_" + re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")] = base | {"model": t}
    s = json.dumps(loc, ensure_ascii=False, indent=1)
    if not LOCAL_FILE.exists() or LOCAL_FILE.read_text("utf-8") != s: LOCAL_FILE.write_text(s, "utf-8")
    return api, loc

HOST = {"OPENAI_API_KEY": "OpenAI", "DEEPINFRA_API_KEY": "DeepInfra", "ANTHROPIC_API_KEY": "Anthropic", "GEMINI_API_KEY": "Google"}
NICE = {"gemma": "Gemma 4 31B", "deepseek": "DeepSeek V4.1 Flash", "glm": "GLM-5.2"}
def models_view():
    api, loc = model_sets(); have = env_keys(); ol = ollama(); tags = {m["tag"].removesuffix(":latest"): m for m in ol or []}; L = []
    for k, c in api.items(): L.append({"key": k, "name": nice(k, c["model"]), "model": c["model"], "host": HOST.get(c["key"]) or urlsplit(c.get("base_url") or "").hostname or c["key"], "env": c["key"], "group": c["group"], "price": c["price"], "temperature": c["temperature"], "ready": c["key"] in have, "local": False})
    for k, c in loc.items():
        t = tags.get(c["model"].removesuffix(":latest")); L.append({"key": k, "name": c["model"], "model": c["model"], "host": "Ollama trên máy này", "env": "", "group": "local", "price": c["price"], "temperature": c["temperature"], "ready": bool(t), "local": True, "ctx": t and t["ctx"], "params": t and t["params"], "size": t and t["size"]})
    return L, ol is not None

def nice(key, model):
    """Ten nguoi dung dat trong models.json, roi ten co san, roi ma model."""
    ns, ids = by_mtime("names", API_FILE, lambda: (lambda c: ({k: x.get("name") or NICE.get(k) for k, x in c.items()}, {x["model"]: k for k, x in reversed(c.items())}))(json.loads(API_FILE.read_text("utf-8"))))
    if ns.get(key) or NICE.get(key): return ns.get(key) or NICE[key]
    return f"{ns[ids[model]] or model} ({key})" if model in ids and key not in ns and key != model else model  # cau hinh rieng cua mot model dang co, chay bang tep model khac
def is_local(key): return key == "local" or key.startswith("ol_") or key in model_sets()[1]

# ---------- cache: doc tiep tu cho da doc, khong doc lai ca tep
_tails, _tl = {}, threading.RLock()
def billed(r):
    """Tien that: DeepInfra bao gia tung luot trong usage_raw.estimated_cost. Dich vu khac thi dung so pipeline tinh tu bang gia. Tran chi van tinh theo "usd" nhu pipeline."""
    e = (r.get("usage_raw") or {}).get("estimated_cost") if isinstance(r.get("usage_raw"), dict) else None; return float(e) if isinstance(e, (int, float)) else r.get("usd") or 0
def calls(path):
    path = Path(path); k = str(path)
    with _tl:
        t = _tails.setdefault(k, {"pos": 0, "rows": []}); size = path.stat().st_size
        if size < t["pos"]: t.update(pos=0, rows=[])
        if size > t["pos"]:
            with path.open("rb") as f: f.seek(t["pos"]); raw = f.read()
            end = raw.rfind(b"\n") + 1; t["pos"] += end
            for l in raw[:end].splitlines():
                try: r = json.loads(l)
                except ValueError: continue
                t["rows"].append({x: r.get(x) for x in ("ok", "err", "essay_id", "pass_id", "role", "model", "tokens_in", "tokens_out", "usd", "ms")} | {"line": hash(l.strip()), "cost": billed(r)})
        return list(t["rows"])

def spent():
    """Chi phi that theo tung ma model. Thu muc ket qua hay duoc chep lai, nen mot dong cache nam o nhieu noi chi tinh mot lan."""
    g, seen = {}, set()
    for d in run_dirs():
        for f in d.glob("cache_live_*.jsonl"):
            key = NAME.match(f.name)[3]
            for c in calls(f):
                if (key, c["line"]) in seen: continue
                seen.add((key, c["line"])); s = g.setdefault(key, {"usd": 0, "calls": 0, "tokens": 0, "bad": 0, "model": c["model"]}); s["usd"] += c["cost"]; s["calls"] += 1; s["tokens"] += (c["tokens_in"] or 0) + (c["tokens_out"] or 0); s["bad"] += not c["ok"]
    return g

NAME = re.compile(r"(log|cache)_(live|mock)_(.+)\.(csv|jsonl)$")
def run_dirs():
    ds = defaultdict(list)
    for pat in ("log_*_*.csv", "cache_*_*.jsonl"):
        for f in OUT.rglob(pat):
            if NAME.match(f.name): ds[f.parent].append(f)
    return ds

def rel(d): return Path(d).relative_to(OUT).as_posix()
def run_dir(r):
    d = next((d for d in run_dirs() if rel(d) == r), None)
    if not d: raise ValueError("Không có lượt chạy này")
    return d

def log_rows(f): return by_mtime("log", f, lambda: list(csv.DictReader(Path(f).open(encoding="utf-8"))))
def errors_of(d, mode, key):
    f = d / f"errors_{mode}_{key}.csv"; return list(csv.DictReader(f.open(encoding="utf-8"))) if f.exists() else []

def runs(active=(), ended={}):
    L = []
    for d, fs in run_dirs().items():
        parts = {}
        for f in fs:
            _, mode, key, _ = NAME.match(f.name).groups(); p = parts.setdefault((mode, key), {"mode": mode, "key": key, "model": key, "rows": 0, "systems": [], "passes": [], "splits": [], "prompt": "", "usd": 0.0, "calls": 0, "bad": 0, "errors": 0, "t": 0, "tc": 0})
            p["t"] = max(p["t"], f.stat().st_mtime)
            if f.suffix == ".csv":
                R = log_rows(f); p.update(rows=len(R), errors=len(errors_of(d, mode, key)))
                if R: p.update(model=R[0]["model_id"], systems=sorted({r["system_id"] for r in R}, key=list(SYSTEMS).index), passes=sorted({r["pass_id"] for r in R}), splits=sorted({r["split"] for r in R}), prompt=R[0].get("prompt_version") or "b1", essays=len({r["essay_id"] for r in R}), sha=R[0]["corpus_sha256"])
            else:
                C = calls(f); p["tc"] = f.stat().st_mtime; p.update(calls=len(C), bad=sum(not c["ok"] for c in C), usd=sum(c["cost"] for c in C), tokens=sum((c["tokens_in"] or 0) + (c["tokens_out"] or 0) for c in C))
                if C and p["model"] == key: p["model"] = C[-1]["model"]
        P = sorted(parts.values(), key=lambda p: (p["mode"], p["key"]))
        for p in P: p["name"] = nice(p["key"], p["model"])
        r = rel(d); live = r in active
        L.append({"id": r, "parts": P, "t": max(p["t"] for p in P), "usd": sum(p["usd"] for p in P), "running": live, "outside": not live and any(p["t"] == p["tc"] and time.time() - p["tc"] < 180 and ended.get(r, 0) < p["tc"] for p in P), "deployed": (d / "deploy.csv").exists(), "tables": (d / "ket_qua" / "tables" / "tables_locked.json").exists()})
    return sorted(L, key=lambda r: -r["t"])

def num(x): x = float(x); return None if math.isnan(x) or math.isinf(x) else round(x, 4)
def risk(r):
    """Muc rui ro R1. He doi chung chay khi chua co M3 thi cot luat de trong: chua biet, khong phai rui ro thap."""
    return stats.r1_score(r) if r["unresolved_flag_count"] != "" and r["total_shacl_flags"] != "" else None

def metrics(R, B=1000):
    """Chi so theo dung cong thuc cua pipeline (ontomas.stats). Bai khong co diem nguoi cham thi bo qua phan do khop."""
    by = defaultdict(dict)
    for r in R: by[r["system_id"], r["pass_id"]][r["essay_id"]] = r
    L = []
    for s in SYSTEMS:
        d = by.get((s, "pass1_t0"))
        if not d: continue
        v = list(d.values()); g = lambda k, w=v: np.array([float(r[k] or 0) for r in w]); good, bad = g("verified_quote_count").sum(), g("unverified_quote_count").sum()
        m = {"system": s, "n": len(v), "calls": num(g("agent_calls").mean()), "tokens": num(g("tokens_used").mean()), "sec": num(g("latency_ms").mean() / 1000), "bad_quotes": num(bad / (good + bad)) if good + bad else None, "review": num(np.mean(k)) if (k := [risk(r) == 1 for r in v if risk(r) is not None]) else None}
        h = [r for r in v if r["human_rounded_band"]]
        if h:
            a, y = g("human_rounded_band", h), g("rounded_band", h); e = np.abs(a - y); m |= {"nh": len(h), "mae": num(e.mean()), "bias": num((y - a).mean()), "within": num((e <= .5).mean()), "base": num(np.abs(a - 5.5).mean())}
            if len(h) >= 10:
                q = stats.qwk(a, y); lo, hi = stats.boot_ci(a, y, [r["student_id_anon"] for r in h], stats.qwk, B); lo2, hi2 = stats.boot_ci(a, y, [r["student_id_anon"] for r in h], lambda x, z: np.abs(x - z).mean(), B); m |= {"qwk": num(q), "qwk_ci": [num(lo), num(hi)], "mae_ci": [num(lo2), num(hi2)]}
        ps = [by.get((s, p), {}) for p in PASSES]; ids = sorted(set.intersection(*map(set, ps)))
        if len(ids) >= 3: m["icc"] = num(stats.icc21(np.array([[float(q[i]["raw_mean"]) for q in ps] for i in ids])[:, :4]))
        L.append(m)
    return L

def run_view(r):
    d = run_dir(r); parts = []
    for f in sorted(d.glob("log_*_*.csv")):
        _, mode, key, _ = NAME.match(f.name).groups(); R = log_rows(f)
        if not R: continue
        P1 = [x for x in R if x["pass_id"] == "pass1_t0"]; c = find_corpus(R[0]["corpus_sha256"])
        per = by_mtime("metrics", f, lambda: {sp: metrics([x for x in R if x["split"] == sp]) for sp in sorted({x["split"] for x in R})})
        parts.append({"mode": mode, "key": key, "name": nice(key, R[0]["model_id"]), "model": R[0]["model_id"], "prompt": R[0].get("prompt_version") or "b1", "corpus": c and c["id"], "corpus_name": c and c["name"], "metrics": per, "errors": errors_of(d, mode, key)[:200],
            "rows": [{"id": x["essay_id"], "sys": x["system_id"], "split": x["split"], **{k: int(x[k]) for k in CRIT}, "band": float(x["rounded_band"]), "human": float(x["human_rounded_band"]) if x["human_rounded_band"] else None, "flags": int(x["unresolved_flag_count"] or 0), "bad": int(x["unverified_quote_count"] or 0), "risk": risk(x)} for x in P1]})
    files = [{"name": f.relative_to(d).as_posix(), "size": f.stat().st_size} for f in sorted(d.rglob("*")) if f.is_file() and "KHONG_MO" not in f.name and f.suffix in (".md", ".csv", ".json", ".png", ".tex", ".jsonl") and not any((x != d and x in run_dirs()) for x in f.parents)]
    return {"id": r, "path": str(d), "parts": parts, "files": files[:300], "usage": usage(d)}

def usage(d):
    L = []
    for f in sorted(Path(d).glob("cache_*_*.jsonl")):
        _, mode, key, _ = NAME.match(f.name).groups(); C = calls(f); g = defaultdict(lambda: [0, 0, 0, 0.0, 0.0])
        for c in C: x = g[stage(c["role"])]; x[0] += 1; x[1] += c["tokens_in"] or 0; x[2] += c["tokens_out"] or 0; x[3] += c["cost"]; x[4] += c["ms"] or 0
        L.append({"mode": mode, "key": key, "model": C[-1]["model"] if C else key, "name": nice(key, C[-1]["model"] if C else key), "stages": [{"stage": k, "calls": v[0], "tin": v[1], "tout": v[2], "usd": round(v[3], 5), "sec": round(v[4] / 1000, 1)} for k, v in g.items()]})
    return L

def stage(role): return "1" if role.startswith("stage1") else "2" if role.startswith("stage2") else "3" if role.startswith("stage3") else role.split("_")[0].upper().replace("P1", "P1_AutoSCORE").replace("P2", "P2_MATE")

def audit_view(r, mode, key, system, eid):
    d = run_dir(r); f = d / f"log_{mode}_{key}.csv"
    if mode not in ("live", "mock") or f.parent != d or not f.exists(): raise ValueError("Không có log này")
    x = next((x for x in log_rows(f) if x["essay_id"] == eid and x["system_id"] == system and x["pass_id"] == "pass1_t0"), None)
    if not x: raise ValueError("Không có bài này trong log")
    item = lambda name, k: (json.loads((d / name).read_text("utf-8")).get("items", {}).get(k) if (d / name).exists() else None)
    c = find_corpus(x["corpus_sha256"]); card = item(f"audit_cards_{mode}_{key}.json", eid) if system == "M3" else None
    flags = (card or {}).get("shacl_flags_by_criterion") or {}
    e = next((e for e in opened(c)[0] if e.essay_id == eid), None) if c else None
    return {"essay": essay_view(c["id"], eid) if c else None, "run": r, "id": eid, "key": key, "kind": c and c["kind"], "split": x["split"], "prompt": x.get("prompt_version") or "b1", "tuned": tuned(key, x.get("prompt_version") or "b1"), "paragraphs": e and e.paragraph_count, "paragraphs_ok": bool(e and e.paragraphs_ok), "t": f.stat().st_mtime, "mode": mode, "name": nice(key, x["model_id"]), "system": system, "scores": {k: int(x[k]) for k in CRIT}, "human": {k: int(x[f"human_{k}"]) for k in CRIT} if x["human_TR"] else None, "raw": float(x["raw_mean"]), "band": float(x["rounded_band"]), "human_band": float(x["human_rounded_band"]) if x["human_rounded_band"] else None,
        "shift": {k: int(x[f"stage3_shift_{k}"] or 0) for k in CRIT}, "spans": item(f"spans_{mode}_{key}.json", f"{system}|{eid}") or [], "flags": {k: [{"id": i, "text": KUS[i]["text"] if i in KUS else i} for i in v] for k, v in flags.items() if v}, "coverage": (card or {}).get("prompt_part_coverage"),
        "risk": risk(x), "why": (card or {}).get("escalation_triggers", []), "calls": x["agent_calls"], "tokens": x["tokens_used"], "sec": round(float(x["latency_ms"]) / 1000, 1)}

def locked_config():
    """(prompt, cac model) cua cau hinh da khoa. Chua khoa thi None."""
    if not LOCK.exists(): return None
    return by_mtime("lockcfg", LOCK, lambda: (lambda L: (L["prompt"], set(L["models"])))(json.loads(LOCK.read_text("utf-8"))))
def tuned(key, prompt): c = locked_config(); return bool(c) and (prompt != c[0] or key not in c[1])

# ---------- bai da cham
HIDE = STATE / "an_bai.json"
def hidden(): return set(json.loads(HIDE.read_text("utf-8"))) if HIDE.exists() else set()
def hide(d):
    i = d.get("id")
    if not isinstance(i, str) or not 0 < len(i) < 400: raise ValueError("Không có bài này")
    h = hidden(); (h.add if d.get("on") is True else h.discard)(i); t = HIDE.with_suffix(".tmp"); t.write_text(json.dumps(sorted(h), ensure_ascii=False), "utf-8"); os.replace(t, HIDE); return {"ok": True}

def graded(on):
    """Moi bai M3 da cham o luot chuan. Cung bai, model va prompt nam o nhieu thu muc (ban chep) thi chi giu ban moi nhat."""
    by_sha, best, H = {}, {}, hidden()
    for c in corpora():
        try: by_sha.setdefault(opened(c)[2], c)
        except (Exception, SystemExit): continue
    pack = lambda f: [{"id": x["essay_id"], "split": x["split"], "s": {k: int(x[k]) for k in CRIT}, "band": float(x["rounded_band"]), "h": {k: int(x[f"human_{k}"]) for k in CRIT} | {"band": float(x["human_rounded_band"])} if x["human_TR"] else None, "prompt": x.get("prompt_version") or "b1", "sha": x["corpus_sha256"], "model": x["model_id"]} for x in log_rows(f) if x["system_id"] == "M3" and x["pass_id"] == "pass1_t0"]
    for d, fs in run_dirs().items():
        for f in fs:
            _, mode, key, ext = NAME.match(f.name).groups()
            if ext != "csv" or key not in on: continue
            t = f.stat().st_mtime
            for x in by_mtime("graded", f, lambda: pack(f)):
                k = (mode, key, x["prompt"], x["sha"], x["id"])
                if k not in best or t > best[k]["t"]: best[k] = x | {"t": t, "run": rel(d), "mode": mode, "key": key}
    out = []
    for x in best.values():
        c = by_sha.get(x.pop("sha")); e = next((e for e in opened(c)[0] if e.essay_id == x["id"]), None) if c else None; i = "/".join((x["run"], x["mode"], x["key"], x["id"]))
        out.append(x | {"uid": i, "name": nice(x["key"], x.pop("model")), "src": {"own": "own", "main": x["split"], "probe": "probe", "sample": "sample"}[c["kind"]] if c else "gone", "words": e and e.word_count, "text": e.prompt_text[:160] if e else "", "tuned": tuned(x["key"], x["prompt"]), "hidden": i in H})
    return sorted(out, key=lambda x: (-x["t"], x["id"]))

def file_path(r, name):
    d = run_dir(r); f = (d / name).resolve()
    if not f.is_relative_to(d.resolve()) or not f.is_file() or "KHONG_MO" in f.name or f.suffix not in (".md", ".csv", ".json", ".png", ".tex", ".jsonl"): raise ValueError("Không mở được tệp này")
    return f

# ---------- tien do du an va ket qua rieng tung model
def lock_view():
    if not LOCK.exists(): return {"state": "none", "note": "Chưa khóa cấu hình"}
    L = json.loads(LOCK.read_text("utf-8")); m = next((c for c in corpora() if c["id"] == "main"), None); bad = verify_lock(LOCK, L["prompt"], API_FILE, L["models"], opened(m)[2] if m else None)
    return {"state": "bad" if bad else "ok", "note": bad or f"Khóa lúc {L['locked_at']}", "prompt": L["prompt"], "models": list(L["models"]), "offsets": {k: v["offset"] for k, v in L["offsets"].items()}}

def dev_board():
    """Moi (model, he, ban prompt) tren tap dev, chi tu lan goi that. Nhieu thu muc thi lay lan co nhieu bai nhat."""
    best = {}
    for d in run_dirs():
        for f in d.glob("log_live_*.csv"):
            key = NAME.match(f.name)[3]; R = [r for r in log_rows(f) if r["split"] == "dev"]
            if not R: continue
            for m in by_mtime("dev", f, lambda: metrics(R)):
                k = (key, m["system"], R[0].get("prompt_version") or "b1"); row = m | {"key": key, "name": nice(key, R[0]["model_id"]), "prompt": k[2], "run": rel(d)}
                if "mae" in m and (k not in best or m["n"] > best[k]["n"]): best[k] = row
    return sorted(best.values(), key=lambda r: r["mae"])

def journey(rs, lock, check_ok, bad=0):
    P = [(r["id"], p) for r in rs for p in r["parts"] if p["mode"] == "live" and p["rows"]]
    has = lambda f: "done" if any(f(p) and not is_local(p["key"]) for _, p in P) else "local" if any(f(p) for _, p in P) else "todo"
    dev = [p for _, p in P if "dev" in p["splits"] and p.get("essays", 0) >= 30]; pr = {p["prompt"] for p in dev if "M3" in p["systems"] and not is_local(p["key"])}; full = [p for p in dev if len(p["systems"]) == 7 and not is_local(p["key"])]
    return [{"id": "data", "name": "Kiểm tra dữ liệu", "state": "todo" if not check_ok else "part" if bad else "done", "note": f"Chạy thử được, còn {bad} mục" if check_ok and bad else "", "go": "data"},
        {"id": "probe", "name": "Gọi thử 2 bài", "state": has(lambda p: "probe" in p["splits"]), "go": "run"},
        {"id": "prompt", "name": "So 2 bản prompt", "state": "done" if len(pr) > 1 else "part" if pr else "todo", "go": "run"},
        {"id": "dev", "name": "7 hệ trên dev", "state": "done" if full else "part" if any("dev" in p["splits"] for _, p in P) else "todo", "go": "run"},
        {"id": "lock", "name": "Khóa cấu hình", "state": "done" if lock["state"] == "ok" else "todo", "go": "tools"},
        {"id": "test", "name": "Chạy tập test", "state": has(lambda p: "test" in p["splits"]), "go": "run"},
        {"id": "publish", "name": "Bảng và hình", "state": "done" if any(r["tables"] and any(p["mode"] == "live" and "test" in p["splits"] for p in r["parts"]) for r in rs) else "todo", "go": "tools"}]
