"""Web app cho pipeline OntoMAS. Chi nghe tren 127.0.0.1, khong can cai them thu vien ngoai moi truong cua pipeline."""
import json, mimetypes, os, secrets, sys, threading, traceback, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import cau_hinh as T, core as C, dang_chay as D, jobs as J, khoa as Y, loi as E, registry as R

STATIC = Path(__file__).resolve().parent / "static"; TOKEN = secrets.token_urlsafe(24); BENCH = Path(__file__).resolve().parent / "benchmarks.json"

def only(rs, ms):
    """Chi giu phan cua cac model dang dung. Tep ket qua tren dia khong bi dong toi."""
    on = {m["key"] for m in ms if m["shown"]}
    L = [r | {"parts": P, "usd": sum(p["usd"] for p in P), "t": max(p["t"] for p in P), "extra": not any(p["key"] in on for p in P)} for r in rs if (P := [p for p in r["parts"] if p["key"] in on or R.variant(p["key"], p["model"], ms)])]; return L
def run_view(q):
    v = C.run_view(q["id"]); ms = R.view()[0]; on = {m["key"] for m in ms if m["shown"]}; return v | {k: [p for p in v[k] if p["key"] in on or R.variant(p["key"], p["model"], ms)] for k in ("parts", "usage")}
def board(on): return [r for r in C.dev_board() if r["key"] in on]

def overview(q):
    js = J.listing(); act = {j["out"] for j in js if j["status"] == "running" and j.get("out")}; rs = C.runs(act, J.ended(js)); cs = C.corpora(); lock = C.lock_view(); main = next((c for c in cs if c["id"] == "main"), None); data = None
    if main:
        try: v = C.corpus_view("main"); data = {"n": len(v["essays"]), "dev": sum(e["split"] == "dev" for e in v["essays"]), "test": sum(e["split"] == "test" for e in v["essays"]), "a1": v["a1"], "bad": sum(not c["ok"] for c in v["checks"]), "checks": len(v["checks"])}
        except (Exception, SystemExit) as x: data = {"error": str(x)}
    ms, ol = R.view(); spend = {}; on = {m["key"] for m in ms if m["shown"]}; mine = only(rs, ms)
    for k, x in C.spent().items():
        v = k if k in on else R.variant(k, x["model"], ms); s = spend.setdefault(C.nice(v, x["model"]) if v else "Các lượt không còn hiện", {"usd": 0, "calls": 0, "tokens": 0, "bad": 0})
        for n in s: s[n] += x[n]
    return {"data": data, "corpora": [{k: c[k] for k in ("id", "name", "kind")} | {"splits": splits(c)} for c in cs], "runs": mine, "hidden_runs": len(rs) - len(mine), "jobs": [{k: j.get(k) for k in ("id", "kind", "title", "status", "t0", "t1", "out", "mode", "local", "paid", "url", "single")} for j in js[:15]], "lock": lock, "prompts": C.versions(), "models": ms, "ollama": ol, "spend": spend, "board": board(on),
            "keys": Y.view(), "configs": T.view(ms), "live": D.count(js, rs), "journey": C.journey(rs, lock, bool(data and data.get("a1")), (data or {}).get("bad", 0)), "report": (STATIC / "bao-cao.html").exists(), "systems": C.SYSTEMS, "passes": list(C.PASSES), "pipeline": str(C.PIPE), "corpus_path": str((C.HERE / C.CFG["corpus"]).resolve())}
def splits(c):
    try: v = [m["split"] for m in C.opened(c)[1].values()]; return {s: v.count(s) for s in dict.fromkeys(v)}
    except (Exception, SystemExit): return {}

def graded(q):
    """Bai da cham, them cac bai tu nhap dang cham hoac cham hong ma chua co diem."""
    L = C.graded(R.shown()); have = {(x["run"], x["id"]) for x in L}; H = C.hidden(); own = {c["id"][4:]: c for c in C.corpora() if c["kind"] == "own"}; new = []
    for j in J.listing(200):
        t = j.get("track") or {}; i = (t.get("ids") or [""])[0]
        if j["kind"] != "run" or i not in own or (j["out"], i) in have or j["status"] == "done": continue
        have.add((j["out"], i)); e = C.opened(own[i])[0][0]; k = t["names"][0]; new.append({"id": i, "uid": "job/" + j["id"], "job": j["id"], "status": j["status"], "run": j["out"], "mode": j["mode"], "key": k, "name": C.nice(k, k), "src": "own", "words": e.word_count, "text": e.prompt_text[:160], "t": j["t0"], "s": None, "band": None, "h": None, "prompt": "", "tuned": False, "hidden": "job/" + j["id"] in H})
    return {"rows": new + L, "models": [[m["key"], m["name"]] for m in R.view()[0] if m["shown"]]}

GET = {"/api/overview": overview, "/api/running": D.view, "/api/graded": graded, "/api/loi": E.status, "/api/keys": Y.view, "/api/corpus": lambda q: C.corpus_view(q["id"]), "/api/essay": lambda q: C.essay_view(q["corpus"], q["id"]), "/api/run": run_view, "/api/audit": lambda q: C.audit_view(q["run"], q["mode"], q["key"], q["system"], q["id"]),
       "/api/prompt": lambda q: C.prompt_view(q["v"]), "/api/job": lambda q: J.job_view(q["id"]), "/api/benchmarks": lambda q: json.loads(BENCH.read_text("utf-8")) | {"board": board(R.shown()), "models": R.view()[0]}}
POST = {"/api/plan": J.plan, "/api/start": lambda d: {"id": J.start(d.get("plan"), d.get("confirm"))}, "/api/stop": lambda d: J.stop(d.get("id")) or {"ok": True}, "/api/prompt/preview": C.prompt_preview, "/api/prompt/save": C.prompt_save, "/api/model/save": R.save, "/api/model/delete": R.delete, "/api/model/show": R.visible, "/api/own": lambda d: {"id": C.add_own(d)},
        "/api/graded/hide": C.hide, "/api/loi/check": E.check, "/api/loi/setup": E.setup, "/api/key/save": Y.save, "/api/key/delete": Y.delete, "/api/key/test": Y.test, "/api/config/save": T.save, "/api/config/delete": T.delete}

class H(BaseHTTPRequestHandler):
    server_version = "OntoMAS"; protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def send(self, code, body, kind="application/json; charset=utf-8", cache="no-store"):
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(b))), ("Cache-Control", cache), ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")): self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)
    def ours(self):  # chan trang web khac goi vao may nay qua ten mien tro ve 127.0.0.1
        p = self.server.server_address[1]; return self.headers.get("Host") in (f"127.0.0.1:{p}", f"localhost:{p}")
    def run(self, fn, arg):
        try: self.send(200, fn(arg))
        except (ValueError, KeyError) as x: self.send(400, {"error": f"Thiếu tham số {x}" if isinstance(x, KeyError) else str(x)})
        except (Exception, SystemExit) as x: traceback.print_exc(); self.send(500, {"error": f"{type(x).__name__}: {x}"})
    def do_GET(self):
        if not self.ours(): return self.send(403, {"error": "Sai địa chỉ"})
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in GET: return self.run(GET[u.path], q)
        if u.path == "/api/file":
            try: f = C.file_path(q.get("run", ""), q.get("name", ""))
            except ValueError as x: return self.send(400, {"error": str(x)})
            return self.send(200, f.read_bytes(), "image/png" if f.suffix == ".png" else "text/plain; charset=utf-8")
        f = (STATIC / (u.path.lstrip("/") or "index.html")).resolve()
        if not f.is_relative_to(STATIC) or not f.is_file(): return self.send(404, {"error": "Không có trang này"})
        b = f.read_bytes(); kind = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml", ".woff2": "font/woff2"}.get(f.suffix) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.name == "index.html": b = b.replace(b"__TOKEN__", TOKEN.encode())
        self.send(200, b, kind + ("; charset=utf-8" if kind.startswith("text") else ""), "no-cache")
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000: self.close_connection = True; return self.send(413, {"error": "Nội dung quá dài"})
        raw = self.rfile.read(n)
        if not self.ours() or not secrets.compare_digest(self.headers.get("X-OntoMAS", "").encode(), TOKEN.encode()): return self.send(403, {"error": "Trang đã cũ, hãy tải lại trang"})
        p = urlparse(self.path).path
        if p not in POST: return self.send(404, {"error": "Không có lệnh này"})
        try: d = json.loads(raw or b"{}"); assert isinstance(d, dict)
        except (ValueError, AssertionError): return self.send(400, {"error": "Dữ liệu gửi lên không hợp lệ"})
        self.run(POST[p], d)

class Server(ThreadingHTTPServer): allow_reuse_address = os.name != "nt"  # tren Windows, co nay cho hai chuong trinh cung chiem mot cong
def serve(port): s = Server(("127.0.0.1", port), H); s.daemon_threads = True; return s

if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr): f.reconfigure(errors="replace")
    port = int(C.CFG["port"]); url = f"http://127.0.0.1:{port}"
    try: s = serve(port)
    except OSError: print(f"Cong {port} dang duoc dung. Co the web app da mo san: {url}"); webbrowser.open(url); sys.exit(1)
    print(f"OntoMAS web: {url}\nPipeline: {C.PIPE}\nGiu cua so nay mo. Ctrl+C de tat.")
    threading.Thread(target=lambda: overview({}), daemon=True).start()  # doc san cac tep ket qua, de trang dau hien ngay
    if "--khong-mo" not in sys.argv: threading.Timer(.6, webbrowser.open, [url]).start()
    try: s.serve_forever()
    except KeyboardInterrupt: print("Da tat web app. Luot dang chay (neu co) co the bi dung theo; chay lai se tiep tuc tu cache.")
