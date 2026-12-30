"""Dung lenh cua pipeline, uoc tinh chi phi, chay va theo doi. Luot ton tien phai qua hai buoc: lap ke hoach roi xac nhan."""
import json, os, re, secrets, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
import core as C
from core import CRIT, OUT, PASSES, PIPE, STATE, SYSTEMS

JOBS, PLANS, PROCS, L = STATE / "jobs", {}, {}, threading.RLock(); JOBS.mkdir(exist_ok=True)
# Vai bat buoc cua moi he: co du trong cache thi bai do xong. Vai sua trich dan va soat lai khong phai luc nao cung co nen khong tinh.
S2 = [f"stage2_scorer_{c}" for c in CRIT]
ROLES = {"M3": ["stage1_extractor", *S2], "M2": ["stage1_extractor", *S2], "M1": ["m1_plain_json_extractor", *[f"m1_plain_scorer_{c}" for c in CRIT]], "M0": [f"m0_sc_sample_{i}" for i in range(1, 8)], "M0-1": ["m0_1_zeroshot"],
         "P1_AutoSCORE": ["p1_rubric_decomposer", *[f"p1_trait_{c}" for c in CRIT], "p1_aggregator"], "P2_MATE": [*[f"p2_init_{c}" for c in CRIT], "p2_peer_debate_round1", "p2_peer_debate_round2", "p2_consensus_judge"]}

def python():
    for p in (PIPE / ".venv/Scripts/python.exe", PIPE / ".venv/bin/python"):
        if p.exists(): return str(p)
    return sys.executable

def pick(given, known, what):
    v = [x for x in given if x in known] if isinstance(given, list) else []
    if not v or len(v) != len(given): raise ValueError(f"Bạn chưa chọn {what}")
    return v
def one(v, known, what):
    if v not in known: raise ValueError(f"{what} không hợp lệ")
    return v
def number(v, lo, hi, what, kind=float):
    try: x = kind(v)
    except (TypeError, ValueError): raise ValueError(f"{what} phải là số") from None
    if not lo <= x <= hi: raise ValueError(f"{what} phải từ {lo} đến {hi}")
    return x
def folder(v):
    v = str(v or "").strip().replace("\\", "/")
    if not re.fullmatch(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+){0,2}", v): raise ValueError("Tên thư mục chỉ gồm chữ không dấu, số, gạch nối và gạch dưới")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", v.split("/")[-1]): raise ValueError("Windows không cho đặt tên này")
    return v

def median_ms(model):
    v = sorted(c["ms"] for d in C.run_dirs() for f in d.glob("cache_live_*.jsonl") for c in C.calls(f) if c["model"] == model and c["ms"]); return v[len(v) // 2] if len(v) >= 5 else None

def out_ratio(model):
    """Token ra tren moi token vao, do tu cac luot goi that tren may: uu tien chinh model do, roi den moi model. Chua du 20 luot thi tra None."""
    R = [c for d in C.run_dirs() for f in d.glob("cache_live_*.jsonl") for c in C.calls(f) if c["ok"] and c["tokens_in"] and c["tokens_out"]]
    for b, v in (("own", [c for c in R if c["model"] == model]), ("all", R)):
        if len(v) >= 20: return sum(c["tokens_out"] for c in v) / sum(c["tokens_in"] for c in v), b
    return None, "mock"

def dry(corpus, split, systems, prompt, limit):
    """Chay gia lap mot model, mot luot, de dem prompt that su se gui (4 ky tu = 1 token). Khong goi mang."""
    t = tempfile.mkdtemp(prefix="ontomas_uoc_")
    try:
        r = subprocess.run([python(), "-m", "ontomas", "run", "--corpus", str(corpus), "--split", split, "--models", next(iter(json.loads(C.API_FILE.read_text("utf-8")))), "--systems", ",".join(systems), "--prompt", prompt, "--mode", "mock", "--limit", str(limit), "--workers", "1", "--out", t], cwd=PIPE, env=env(False), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        rows = [json.loads(l) for f in Path(t).glob("cache_mock_*.jsonl") for l in f.read_text("utf-8").splitlines()]
        if r.returncode or not rows: raise ValueError("Không ước tính được: " + (r.stderr or r.stdout)[-300:])
        ont = sum(x["tokens_in"] for x in rows if x["role"].startswith("stage")); n = sum(x["role"].startswith("stage") for x in rows); return len(rows), sum(x["tokens_in"] for x in rows), n, ont, sum(x["tokens_out"] for x in rows)
    finally: shutil.rmtree(t, ignore_errors=True)

def spent(out, mode, key):
    f = OUT / out / f"cache_{mode}_{key}.jsonl"; return sum(c["usd"] or 0 for c in C.calls(f)) if f.exists() else 0.0

def env(local):
    e = os.environ | {"PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    if local: e["OLLAMA_API_KEY"] = e.get("OLLAMA_API_KEY") or "x"
    return e

def estimate(cfgs, names, calls, tin, n_ont, t_ont, tout, passes, workers, out, mode, cap):
    """Muc thap: so luot goi co ban. Muc cao: tang 1-3 dung 10 luot thay vi 5 (sua trich dan + soat ca 4 tieu chi) va token ra gap 3."""
    rows = []
    for n in names:
        a, b = cfgs[n]["price"]; lo_in = tin * passes; hi_in = (tin + t_ont) * passes; r, basis = out_ratio(cfgs[n]["model"]); r = r or tout / tin; cost = lambda i, k: (i * a + i * r * k * b) / 1e6; s = spent(out, "live", n); ms = median_ms(cfgs[n]["model"]); left = max(0.0, cap - s)
        rows.append({"key": n, "basis": basis, "name": C.nice(n, cfgs[n]["model"]), "calls": [calls * passes, (calls + n_ont) * passes], "tokens": round(lo_in * (1 + r)), "usd": [min(cost(lo_in, 1), left), min(cost(hi_in, 3), left)] if mode == "live" else [0, 0], "spent": s, "cap": cap, "over": mode == "live" and cost(hi_in, 3) > left > 0 and a + b > 0, "minutes": [calls * passes * ms / 60000 / workers, (calls + n_ont) * passes * ms / 60000 / workers] if ms and mode == "live" else None})
    return rows

def ended(js=None):
    """Luc ket thuc cua lan chay cuoi tu web app o moi thu muc, de khong nham voi chuong trinh khac dang ghi."""
    e = {}
    for j in js or listing(): e[j.get("out")] = max(e.get(j.get("out"), 0), j.get("t1") or 0)
    return e

def busy(out):
    j = next((j for j in listing() if j["status"] == "running" and j.get("out") == out), None)
    if j: raise ValueError("Thư mục này đang có một lượt chạy. Đợi xong, dừng nó, hoặc đổi tên thư mục.")
    if any(r["id"] == out and r["outside"] for r in C.runs(ended=ended())): raise ValueError("Có chương trình khác vừa ghi vào thư mục này trong 3 phút qua. Đợi nó xong hoặc đổi tên thư mục.")

def plan(d):
    kind = one(d.get("kind"), ("run", "report", "compare-prompts", "lock", "publish", "deploy", "teacher"), "Lệnh"); api, loc = C.model_sets(); a = ["-m", "ontomas", kind]; p = {"kind": kind, "warn": [], "confirm": "", "est": [], "local": False}
    prompt = one(d.get("prompt", "b2"), [v["name"] for v in C.versions() if not v.get("error")], "Bản prompt"); mode = one(d.get("mode", "live"), ("mock", "live"), "Chế độ"); lock = C.lock_view()
    if kind in ("run", "deploy"):
        local = bool(d.get("local")); cfgs = loc if local else api; names = pick(d.get("models"), cfgs, "model"); c = C.corpus(d.get("corpus")); out = folder(d.get("out")); cap = number(d.get("cap", 1), 0.01, 500, "Trần chi"); workers = number(d.get("workers", 1 if local else 4), 1, 16, "Số luồng", int); limit = number(d.get("limit") or 0, 0, 100000, "Số bài", int)
        essays, meta, sha = C.opened(c)
        if mode == "live" and not local:
            miss = sorted({cfgs[n]["key"] for n in names} - C.env_keys())
            if miss: raise ValueError(f"Chưa có key {', '.join(miss)}. Thêm key ở trang Cài đặt rồi thử lại.")
        if mode == "live" and local:
            ready = {m["key"]: m for m in C.models_view()[0]}; off = [n for n in names if not ready[n]["ready"]]
            if off: raise ValueError("Ollama chưa chạy hoặc chưa có model: " + ", ".join(cfgs[n]["model"] for n in off))
            p["warn"] += [f"{cfgs[n]['model']} chưa đặt num_ctx nên Ollama có thể cắt bớt prompt mà không báo. Nên tạo model với num_ctx 8192 như README của pipeline." for n in names if not ready[n]["ctx"]]
        mf = str(C.LOCAL_FILE if local else C.API_FILE)
    if kind == "run":
        split = one(d.get("split"), ("dev", "test", "probe"), "Tập bài"); systems = pick(d.get("systems"), SYSTEMS, "hệ"); passes = pick(d.get("passes"), PASSES, "lượt"); rep = number(d.get("replicate") or 0, 0, 99, "Lần lặp", int); ids = [e.essay_id for e in essays if meta[e.essay_id]["split"] == split][: limit or None]
        if not ids: raise ValueError("Bộ bài này không có bài nào thuộc tập đã chọn")
        if mode == "live" and split == "test":
            bad = C.verify_lock(C.LOCK, prompt, mf, names, sha)
            if bad: raise ValueError(f"Tập test còn khóa: {bad}. Chạy xong dev rồi khóa cấu hình ở trang Công cụ.")
        real = out + (f"_lap{rep}" if rep else ""); busy(real); old = [r for r in C.runs() if r["id"] == real]
        for q in (old[0]["parts"] if old else []):
            if q["mode"] == mode and q["key"] in names and q["prompt"] and q["prompt"] != prompt: raise ValueError(f"Thư mục {real} đang chứa kết quả của prompt {q['prompt']}. Hãy đặt tên thư mục khác.")
            if q["mode"] == mode and q["key"] in names and q.get("sha") and q["sha"] != sha: raise ValueError(f"Thư mục {real} đang chứa kết quả của bộ bài khác. Chạy tiếp sẽ xóa các dòng cũ, hãy đặt tên thư mục khác.")
        n, tin, no, to, tout = dry(c["path"], split, systems, prompt, limit); p["est"] = estimate(cfgs, names, n, tin, no, to, tout, len(passes), workers, real, mode, cap)
        a += ["--corpus", str(c["path"]), "--split", split, "--models", ",".join(names), "--systems", ",".join(systems), "--passes", ",".join(passes), "--mode", mode, "--prompt", prompt, "--max-usd", str(cap), "--model-file", mf, "--workers", str(workers), "--limit", str(limit), "--replicate", str(rep), "--out", str(OUT / out)]
        p |= {"single": c["kind"] == "own" and len(ids) == 1 and systems == ["M3"], "out": real, "local": local, "mode": mode, "title": f"{len(ids)} bài, {len(systems)} hệ, {len(names)} model, prompt {prompt}", "track": {"ids": ids, "systems": systems, "passes": passes, "names": names}, "sends": c["kind"] in ("main", "sample", "own")}
        if len(ids) * len(names) * len(systems) * len(passes) and set(systems) - {"M3", "M2"} and not {"M3", "M2"} & set(systems): p["warn"].append("Hệ đối chứng cần bằng chứng Tầng 1 của M3 để soát luật. Nếu thư mục này chưa có M3, cột luật sẽ trống.")
    elif kind == "deploy":
        if lock["state"] != "ok": raise ValueError("Cần khóa cấu hình hợp lệ trước khi chấm bản triển khai: " + lock["note"])
        if local or len(names) != 1: raise ValueError("Bản triển khai dùng đúng một model API đã khóa")
        bad = C.verify_lock(C.LOCK, prompt, mf, names, None)
        if bad: raise ValueError(bad)
        budget = number(d.get("budget", .2), 0, 1, "Tỷ lệ chuyển giáo viên"); busy(out); sp = {m["split"] for m in meta.values()}; tot = [dry(c["path"], s, ["M3"], prompt, 0) for s in sp]; p["est"] = estimate(cfgs, names, *[sum(x) for x in zip(*tot)], 1, workers, out, mode, cap)
        a += ["--corpus", str(c["path"]), "--model", names[0], "--prompt", prompt, "--budget", str(budget), "--mode", mode, "--max-usd", str(cap), "--workers", str(workers), "--out", str(OUT / out)]
        p |= {"out": out, "mode": mode, "title": f"Chấm {len(essays)} bài bằng bản đã khóa", "track": {"ids": [e.essay_id for e in essays], "systems": ["M3"], "passes": ["pass1_t0"], "names": names}, "sends": True}
    else:
        run = lambda k: C.rel(C.run_dir(str(d.get(k)))); split = one(d.get("split", "dev"), ("dev", "test", "probe"), "Tập bài"); main = next((x for x in C.corpora() if x["id"] == "main"), None)
        if kind in ("lock", "publish", "teacher") and not main: raise ValueError("Chưa thấy corpus.jsonl")
        if kind == "report": o = run("out"); a += ["--out", str(OUT / o), "--mode", mode, "--split", split]; p |= {"out": o, "title": f"Báo cáo {o}"}
        if kind == "compare-prompts": x, y = run("a"), run("b"); a += ["--a", str(OUT / x), "--b", str(OUT / y), "--mode", mode, "--split", split]; p |= {"title": f"So {x} với {y}"}
        if kind == "publish": o = run("out"); a += ["--out", str(OUT / o), "--corpus", str(main["path"]), "--mode", mode, "--split", split, "--dest", str(OUT / o / "ket_qua")]; p |= {"out": o, "title": f"Bảng và hình cho {o}"}
        if kind == "lock":
            o = run("out"); names = pick(d.get("models"), api, "model"); a += ["--out", str(OUT / o), "--corpus", str(main["path"]), "--prompt", prompt, "--models", ",".join(names), "--note", str(d.get("note", ""))[:300]]; p |= {"out": o, "title": f"Khóa prompt {prompt}, {len(names)} model"}; p["confirm"] = "Sau khi khóa, mọi thay đổi ở code, luật, prompt hoặc tham số model đều làm khóa mất hiệu lực."
            if C.LOCK.exists(): a.append("--force"); p["confirm"] = "Đã có một khóa. Khóa lại sẽ thay khóa cũ, và kết quả test chạy với khóa cũ không còn khớp cấu hình mới."
        if kind == "teacher": o = run("out"); m = one(d.get("model"), api | loc, "Model"); a += ["--out", str(OUT / o), "--corpus", str(main["path"]), "--model", m, "--mode", mode, "--dest", str(OUT / o / "phieu_giao_vien")]; p |= {"title": f"Phiếu giáo viên, {C.nice(m, m)}", "url": "http://127.0.0.1:8765"}
        p["mode"] = mode
    paid = kind in ("run", "deploy") and mode == "live" and not p["local"]
    if paid:
        a.append("--yes"); hosts = sorted({C.HOST.get(cfgs[n]["key"], cfgs[n]["key"]) for n in names}); p["confirm"] = f"Lượt này gọi API thật và tính tiền. Nội dung bài sẽ được gửi tới {', '.join(hosts)}."
    elif kind in ("run", "deploy") and mode == "live": a.append("--yes")
    p |= {"id": secrets.token_urlsafe(12), "paid": paid, "cmd": "python " + " ".join(f'"{x}"' if " " in x else x for x in a), "argv": a, "t": time.time()}
    with L:
        for k in [k for k, v in PLANS.items() if time.time() - v["t"] > 1800]: del PLANS[k]
        PLANS[p["id"]] = p
    return {k: v for k, v in p.items() if k not in ("argv", "track")}

def start(pid, confirmed):
    with L:
        p = PLANS.get(pid)
        if not p: raise ValueError("Kế hoạch đã hết hạn, hãy xem lại chi phí rồi bấm chạy")
        if p["confirm"] and confirmed is not True: raise ValueError("Cần bạn xác nhận trước khi chạy")
        if p.get("out"): busy(p["out"])
        if p["kind"] == "teacher" and any(j["status"] == "running" and j["kind"] == "teacher" for j in listing()): raise ValueError("Phiếu giáo viên đang mở rồi")
        del PLANS[pid]; j = {k: p.get(k) for k in ("kind", "title", "out", "mode", "local", "paid", "cmd", "track", "url", "est", "single")} | {"id": time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2), "t0": time.time(), "status": "running"}
        log = (JOBS / f"{j['id']}.log").open("wb")
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        pr = subprocess.Popen([python(), *p["argv"]], cwd=PIPE, env=env(p["local"]), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **flags); log.close(); PROCS[j["id"]] = pr; save(j)
    threading.Thread(target=wait, args=(j["id"], pr), daemon=True).start(); return j["id"]

def save(j): t = JOBS / f"{j['id']}.tmp"; t.write_text(json.dumps(j, ensure_ascii=False), "utf-8"); t.replace(JOBS / f"{j['id']}.json")
def wait(i, pr):
    code = pr.wait()
    with L:
        j = read(i); PROCS.pop(i, None); j |= {"t1": time.time(), "code": code, "status": "stopped" if j.get("stopping") else "done" if code == 0 else "failed"}
        if j["status"] == "done" and "| DUNG:" in tail(i): j["status"] = "failed"
        save(j)
def read(i):
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{4}", str(i)) or not (JOBS / f"{i}.json").exists(): raise ValueError("Không có lượt này")
    return json.loads((JOBS / f"{i}.json").read_text("utf-8"))
def tail(i, n=20000):
    f = JOBS / f"{i}.log"; return f.read_bytes()[-n:].decode("utf-8", "replace") if f.exists() else ""
def listing(n=40):
    with L:
        out = []
        for f in sorted(JOBS.glob("*.json"), reverse=True)[:n]:
            j = json.loads(f.read_text("utf-8"))
            if j["status"] == "running" and j["id"] not in PROCS: j |= {"status": "lost"}  # web app da tat giua chung
            out.append(j)
        return out
def stop(i):
    with L:
        pr = PROCS.get(i)
        if not pr: raise ValueError("Lượt này không còn chạy")
        j = read(i); j["stopping"] = True; save(j)
    if os.name == "nt": subprocess.run(["taskkill", "/PID", str(pr.pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    else: os.killpg(pr.pid, signal.SIGTERM)

def progress(j):
    t = j.get("track")
    if not t: return None
    ids, passes, need = set(t["ids"]), set(t["passes"]), {r for s in t["systems"] for r in ROLES[s]}; total = len(ids) * len(passes) * len(need); L_ = []; feed = []
    for n in t["names"]:
        f = OUT / j["out"] / f"cache_{j['mode']}_{n}.jsonl"; R = C.calls(f) if f.exists() else []; done = {(c["essay_id"], c["pass_id"], c["role"]) for c in R if c["ok"] and c["essay_id"] in ids and c["pass_id"] in passes and c["role"] in need}
        L_.append({"key": n, "name": C.nice(n, next((e["name"] for e in j.get("est") or [] if e["key"] == n), n)), "done": len(done), "total": total, "usd": sum(c["cost"] for c in R), "calls": len(R), "bad": sum(not c["ok"] for c in R), "tokens": sum((c["tokens_in"] or 0) + (c["tokens_out"] or 0) for c in R)})
        if R: feed = [{"essay": c["essay_id"], "role": c["role"], "stage": C.stage(c["role"]), "ok": c["ok"], "ms": round(c["ms"] or 0), "tokens": (c["tokens_in"] or 0) + (c["tokens_out"] or 0), "name": L_[-1]["name"]} for c in R[-8:]][::-1]
    return {"models": L_, "feed": feed, "done": sum(x["done"] for x in L_), "total": total * len(L_)}

def job_view(i):
    j = next((x for x in listing(10000) if x["id"] == i), None)
    if not j: raise ValueError("Không có lượt này")
    t = j.get("track") or {"ids": [""], "names": [""]}
    return {k: v for k, v in j.items() if k != "track"} | {"first": {"id": t["ids"][0], "key": t["names"][0]}, "log": tail(i), "progress": progress(j), "now": time.time()}
