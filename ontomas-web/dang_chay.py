"""Muc Dang chay: luot do web mo va luot mo tu cua so lenh. Chi doc danh sach tien trinh va tep cache, khong dung vao chuong trinh dang chay."""
import json, os, re, threading, time
from collections import defaultdict, deque
from pathlib import Path
import core as C, jobs as J, registry as R

OUT, PIPE, FRESH, LAST, KEEP = C.OUT, C.PIPE, 180, 8, 8
_L, _P, _rate, _grp, _seen, _met, _runs = threading.RLock(), {"t": 0, "v": []}, defaultdict(deque), {}, {}, {}, {}

# ---------- tien trinh python dang chay pipeline
def _linux():
    for d in Path("/proc").iterdir():
        if not d.name.isdigit(): continue
        try: a = (d / "cmdline").read_bytes().decode("utf-8", "replace").split("\0")[:-1]
        except OSError: continue
        if a and "python" in Path(a[0]).name.lower():
            try: yield a, d.stat().st_ctime, os.readlink(d / "cwd")
            except OSError: continue
def _windows():
    import ctypes as c
    from ctypes import wintypes as w
    k, n, s = c.WinDLL("kernel32"), c.WinDLL("ntdll"), c.WinDLL("shell32"); P = c.POINTER
    k.OpenProcess.restype = w.HANDLE; k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]; k.CloseHandle.argtypes = [w.HANDLE]; k.LocalFree.argtypes = [w.HLOCAL]
    k.K32EnumProcesses.argtypes = [P(w.DWORD), w.DWORD, P(w.DWORD)]; k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, P(w.DWORD)]; k.GetProcessTimes.argtypes = [w.HANDLE] + [P(w.FILETIME)] * 4
    n.NtQueryInformationProcess.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.ULONG, P(w.ULONG)]; n.NtQueryInformationProcess.restype = c.c_long
    s.CommandLineToArgvW.argtypes = [w.LPCWSTR, P(c.c_int)]; s.CommandLineToArgvW.restype = P(w.LPWSTR)
    ids, got = (w.DWORD * 8192)(), w.DWORD()
    if not k.K32EnumProcesses(ids, c.sizeof(ids), c.byref(got)): return
    for pid in ids[:got.value // c.sizeof(w.DWORD)]:
        h = k.OpenProcess(0x1000, False, pid)  # chi xin quyen xem thong tin co ban
        if not h: continue
        try:
            name, size = c.create_unicode_buffer(1024), w.DWORD(1024)
            if not k.QueryFullProcessImageNameW(h, 0, name, c.byref(size)) or "python" not in name.value.rsplit("\\", 1)[-1].lower(): continue
            need = w.ULONG(); n.NtQueryInformationProcess(h, 60, None, 0, c.byref(need)); b = c.create_string_buffer(max(need.value, 1024))
            if n.NtQueryInformationProcess(h, 60, b, len(b), c.byref(need)) != 0: continue
            line = c.wstring_at(c.c_void_p.from_buffer(b, c.sizeof(c.c_void_p)).value, c.c_ushort.from_buffer(b).value // 2); num = c.c_int(); v = s.CommandLineToArgvW(line, c.byref(num))
            if not v: continue
            a = [v[i] for i in range(num.value)]; k.LocalFree(c.cast(v, c.c_void_p)); T = [w.FILETIME() for _ in range(4)]; k.GetProcessTimes(h, *[c.byref(t) for t in T])
            yield a, ((T[0].dwHighDateTime << 32) + T[0].dwLowDateTime) / 1e7 - 11644473600, None  # Windows khong cho biet thu muc dang dung
        finally: k.CloseHandle(h)

def parse(a, t0, cwd):
    """Dong lenh "python -m ontomas run …" thanh cac tham so can de tinh tien do. Lenh khac thi tra None."""
    i = next((i + 1 for i, x in enumerate(a) if (x == "ontomas" and i and a[i - 1] == "-m") or x.replace("\\", "/").endswith("ontomas/__main__.py")), None)
    if i is None or i >= len(a) or a[i] not in ("run", "canary", "deploy"): return None
    o, x, base = {}, a[i + 1:], Path(cwd or PIPE)
    while x:
        k = x.pop(0)
        if not k.startswith("--"): continue
        k, eq, v = k[2:].partition("="); o[k] = v if eq else x.pop(0) if x and not x[0].startswith("--") else True
    at = lambda v: (base / v).resolve(); rep = str(o.get("replicate") or 0); out = str(o.get("out") or "out") + (f"_lap{rep}" if rep != "0" else ""); names = str(o.get("models") or o.get("model") or "all")
    n = lambda k, d, f=float: f(o[k]) if isinstance(o.get(k), str) and o[k].replace(".", "", 1).isdigit() else d
    return {"kind": a[i], "out": at(out), "corpus": at(o["corpus"]) if isinstance(o.get("corpus"), str) else None, "split": o.get("split") or ("dev" if a[i] == "run" else ""), "limit": n("limit", 0, int), "names": names, "file": at(o.get("model-file") or PIPE / "models.json"),
            "systems": str(o.get("systems") or "all") if a[i] == "run" else "M3", "passes": str(o.get("passes") or "pass1_t0") if a[i] == "run" else "pass1_t0", "mode": o.get("mode") or "mock", "prompt": o.get("prompt") or "", "cap": n("max-usd", 1.0), "t0": t0}
def procs():
    with _L:
        if time.time() - _P["t"] > 4:
            try: raw = list(_windows() if os.name == "nt" else _linux())
            except Exception: raw = []  # khong xem duoc tien trinh thi van con cach nhin tep cache
            v = {}
            for x in raw:
                p = parse(*x)
                if p and (p["out"] not in v or p["t0"] < v[p["out"]]["t0"]): v[p["out"]] = p  # python trong .venv tren Windows la hai tien trinh cung dong lenh
            _P.update(t=time.time(), v=list(v.values()))
        return _P["v"]

# ---------- tien do
def eta(k, done, total):
    """Con bao lau, tinh tu toc do do duoc trong luc trang dang mo."""
    q, now = _rate[k], time.time()
    if q and (done < q[-1][1] or now - q[-1][0] > 60): q.clear()
    q.append((now, done))
    while now - q[0][0] > 300: q.popleft()
    d, t = done - q[0][1], now - q[0][0]; return (total - done) * t / d if total and d > 0 and t >= 20 else None
def part(f, key, name, ids, passes, need, now_roles=None):
    """Mot model trong mot thu muc. ids rong: khong biet ke hoach, chi dem bai da xong."""
    c = C.calls(f) if f.exists() else []; ok = {(x["essay_id"], x["pass_id"], x["role"]) for x in c if x["ok"]}
    if ids is not None: ok = {x for x in ok if x[0] in ids and x[1] in passes and x[2] in need}
    else: need = {r for r in need if any(x[2] == r for x in ok)}
    g = defaultdict(set); [g[x[:2]].add(x[2]) for x in ok if x[2] in need]; full = sum(len(v) == len(need) for v in g.values()) if need else 0
    total = len(ids) * len(passes) * len(need) if ids is not None else None; last = f.stat().st_mtime if f.exists() else None
    feed = [{"essay": x["essay_id"], "role": x["role"], "stage": C.stage(x["role"]), "pass": x["pass_id"], "ok": x["ok"], "ms": round(x["ms"] or 0), "tokens": (x["tokens_in"] or 0) + (x["tokens_out"] or 0)} for x in c[-6:]][::-1]
    return {"key": key, "model": c[-1]["model"] if c else key, "name": name or C.nice(key, c[-1]["model"] if c else key), "done": sum(len(v & need) for v in g.values()), "total": total, "essays": full, "of": len(ids) * len(passes) if ids is not None else None, "ids": len(ids) if ids is not None else None, "calls": len(c), "bad": sum(not x["ok"] for x in c),
            "tokens": sum((x["tokens_in"] or 0) + (x["tokens_out"] or 0) for x in c), "usd": sum(x["cost"] for x in c), "last": last, "feed": feed, "eta": eta((str(f), len(ids or ())), sum(len(v & need) for v in g.values()), total)}
def where(d):
    try: return Path(d).relative_to(OUT).as_posix(), True
    except ValueError:
        try: return Path(d).relative_to(PIPE).as_posix(), False
        except ValueError: return str(d), False
def from_job(j):
    b = {"id": j["id"], "job": j["id"], "source": "web", "kind": j["kind"], "title": j["title"], "single": j.get("single"), "mode": j.get("mode"), "paid": j.get("paid"), "t0": j["t0"], "out": j.get("out"), "url": j.get("url"), "parts": []}; t = j.get("track")
    if not t: return b
    need = {r for s in t["systems"] for r in J.ROLES[s]}; e = {x["key"]: x for x in j.get("est") or []}
    return b | {"systems": t["systems"], "names": [e.get(n, {}).get("name") or n for n in t["names"]], "cap": next((x.get("cap") for x in e.values()), None), "parts": [part(OUT / j["out"] / f"cache_{j['mode']}_{n}.jsonl", n, e.get(n, {}).get("name"), set(t["ids"]), set(t["passes"]), need) for n in t["names"]]}
def from_proc(p):
    try: cfgs = json.loads(p["file"].read_text("utf-8"))
    except (OSError, ValueError): cfgs = {}
    names = list(cfgs) if p["names"] == "all" else p["names"].split(","); S = list(C.SYSTEMS) if p["systems"] == "all" else [s for s in p["systems"].split(",") if s in J.ROLES]; ps = set(C.PASSES) if p["passes"] == "all" else set(p["passes"].split(",")); ids = None
    if p["kind"] == "run" and p["corpus"]:
        try:
            es, meta, _ = C.opened({"path": p["corpus"]}); L = [e.essay_id for e in es if p["split"] in ("all", meta[e.essay_id]["split"])]; ids = set(L[:p["limit"] or None])
        except (Exception, SystemExit): ids = None
    need = {r for s in S for r in J.ROLES[s]}; rel, inside = where(p["out"])
    return {"id": "lenh:" + rel, "source": "lenh", "kind": p["kind"], "title": "", "mode": p["mode"], "paid": p["mode"] == "live", "t0": p["t0"], "out": rel, "inside": inside, "split": p["split"], "systems": S, "prompt": p["prompt"], "cap": p["cap"],
            "parts": [part(p["out"] / f"cache_{p['mode']}_{n}.jsonl", n, (cfgs.get(n) or {}).get("name") or C.nice(n, (cfgs.get(n) or {}).get("model", n)), ids, ps, need) for n in names]}
def from_files(r):
    """Khong thay tien trinh, nhung cache vua duoc ghi va chua co bang diem moi hon."""
    d = OUT / r["id"]; keep = {m["key"]: m["name"] for m in R.view()[0]}; L = [p for p in r["parts"] if p["t"] == p["tc"] and time.time() - p["tc"] < FRESH]
    return {"id": "tep:" + r["id"], "source": "lenh", "guess": True, "kind": "run", "title": "", "mode": L[0]["mode"], "paid": L[0]["mode"] == "live", "t0": None, "out": r["id"], "inside": True, "systems": [], "cap": None,
            "parts": [part(d / f"cache_{p['mode']}_{p['key']}.jsonl", p["key"], keep.get(p["key"]), None, None, {x for v in J.ROLES.values() for x in v}) for p in L]}

# ---------- gom lai cho trang web
def base(out): return re.sub(r"_lap\d+$", "", str(out))  # --replicate 1, 2, 3 cua cung mot lenh la mot luot co nhieu lan lap
def mine(p, ms): return any(m["shown"] and m["key"] == p["key"] for m in ms) or bool(R.variant(p["key"], p["model"], ms))
def merge(b, L):
    """Nhieu lan lap thanh mot muc. Bai xong, chi phi, luot goi cong don; moi lan lap giu thanh tien do rieng."""
    names = list(dict.fromkeys(p["name"] for x in L for p in x["parts"])); ms = R.view()[0]; x = L[0]; r = lambda y: (m := re.search(r"_lap(\d+)$", y["out"])) and int(m[1]) or 0; L = sorted(L, key=r)
    if len(L) == 1: return x | {"names": names, "reps": 1, "open": x["inside"] and any(mine(p, ms) for p in x["parts"])}
    return x | {"id": "nhom:" + b, "out": base(x["out"]), "names": names, "reps": len(L), "open": False, "t0": min((y["t0"] for y in L if y["t0"]), default=None), "parts": [p | {"name": f"{p['name']}, lần {r(y)}" if r(y) else p["name"]} for y in L for p in y["parts"]]}
def active(js, rs):
    run = [j for j in js if j["status"] == "running"]; mine = {(OUT / j["out"]).resolve() for j in run if j.get("out")}; P = [p for p in procs() if p["out"] not in mine]; known = mine | {p["out"] for p in P}; _met.update({o: time.time() for o in known})
    # da tung thay tien trinh ma nay khong con thi luot do da ket thuc, du tep vua moi ghi
    return run, P, [r for r in rs if r["outside"] and (o := (OUT / r["id"]).resolve()) not in known and max(p["tc"] for p in r["parts"]) > _met.get(o, 0) + 8]
def folders(js):
    """Doc lai moi thu muc ket qua kha nang, ma danh sach nay it doi: giu 8 giay, tru khi co luot web vua mo hay vua xong."""
    k = [(j["id"], j["status"]) for j in js]
    if _runs.get("k") != k or time.time() - _runs["t"] > KEEP: _runs.update(k=k, v=C.runs({j["out"] for j in js if j["status"] == "running" and j.get("out")}, J.ended(js)), t=time.time())
    return _runs["v"]
def count(js, rs): run, P, F = active(js, rs); return len(run) + len({base(p["out"]) for p in P} | {base((OUT / r["id"]).resolve()) for r in F})
def view(_=None):
    with _L:
        js = J.listing(); rs = folders(js); run, P, F = active(js, rs); now = time.time(); live = defaultdict(dict)
        for p in P: live[base(p["out"])][p["out"]] = from_proc(p)
        for r in F: live[base((OUT / r["id"]).resolve())].setdefault((OUT / r["id"]).resolve(), from_files(r))
        for b, L in live.items():  # lan lap xong truoc van dem cung cac lan dang chay
            g = _grp.get(b); g = g if g and now - g["t"] < 600 else {"P": {}}; _grp[b] = g; g["t"] = now; g["P"] |= {p["out"]: p for p in P if base(p["out"]) == b}
            for o, p in g["P"].items():
                if o not in L: L[o] = from_proc(p)
        for b in [b for b in _grp if b not in live]:  # vua ket thuc: tinh lai lan cuoi khi tep da ghi xong
            g = _grp.pop(b)
            if g["P"]: x = merge(b, [from_proc(p) for p in g["P"].values()]); _seen[b] = {k: x[k] for k in ("id", "source", "title", "kind", "out", "mode", "paid", "names", "reps", "open")} | {"usd": sum(p["usd"] for p in x["parts"]), "essays": sum(p["essays"] for p in x["parts"]), "of": sum(p["of"] or 0 for p in x["parts"]) or None, "t": max((p["last"] or 0 for p in x["parts"]), default=0) or now, "status": "ended"}
        ms = R.view()[0]; by = {r["id"]: r for r in rs}; done = []; have = set(); old = defaultdict(list)
        for j in js:
            if j.get("out"): have.add(base((OUT / j["out"]).resolve()))
            if j["status"] == "running": continue
            r = by.get(j.get("out")) if j.get("track") else None; done.append({"id": j["id"], "job": j["id"], "source": "web", "single": j.get("single"), "kind": j["kind"], "title": j["title"], "names": [e["name"] for e in j.get("est") or []] if j.get("track") else [], "out": j.get("out"), "mode": j.get("mode"), "paid": j.get("paid"), "t": j.get("t1") or j["t0"], "status": j["status"], "usd": sum(p["usd"] for p in r["parts"] if p["key"] in j["track"]["names"] and p["mode"] == j.get("mode")) if r else None})
        for r in rs:
            b = base((OUT / r["id"]).resolve()); Q = [p for p in r["parts"] if mine(p, ms)]
            if Q and b not in have and b not in live and b not in _seen: old[b].append(r | {"parts": Q})
        for b, L in old.items(): Q = [p for r in L for p in r["parts"]]; done.append({"id": "tep:" + base(L[0]["id"]), "source": "lenh", "kind": "run", "title": "", "out": base(L[0]["id"]) if len(L) > 1 else L[0]["id"], "reps": len(L), "open": len(L) == 1, "mode": Q[0]["mode"], "paid": Q[0]["mode"] == "live", "names": list(dict.fromkeys(p["name"] for p in Q)), "t": max(p["t"] for p in Q), "status": "ended", "usd": sum(p["usd"] for p in Q) if any(p["calls"] for p in Q) else None})
        done += [v for b, v in _seen.items() if b not in live]
        return {"running": [from_job(j) for j in run] + [merge(b, list(L.values())) for b, L in live.items()], "recent": sorted(done, key=lambda d: -d["t"])[:LAST], "now": now}
