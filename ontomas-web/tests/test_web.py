"""Chay tren ban sao cua pipeline trong thu muc tam, khong goi mang."""
import http.client, json, os, shutil, sys, tempfile, threading, time
from pathlib import Path
import pytest
WEB = Path(__file__).resolve().parents[1]; T = Path(tempfile.mkdtemp(prefix="ontomas_web_")); SRC = Path(os.environ.get("ONTOMAS_PIPELINE") or WEB.parent / "ontomas-run")
shutil.copytree(SRC, T / "p", ignore=shutil.ignore_patterns("out", "prompts", ".venv", ".env", "config.lock.json", "vi_du_gia_lap", "__pycache__", ".pytest_cache"))
for k in [k for k in os.environ if k.endswith("_API_KEY")]: del os.environ[k]
def rec(i, split): h = {"TR": 5 + i % 3, "CC": 6, "LR": 5, "GRA": 6}; return {"essay_id": f"S{i:03d}", "student_id_anon": f"H{i}", "split": split, "prompt_id": "P25", "prompt_text": "Do you agree?", "prompt_parts": [{"part_id": "P1", "description": "Position"}], "essay_text": "One <script>alert(1)</script> two three four five six seven eight nine ten. " * 8, "human_scores": h}
(T / "c.jsonl").write_text("".join(json.dumps(rec(i, "dev" if i < 12 else "test")) + "\n" for i in range(16)), "utf-8")
MF = T / "p/models.json"; _m = {k: v for k, v in json.loads(MF.read_text("utf-8")).items() if k in ("gemma", "deepseek", "glm")}; MF.write_text(json.dumps(_m | {"khac": _m["glm"] | {"group": "other", "key": "KHAC_API_KEY", "base_url": "https://khac.example/v1"}}), "utf-8")
os.environ |= {"ONTOMAS_PIPELINE": str(T / "p"), "ONTOMAS_CORPUS": str(T / "c.jsonl"), "ONTOMAS_STATE": str(T / "s")}; sys.path.insert(0, str(WEB))
import app, cau_hinh as K, core as C, jobs as J, khoa as Y, loi as E, registry as R
C.CFG["ollama"] = "http://127.0.0.1:9"; SV = app.serve(0); PORT = SV.server_address[1]; threading.Thread(target=SV.serve_forever, daemon=True).start()
RUN = dict(kind="run", corpus="main", split="dev", models=["gemma"], systems=["M3"], passes=["pass1_t0"], prompt="b2", mode="mock", out="t1")

def call(path, body=None, host=None, token=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=60); c.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None, {"Host": host or f"127.0.0.1:{PORT}", "X-OntoMAS": app.TOKEN if token is None else token}); r = c.getresponse(); b = r.read(); return r.status, (json.loads(b) if "json" in r.headers["Content-Type"] else b)
def finish(i):
    for _ in range(300):
        s, j = call("/api/job?id=" + i)
        if j["status"] != "running": return j
        time.sleep(.1)
    raise AssertionError("qua lau")
def go(**k): s, p = call("/api/plan", RUN | k); assert s == 200, p; s, r = call("/api/start", {"plan": p["id"], "confirm": True}); assert s == 200, r; return finish(r["id"])

def test_other_sites_cannot_call():
    assert call("/api/overview", host="evil.example")[0] == 403 and call("/api/plan", RUN, token="x")[0] == 403 and call("/api/plan", RUN, host="evil.example")[0] == 403
def test_static_cannot_escape():
    for p in ("/../app.py", "/%2e%2e/app.py", "/..%2fcore.py", "/../../p/.env"): assert call(p)[0] == 404
def test_key_value_never_leaves(monkeypatch):
    (T / "p/.env").write_text("DEEPINFRA_API_KEY=sk-BIMAT\n", "utf-8")
    try:
        s, o = call("/api/overview"); m = {x["key"]: x["ready"] for x in o["models"]}; assert m["gemma"] and not m["khac"]; assert "BIMAT" not in json.dumps([o, call("/api/benchmarks")[1]])
        s, p = call("/api/plan", RUN | {"mode": "live", "out": "tra"}); assert s == 200 and p["paid"] and p["confirm"] and "BIMAT" not in json.dumps(p); assert 0 < p["est"][0]["usd"][0] < p["est"][0]["usd"][1] <= 1
        assert call("/api/start", {"plan": p["id"]})[0] == 400 and call("/api/start", {"plan": p["id"], "confirm": "true"})[0] == 400 and not (C.OUT / "tra").exists()
        s, e = call("/api/plan", RUN | {"mode": "live", "split": "test"}); assert s == 400 and "khóa" in e["error"]
    finally: (T / "p/.env").unlink()
def test_live_needs_key(): s, e = call("/api/plan", RUN | {"mode": "live"}); assert s == 400 and "DEEPINFRA_API_KEY" in e["error"]
@pytest.mark.parametrize("k,v", [("out", "../x"), ("out", "a b"), ("out", ""), ("out", "con"), ("models", ["la"]), ("models", []), ("systems", ["M3", "--yes"]), ("split", "all"), ("passes", "pass1_t0"), ("workers", 99), ("mode", "x"), ("kind", "release"), ("corpus", "/etc/passwd"), ("cap", "nan")])
def test_bad_input(k, v): assert call("/api/plan", RUN | {k: v})[0] == 400
def test_full_mock_run():
    j = go(systems=list(C.SYSTEMS)); assert j["status"] == "done", j["log"]; assert j["progress"]["done"] == j["progress"]["total"] == 12 * (5 + 5 + 7 + 1 + 6 + 7)
    s, r = call("/api/run?id=t1"); p = r["parts"][0]; M = {m["system"]: m for m in p["metrics"]["dev"]}; assert len(p["rows"]) == 84 and len(M) == 7
    rows = [x for x in p["rows"] if x["sys"] == "M3"]; assert abs(M["M3"]["mae"] - sum(abs(x["band"] - x["human"]) for x in rows) / 12) < 1e-3
    s, a = call("/api/audit?run=t1&mode=mock&key=gemma&system=M3&id=S001"); t = a["essay"]["text"]; assert all(t[x["start_char"]:x["end_char"]] == x["quote"] for x in a["spans"] if x["verified"] is True)
    s, o = call("/api/overview"); assert o["board"] == [] and all(x["state"] == "todo" for x in o["journey"][1:])  # gia lap khong duoc tinh
    assert call("/api/file?run=t1&name=../../models.json")[0] == 400 and call("/api/file?run=t1&name=log_mock_gemma.csv")[0] == 200
    s, e = call("/api/plan", RUN | {"prompt": "b1"}); assert s == 400 and "b2" in e["error"]
    s, p = call("/api/plan", {"kind": "report", "out": "t1", "mode": "mock", "split": "dev"}); j = finish(call("/api/start", {"plan": p["id"]})[1]["id"]); assert j["status"] == "done" and "bao_cao" in j["log"]
def test_plan_used_once():
    p = call("/api/plan", RUN | {"out": "t2"})[1]; r = call("/api/start", {"plan": p["id"]})[1]; assert call("/api/start", {"plan": p["id"]})[0] == 400; finish(r["id"])
def test_own_essay():
    assert call("/api/own", {"essay": "ngan", "prompt": "x", "parts": ""})[0] == 400; s, r = call("/api/own", {"essay": "Many people think cooking matters. " * 10, "prompt": "Should children cook?", "parts": "A\nB"}); assert s == 200
    j = go(corpus=r["id"], split="probe", out="bai1"); assert j["status"] == "done"; assert call("/api/run?id=bai1")[1]["parts"][0]["rows"][0]["human"] is None
def test_lock_rules():
    assert call("/api/plan", RUN | {"kind": "deploy", "corpus": "probe"})[0] == 400
    go(out="t3"); s, p = call("/api/plan", {"kind": "lock", "out": "t3", "prompt": "b2", "models": ["gemma"], "mode": "live"}); assert s == 200 and p["confirm"]; assert call("/api/start", {"plan": p["id"]})[0] == 400
    j = finish(call("/api/start", {"plan": p["id"], "confirm": True})[1]["id"]); assert j["status"] == "failed" and not C.LOCK.exists()  # khong co ket qua that thi khong khoa duoc
def test_outside_writer_blocks_but_own_finished_run_does_not():
    go(out="t4"); f = C.OUT / "t4/cache_mock_gemma.jsonl"; now = time.time() + 1; L = C.OUT / "t4/log_mock_gemma.csv"; os.utime(L, (now - 50, now - 50)); os.utime(f, (now - 40, now - 40)); assert call("/api/plan", RUN | {"out": "t4"})[0] == 200
    os.utime(f, (now, now)); s, e = call("/api/plan", RUN | {"out": "t4"}); assert s == 400 and "chương trình khác" in e["error"]
def test_blind_key_is_hidden():
    go(out="t5"); d = C.OUT / "t5/phieu_giao_vien"; d.mkdir(); (d / "layer2_key_KHONG_MO.json").write_text("{}", "utf-8"); assert "KHONG_MO" not in json.dumps(call("/api/run?id=t5")[1]) and call("/api/file?run=t5&name=phieu_giao_vien/layer2_key_KHONG_MO.json")[0] == 400
def test_baseline_without_m3_has_no_risk():
    j = go(systems=["M0-1"], out="t6"); assert j["status"] == "done"; s, r = call("/api/run?id=t6"); assert s == 200 and r["parts"][0]["rows"][0]["risk"] is None and r["parts"][0]["metrics"]["dev"][0]["review"] is None and r["parts"][0]["metrics"]["dev"][0]["mae"] is not None
    assert call("/api/audit?run=t6&mode=mock&key=gemma&system=M0-1&id=S001")[1]["risk"] is None and call("/api/overview")[0] == 200 and call("/api/benchmarks")[0] == 200
def test_prompt_edit_and_run():
    b2 = {f["id"]: f for f in call("/api/prompt?v=b2")[1]["fields"]}; f = next(f for f in b2.values() if "stage1_extractor" in f["roles"] and f["editable"] and "stance_clear" in f["text"]); new = f["text"] + "\r\nKeep {braces} and <b>tags</b>."
    P = {"version": "b2", "corpus": "main", "id": "S001", "role": "stage1_extractor", "changes": {f["id"]: new}}; s, p = call("/api/prompt/preview", P); assert s == 200 and "Keep {braces} and <b>tags</b>." in p["system"] and "\r" not in p["system"] and "alert(1)" in p["user"]
    assert call("/api/prompt/save", {"base": "b2", "changes": {}})[0] == 400 and call("/api/prompt/save", {"base": "b2", "changes": {"khong-co": "x"}})[0] == 400 and call("/api/prompt/save", {"base": "../b2", "changes": {f["id"]: new}})[0] == 400 and call("/api/prompt/save", {"base": "b2", "changes": {f["id"]: 5}})[0] == 400
    lock = next(x for x in b2.values() if not x["editable"]); assert call("/api/prompt/save", {"base": "b2", "changes": {lock["id"]: "x"}})[0] == 400
    slot = next(x for x in b2.values() if x["editable"] and x["slots"]); assert call("/api/prompt/save", {"base": "b2", "changes": {slot["id"]: "khong con cho trong"}})[0] == 400
    assert call("/api/prompt/save", {"base": "b2", "changes": {f["id"]: new}}, token="x")[0] == 403; assert [v["name"] for v in call("/api/overview")[1]["prompts"]] == ["b1", "b2"]  # cac lan bi tu choi khong de lai ban nao
    s, r = call("/api/prompt/save", {"base": "b2", "changes": {f["id"]: new}, "note": "thu"}); assert s == 200, r; n = r["name"]; V = {v["name"]: v for v in call("/api/overview")[1]["prompts"]}; assert V[n]["note"] == "thu" and V[n]["base"] == "b2" and not V[n]["builtin"]
    assert {x["id"]: x["text"] for x in call("/api/prompt?v=b2")[1]["fields"]} == {k: x["text"] for k, x in b2.items()}
    j = go(prompt=n, out="t7"); assert j["status"] == "done", j["log"]; assert call("/api/run?id=t7")[1]["parts"][0]["prompt"] == n; sent = [json.loads(l) for l in (C.OUT / "t7/cache_mock_gemma.jsonl").read_text("utf-8").splitlines()]; assert len(sent) >= 60
    s, e = call("/api/plan", RUN | {"prompt": "b2", "out": "t7"}); assert s == 400 and n in e["error"]
    assert call("/api/plan", RUN | {"prompt": "b99"})[0] == 400
def test_output_ratio_is_measured(monkeypatch):
    row = lambda m, n: [{"ok": True, "model": m, "tokens_in": 100, "tokens_out": o} for o in [n] * 20]
    monkeypatch.setattr(C, "run_dirs", lambda: {T: []}); f = T / "cache_live_x.jsonl"; f.write_text("", "utf-8"); R = []; monkeypatch.setattr(C, "calls", lambda p: R)
    assert J.out_ratio("a") == (None, "mock"); R += row("b", 30); assert J.out_ratio("a") == (.3, "all"); R += row("a", 10); assert J.out_ratio("a") == (.1, "own"); f.unlink()
NEW = {"name": "Thử Nghiệm", "service": "deepinfra", "model": "org/Thu-1", "price_in": "0,5", "price_out": 1, "level": "none", "temperature": True, "seed": True}
def ms(): return {m["key"]: m for m in call("/api/overview")[1]["models"]}
def test_model_crud():
    M = ms(); assert {k for k, m in M.items() if m["shown"]} == {"gemma", "deepseek", "glm"}; before = json.loads(MF.read_text("utf-8"))
    s, r = call("/api/model/save", NEW); assert s == 200, r; k = r["key"]; c = json.loads(MF.read_text("utf-8")); assert {x: c[x] for x in before} == before and c[k]["price"] == [.5, 1.0] and c[k]["extra"] == {"reasoning_effort": "none"} and c[k]["key"] == "DEEPINFRA_API_KEY"; assert ms()[k]["shown"] and ms()[k]["name"] == "Thử Nghiệm"
    assert go(models=[k], out="m1")["status"] == "done"; assert call("/api/model/save", NEW)[0] == 400  # trung ten
    s, r = call("/api/model/save", NEW | {"key": k, "name": "Tên mới", "service": "openai", "level": "low"}); c = json.loads(MF.read_text("utf-8"))[k]; assert s == 200 and c["key"] == "OPENAI_API_KEY" and c["extra"] == {"store": False, "reasoning_effort": "low"} and c["max_param"] == "max_completion_tokens"
    assert call("/api/model/show", {"key": k, "on": False})[0] == 200 and not ms()[k]["shown"]; assert call("/api/model/delete", {"key": k})[0] == 200 and k not in ms() and json.loads(MF.read_text("utf-8")) == before; assert call("/api/run?id=m1")[1]["parts"] == [] and "m1" not in [r["id"] for r in call("/api/overview")[1]["runs"]] and (C.OUT / "m1").exists()
    assert call("/api/model/delete", {"key": "x"})[0] == 400 and call("/api/model/save", NEW, token="x")[0] == 403
@pytest.mark.parametrize("k,v", [("name", ""), ("model", "a b"), ("model", ""), ("service", "x"), ("price_in", ""), ("price_out", "-1"), ("price_in", "nan"), ("level", "x"), ("max_tokens", "9"), ("max_tokens", "a")])
def test_model_bad_input(k, v): b = MF.read_bytes(); assert call("/api/model/save", NEW | {k: v})[0] == 400 and MF.read_bytes() == b
def test_known_key_stays_with_its_host():
    X = NEW | {"service": "other", "env": "TOGETHER_API_KEY"}
    for d in ({"env": "DEEPINFRA_API_KEY", "base_url": "https://evil.example/v1"}, {"base_url": "http://evil.example/v1"}, {"base_url": "https://a@evil.example"}, {"env": "PATH", "base_url": "https://a.example/v1"}): assert call("/api/model/save", X | d)[0] == 400
def test_locked_and_used_models(monkeypatch):
    from ontomas.gate import write_lock, verify_lock
    ok = lambda: verify_lock(C.LOCK, "b2", MF, ["gemma"], None) == ""; write_lock(C.LOCK, "b2", MF, ["gemma"], {}, "x", "")
    try:
        assert ok(); s, r = call("/api/model/save", NEW | {"name": "Khoa"}); assert s == 200 and ok(); assert call("/api/model/save", NEW | {"key": "gemma"})[0] == 400 and call("/api/model/delete", {"key": "gemma"})[0] == 400; assert call("/api/model/show", {"key": "gemma", "on": False})[0] == 200 and ok(); call("/api/model/show", {"key": "gemma", "on": True})
        k = r["key"]; d = C.OUT / "m2"; d.mkdir(); (d / f"cache_live_{k}.jsonl").write_text("{}\n", "utf-8"); assert call("/api/model/save", NEW | {"key": k, "name": "Khoa 2", "price_in": 2})[0] == 200; s, e = call("/api/model/save", NEW | {"key": k, "name": "Khoa 2", "level": "low"}); assert s == 400 and "hân bản" in e["error"]
        assert call("/api/model/delete", {"key": k})[0] == 200; s, r = call("/api/model/save", NEW | {"name": "Khoa"}); assert r["key"] != k; call("/api/model/delete", {"key": r["key"]}); assert ok()  # ma cu khong dung lai
        shutil.rmtree(d)
    finally: C.LOCK.unlink()
def test_copied_run_is_counted_once():
    r = {"ok": True, "essay_id": "S001", "pass_id": "pass1_t0", "role": "stage1_extractor", "model": "m", "tokens_in": 10, "tokens_out": 5, "ms": 9}; L = [json.dumps(r | {"usd": u}) + "\n" for u in (.25, .5)]; ds = [C.OUT / n for n in ("k1", "k2")]; before = C.spent()
    for d, t in zip(ds, (L[:1], L)): d.mkdir(); (d / "cache_live_deepseek.jsonl").write_text("".join(t), "utf-8")
    try: a = C.spent()["deepseek"]; b = before.get("deepseek", {"usd": 0, "calls": 0}); assert abs(a["usd"] - b["usd"] - .75) < 1e-9 and a["calls"] - b["calls"] == 2
    finally: [shutil.rmtree(d) for d in ds]
def test_partial_cache_line(tmp_path):
    f = tmp_path / "cache_live_x.jsonl"; a = json.dumps({"ok": True, "essay_id": "S1", "role": "r", "usd": 1}); f.write_text(a + "\n" + a[:20], "utf-8"); assert len(C.calls(f)) == 1
    with f.open("a", encoding="utf-8") as h: h.write(a[20:] + "\n")
    assert len(C.calls(f)) == 2

# ---------- API key
ENV, DI = T / "p/.env", "DEEPINFRA_API_KEY"
@pytest.fixture
def keys(monkeypatch):
    sent = []; ans = {}; monkeypatch.setattr(Y, "ask", lambda s, v: sent.append((s["url"], v)) or ans.get("code", 200)); yield sent, ans
    if ENV.exists(): ENV.unlink()
def test_key_saved_but_never_returned(keys, capfd):
    sent, _ = keys; old = b"\xef\xbb\xbf# ghi chu\r\nLANGFUSE_SECRET_KEY=lf-GIU\r\nDEEPINFRA_API_KEY=\r\nKHAC_API_KEY=k-GIU\r\nDEEPINFRA_API_KEY=cu-THUA\r\n"; ENV.write_bytes(old); v = "di-BIMAT_0123456789=="
    s, r = call("/api/key/save", {"env": DI, "value": f"  {v}\n"}); assert s == 200 and r["check"] == "yes"; assert ENV.read_bytes() == b"\xef\xbb\xbf# ghi chu\r\nLANGFUSE_SECRET_KEY=lf-GIU\r\nDEEPINFRA_API_KEY=" + v.encode() + b"\r\nKHAC_API_KEY=k-GIU\r\n"
    assert sent == [("https://api.deepinfra.com/v1/openai", v)] and [p.name for p in (T / "p").glob(".env*") if p.name != ".env.example"] == [".env"]
    from ontomas.llm import load_env
    try: load_env(ENV); assert os.environ[DI] == v
    finally: [os.environ.pop(k, None) for k in (DI, "LANGFUSE_SECRET_KEY", "KHAC_API_KEY")]
    seen = [json.dumps(r)]
    for p in app.GET:
        for q in ("", "?id=main", "?corpus=main&id=S001", "?v=b2"): b = call(p + q)[1]; seen.append(b.decode() if isinstance(b, bytes) else json.dumps(b))
    seen += [json.dumps(call("/api/key/test", {"env": DI})[1]), json.dumps(call("/api/plan", RUN | {"mode": "live", "out": "k1"})[1])]; out = capfd.readouterr()
    for t in [*seen, out.out, out.err]: assert "BIMAT" not in t and "GIU" not in t
    s, r = call("/api/key/delete", {"env": DI}); assert s == 200 and {k["env"]: k["state"] for k in r["keys"]}[DI] == "" and b"BIMAT" not in ENV.read_bytes() and b"k-GIU" in ENV.read_bytes()
@pytest.mark.parametrize("v", ["", "   ", "a b c d e f g", "abcdefgh\nX=1", "abcdefgh\rX=1", '"abcdefgh"', "abc'defgh", "x" * 501, "khóa-có-dấu", "ngan", "DEEPINFRA_API_KEY=abcdefgh", None, 5, "abcdefgh\x00", "abc\\defgh"])
def test_bad_key_is_refused(keys, v): s, e = call("/api/key/save", {"env": DI, "value": v}); assert s == 400 and not ENV.exists() and keys[0] == [] and (not v or len(str(v)) < 6 or str(v) not in e["error"])
def test_key_only_for_known_service(keys):
    for e in ("PATH", "EVIL_API_KEY", "", None, "deepinfra_api_key", ["x"]): assert call("/api/key/save", {"env": e, "value": "abcdefgh"})[0] == 400
    assert call("/api/key/save", {"env": DI, "value": "abcdefgh", "url": "https://evil.example"})[0] == 200 and keys[0][-1][0] == "https://api.deepinfra.com/v1/openai"; assert call("/api/key/save", {"env": DI, "value": "abcdefgh"}, token="x")[0] == 403
def test_rejected_key_is_not_saved(keys):
    keys[1]["code"] = 401; s, e = call("/api/key/save", {"env": DI, "value": "di-SAIROI99"}); assert s == 400 and "SAIROI" not in e["error"] and not ENV.exists()
    keys[1]["code"] = None; s, r = call("/api/key/save", {"env": DI, "value": "di-MATMANG99"}); assert s == 200 and r["check"] == "unknown" and "MATMANG" in ENV.read_text()  # khong co mang thi van luu, noi ro la chua kiem tra
def test_key_from_system_env_or_running_job_blocks_edit(keys, monkeypatch):
    monkeypatch.setenv(DI, "tu-he-dieu-hanh"); s, e = call("/api/key/save", {"env": DI, "value": "abcdefgh"}); assert s == 400 and "biến môi trường" in e["error"] and call("/api/key/delete", {"env": DI})[0] == 400; assert {k["env"]: k["state"] for k in call("/api/keys")[1]["keys"]}[DI] == "os"
    monkeypatch.delenv(DI); monkeypatch.setattr(J, "listing", lambda n=40: [{"id": "x", "status": "running"}]); s, e = call("/api/key/save", {"env": DI, "value": "abcdefgh"}); assert s == 400 and "lượt chạy" in e["error"] and not ENV.exists()
def test_key_check_does_not_follow_redirects():
    import http.server
    hit = []
    class B(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            hit.append(self.path); self.send_response(302 if self.path.endswith("/models") else 200); self.send_header("Location", "/khac"); self.end_headers()
    s = http.server.HTTPServer(("127.0.0.1", 0), B); threading.Thread(target=s.serve_forever, daemon=True).start(); assert Y.ask({"url": f"http://127.0.0.1:{s.server_address[1]}/v1", "provider": "openai"}, "abcdefgh") == 302 and hit == ["/v1/models"]; s.shutdown()
    assert Y.ask({"url": "http://127.0.0.1:9/v1", "provider": "openai"}, "abcdefgh") is None
def test_unknown_service_needs_proof(monkeypatch):  # co dich vu tra loi 200 ca khi khong co key, khi do 200 khong chung minh gi
    s = {"id": "other", "url": "x", "provider": "openai"}; monkeypatch.setattr(Y, "ask", lambda s, v: 200); assert Y.probe(s, "k") == "unknown"; monkeypatch.setattr(Y, "ask", lambda s, v: 200 if v else 401); assert Y.probe(s, "k") == "yes"

# ---------- cau hinh rieng
def test_config_makes_copies(keys):
    b = json.loads(MF.read_text("utf-8")); base = call("/api/overview")[1]["configs"]; assert {c["key"] for c in base} == {"gemma", "deepseek", "glm"} and all(c["base"] for c in base)
    D = {"name": "Thử 1", "key": "glm", "prompt": "b2", "level": "none", "max_tokens": "", "cap": "0,20"}
    s, c = call("/api/config/save", D); assert s == 200 and c["key"] == "glm" and c["prompt"] == "b2" and c["cap"] == .2 and json.loads(MF.read_text("utf-8")) == b  # khong doi thong so thi khong tao model
    s, c2 = call("/api/config/save", D | {"name": "Thử 2", "level": "low", "max_tokens": 8192}); m = json.loads(MF.read_text("utf-8")); assert s == 200 and c2["key"] not in b and {k: m[k] for k in b} == b and m[c2["key"]]["extra"]["reasoning_effort"] == "low" and m[c2["key"]]["max_tokens"] == 8192 and m[c2["key"]]["model"] == b["glm"]["model"]
    s, c3 = call("/api/config/save", D | {"name": "Thử 3", "level": "low", "max_tokens": 8192}); assert c3["key"] == c2["key"]  # thong so giong het thi dung lai ban sao cu
    f = next(f for f in call("/api/prompt?v=b2")[1]["fields"] if f["id"] == "who"); s, c4 = call("/api/config/save", D | {"name": "Thử 4", "changes": {"who": f["text"] + " Be fair."}}); assert s == 200 and c4["prompt"] not in ("b1", "b2") and call("/api/prompt?v=b2")[1]["fields"][0]["text"] == f["text"]
    n = len(C.versions())
    for x in ({"name": ""}, {"name": "thử 1"}, {"name": "a", "key": "x"}, {"name": "a", "prompt": "b99"}, {"name": "a", "cap": "0"}, {"name": "a", "cap": "abc"}, {"name": "a", "level": "x", "changes": {"who": "Moi"}}, {"name": "a", "max_tokens": 9, "changes": {"who": "Moi"}}): assert call("/api/config/save", D | x)[0] == 400
    assert len(C.versions()) == n; L = call("/api/overview")[1]["configs"]; assert [c["name"] for c in L if not c["base"]] == ["Thử 1", "Thử 2", "Thử 3", "Thử 4"]; assert go(models=[c2["key"]], prompt=c4["prompt"], out="ch1")["status"] == "done"
    for c in (c, c2, c3, c4): assert call("/api/config/delete", {"id": c["id"]})[0] == 200
    assert call("/api/config/delete", {"id": "goc:glm"})[0] == 400 and call("/api/model/delete", {"key": c2["key"]})[0] == 200

# ---------- bai da cham
def test_graded_list():
    go(out="g1"); shutil.copytree(C.OUT / "g1", C.OUT / "g2"); s, g = call("/api/graded"); R1 = [r for r in g["rows"] if r["run"] in ("g1", "g2")]; assert len(R1) == 12 and all(r["src"] == "dev" and r["words"] and r["h"]["band"] and r["s"]["TR"] and not r["hidden"] for r in R1)  # ban chep khong lam mot bai hien hai lan
    u = R1[0]["uid"]; assert call("/api/graded/hide", {"id": u, "on": True})[0] == 200 and next(r for r in call("/api/graded")[1]["rows"] if r["uid"] == u)["hidden"]; call("/api/graded/hide", {"id": u, "on": False}); assert not C.hidden() and call("/api/graded/hide", {"id": 5})[0] == 400
    i = call("/api/own", {"essay": "Cooking is good. " * 12 + "\nChildren should learn it early in life.", "prompt": "Should children cook?", "parts": "A"})[1]["id"]; e = C.opened(C.corpus(i))[0][0]; assert e.paragraph_count == 2 and e.paragraphs_ok
    go(corpus=i, split="probe", out="g3"); r = next(r for r in call("/api/graded")[1]["rows"] if r["run"] == "g3"); assert r["src"] == "own" and r["h"] is None and r["text"].startswith("Should"); a = call(f"/api/audit?run=g3&mode=mock&key=gemma&system=M3&id={r['id']}")[1]; assert a["paragraphs"] == 2 and a["prompt"] == "b2" and a["kind"] == "own" and a["tuned"] is False
def test_paragraph_split():
    f = C.split_paragraphs; assert f("A b.\r\nC d.") == "A b.\n\nC d." and f("A b\nc d.") == "A b\nc d." and f("A.\n\nB.\nC.") == "A.\n\nB.\nC." and f(" A. \n") == "A."
def test_real_cost_is_shown():
    assert C.billed({"usd": 5, "usage_raw": {"estimated_cost": .25}}) == .25 and C.billed({"usd": 5, "usage_raw": None}) == 5 and C.billed({}) == 0 and C.billed({"usd": 5, "usage_raw": {"estimated_cost": 0}}) == 0

# ---------- tim loi
def test_error_labels(): assert E.label("TYPOS", "MORFOLOGIK_RULE_EN_US") == "Chính tả" and E.label("TYPOS", "IT_IS") == "Nhầm từ" and E.label("GRAMMAR", "PEOPLE_VBZ") == "Chia động từ" and E.label("GRAMMAR", "MANY_NN") == "Số ít, số nhiều" and E.label("GRAMMAR", "DEPEND_ON") == "Giới từ" and E.label("GRAMMAR", "LA_LAM") == "Ngữ pháp" and E.label("MISC", "ENGLISH_WORD_REPEAT_RULE") == "Lặp từ"
def test_without_java(monkeypatch):
    monkeypatch.setattr(E, "java", lambda: None); assert call("/api/loi")[1]["state"] == "java" and call("/api/loi/check", {"text": "He go."})[1]["state"] == "java"; assert call("/api/loi/setup", {})[0] == 400 and call("/api/loi/check", {"text": ""})[0] == 400 and call("/api/loi/check", {"text": "a" * 20001})[0] == 400
@pytest.mark.skipif(E.status()["state"] != "ok", reason="may nay chua co LanguageTool")
def test_errors_have_positions():
    t = "Nowaday many people says cooking is important 😀. I am agree with it because of the enviroment."; s, r = call("/api/loi/check", {"text": t}); assert s == 200 and r["state"] == "ok"; G = {t[x["s"]:x["e"]]: (x["fix"], x["label"]) for x in r["errors"]}; assert G["Nowaday"] == ("Nowadays", "Chính tả") and G["says"] == ("say", "Chia động từ") and G["enviroment"] == ("environment", "Chính tả")
    from ontomas.langcheck import count
    assert sorted(count({"x": t})["x"]) == sorted((sum(x["typo"] for x in r["errors"]), sum(not x["typo"] for x in r["errors"]))); E.S["tool"] and E.close(); assert call("/api/loi/check", {"text": t})[1] == r and E.S["tool"] is None  # lan sau doc tu bo nho, khong mo lai may
def test_single_job_links_to_its_result():
    s, o = call("/api/own", {"prompt": "Do you agree or disagree?", "parts": "State a position", "essay": "I agree because cooking helps children eat well every day. " * 6}); assert s == 200
    j = go(corpus=o["id"], split="probe", out="bai-don"); assert j["single"] and j["first"] == {"id": o["id"][4:], "key": "gemma"} and "track" not in j
    s, a = call(f"/api/audit?run=bai-don&mode=mock&key=gemma&system=M3&id={j['first']['id']}"); assert s == 200 and a["kind"] == "own"
    assert not go(out="ca-bo")["single"]; assert {x["id"]: x["single"] for x in call("/api/overview")[1]["jobs"]}[j["id"]]
def test_overview_reports_static_report_file(): assert call("/api/overview")[1]["report"] == (WEB / "static/bao-cao.html").exists()

# ---------- muc Dang chay
import dang_chay as D, subprocess
def cmd(*a, **k): return D.parse(["python", "-m", "ontomas", *a], k.get("t0", 5.0), str(T / "p"))
def lines(d, key, ids, roles, p="pass1_t0", model="google/gemma-4-31B-it", mode="live", bad=0):
    d.mkdir(parents=True, exist_ok=True); L = [{"ok": True, "essay_id": i, "pass_id": p, "role": r, "model": model, "tokens_in": 10, "tokens_out": 5, "usd": .5, "ms": 900, "text": "CHU-CUA-BAI", "usage_raw": {"estimated_cost": .01}} for i in ids for r in roles] + [{"ok": False, "err": "x", "essay_id": ids[0], "pass_id": p, "role": roles[0], "model": model, "usd": 0, "ms": 1}] * bad
    with (d / f"cache_{mode}_{key}.jsonl").open("a", encoding="utf-8") as f: f.write("".join(json.dumps(x) + "\n" for x in L))
@pytest.fixture
def fresh(monkeypatch):
    for d in (D._grp, D._seen, D._rate, D._met): d.clear()
    now = []; monkeypatch.setattr(D, "LAST", 999); monkeypatch.setattr(D, "KEEP", 0); monkeypatch.setattr(D, "procs", lambda: list(now)); yield now
    for d in (D._grp, D._seen, D._rate, D._met): d.clear()
def test_running_reads_the_command():
    p = cmd("run", "--corpus", str(T / "c.jsonl"), "--models=a,b", "--systems", "M3", "--mode", "live", "--yes", "--max-usd", "0.24", "--replicate", "2", "--out", "out/x/low"); assert p["out"] == (T / "p/out/x/low_lap2").resolve() and p["names"] == "a,b" and p["cap"] == .24 and p["mode"] == "live" and p["split"] == "dev"
    assert D.parse(["C:\\x\\python.exe", "C:\\p\\ontomas\\__main__.py", "run"], 1, None)["mode"] == "mock"
    for a in (["python", "app.py"], ["python", "-m", "ontomas"], ["python", "-m", "ontomas", "report"], ["python", "-c", "ontomas"], []): assert D.parse(a, 1, None) is None
def test_running_sees_a_real_process():
    d = T / "gia"; (d / "ontomas").mkdir(parents=True); (d / "ontomas/__main__.py").write_text("import time; time.sleep(60)", "utf-8"); out = T / "p/out/that"
    q = subprocess.Popen([sys.executable, "-m", "ontomas", "run", "--models", "gemma", "--out", str(out)], cwd=d)
    try:
        for _ in range(40):
            D._P["t"] = 0; p = [x for x in D.procs() if x["out"] == out.resolve()]
            if p: break
            time.sleep(.1)
        assert len(p) == 1 and p[0]["names"] == "gemma" and abs(time.time() - p[0]["t0"]) < 60
    finally: q.kill(); q.wait(); D._P["t"] = 0
def test_running_counts_repeats_of_other_model_file(fresh):
    mf = T / "rieng.json"; mf.write_text(json.dumps({"suy_low": json.loads(MF.read_text("utf-8"))["gemma"]}), "utf-8"); need = J.ROLES["M3"]
    for i in (1, 2): fresh.append(cmd("run", "--corpus", str(T / "c.jsonl"), "--models", "suy_low", "--systems", "M3", "--mode", "live", "--model-file", str(mf), "--replicate", str(i), "--out", "out/nhom/low", "--prompt", "b3", t0=100.0 + i))
    lines(T / "p/out/nhom/low_lap1", "suy_low", [f"S{i:03d}" for i in range(12)], need); lines(T / "p/out/nhom/low_lap2", "suy_low", ["S000", "S001"], need[:3], bad=2); lines(T / "p/out/nhom/low_lap2", "suy_low", ["S014"], need)
    s, v = call("/api/running"); r, = [x for x in v["running"] if x["out"] == "nhom/low"]; a, b = r["parts"]; assert r["reps"] == 2 and r["t0"] == 101 and r["source"] == "lenh" and r["inside"] and not r["open"] and call("/api/overview")[1]["live"] == len(v["running"])
    assert (a["done"], a["total"], a["essays"], a["of"]) == (60, 60, 12, 12) and (b["done"], b["essays"], b["bad"]) == (6, 0, 2); assert a["usd"] == pytest.approx(.6) and "suy_low" in a["name"] and a["name"].endswith("lần 1") and "CHU-CUA-BAI" not in json.dumps(v)
    fresh.pop(0); r, = [x for x in call("/api/running")[1]["running"] if x["out"] == "nhom/low"]; assert r["reps"] == 2  # lan 1 xong truoc van duoc dem
    lines(T / "p/out/nhom/low_lap2", "suy_low", [f"S{i:03d}" for i in range(2, 12)], need); fresh.clear(); v = call("/api/running")[1]
    r, = [x for x in v["recent"] if x["out"] == "nhom/low"]; assert r["essays"] == 22 and r["of"] == 24 and r["reps"] == 2
def test_running_without_process_list(fresh):
    lines(T / "p/out/ngoai", "gemma", ["S000", "S001"], J.ROLES["M3"]); v = call("/api/running")[1]; r, = [x for x in v["running"] if x["out"] == "ngoai"]; assert r["guess"] and r["parts"][0]["total"] is None and r["parts"][0]["essays"] == 2 and r["t0"] is None
    f = T / "p/out/ngoai/cache_live_gemma.jsonl"; os.utime(f, (time.time() - 900,) * 2); v = call("/api/running")[1]; assert not [x for x in v["running"] if x["out"] == "ngoai"] and [x for x in v["recent"] if x["out"] == "ngoai"]
def test_running_web_job(fresh, monkeypatch):
    j = go(out="chayweb"); v = call("/api/running")[1]; assert [x["status"] for x in v["recent"] if x["out"] == "chayweb"] == ["done"] and not [x for x in v["running"] if x["out"] == "chayweb"]
    L = J.listing; monkeypatch.setattr(J, "listing", lambda n=40: [x | {"status": "running"} if x["id"] == j["id"] else x for x in L(n)]); v = call("/api/running")[1]; r, = [x for x in v["running"] if x.get("job") == j["id"]]
    assert r["source"] == "web" and r["parts"][0]["done"] == r["parts"][0]["total"] == 60 and r["names"] and not [x for x in v["recent"] if x["out"] == "chayweb"]
def test_running_hides_dropped_models(fresh):
    lines(T / "p/out/cu", "bo_roi", ["S000"], J.ROLES["M3"], model="hang/da-bo"); os.utime(T / "p/out/cu/cache_live_bo_roi.jsonl", (time.time() - 900,) * 2); assert not [x for x in call("/api/running")[1]["recent"] if x["out"] == "cu"]
def test_running_cost_belongs_to_its_own_models(fresh):
    a = go(out="haimodel", models=["gemma"]); b = go(out="haimodel", models=["glm"]); d = T / "p/out/haimodel"; lines(d, "gemma", ["S000"], ["stage1_extractor"], mode="mock"); lines(d, "glm", ["S000"], ["stage1_extractor"] * 3, mode="mock")
    u = {x["id"]: x["usd"] for x in call("/api/running")[1]["recent"] if x["out"] == "haimodel"}; assert u[a["id"]] == pytest.approx(.01) and u[b["id"]] == pytest.approx(.03)
def test_other_config_of_a_used_model_is_counted_with_it():
    d = T / "p/out/rieng"; lines(d, "suy_low", ["S000"], ["stage1_extractor"] * 2); lines(d, "bo_roi", ["S000"], ["stage1_extractor"], model="hang/da-bo"); O = call("/api/overview")[1]
    r, = [x for x in O["runs"] if x["id"] == "rieng"]; assert r["extra"] and not any(x["extra"] for x in O["runs"] if {p["key"] for p in x["parts"]} & {"gemma", "glm"}); g = next(m["name"] for m in O["models"] if m["key"] == "gemma"); assert [p["name"] for p in r["parts"]] == [f"{g} (suy_low)"] and [u["key"] for u in call("/api/run?id=rieng")[1]["usage"]] == ["suy_low"]
    b = O["spend"][g]["usd"]; lines(d, "suy_low", ["S001"], ["stage1_extractor"]); assert call("/api/overview")[1]["spend"][g]["usd"] == pytest.approx(b + .01)
def test_published_numbers_add_up():
    D = json.loads((WEB / "static/ket-qua.json").read_text("utf-8")); W, c, X = D["work"], D["cost"], D["reason"]; P = W["parts"].values(); assert sum(p["graded"] for p in P) == W["graded"] and sum(p["calls"] for p in P) == c["calls"] and abs(sum(p["usd"] for p in P) - c["total"]) < .011
    assert abs(sum(c["models"].values()) + c["other"] - c["total"]) < .006
    for l in X["levels"].values(): assert l["graded"] == X["n"] * X["reps"] and all(abs(sum(r[i] for r in l["runs"]) / 3 - l[k]) < 1e-3 for i, k in ((0, "mae"), (1, "qwk")))
