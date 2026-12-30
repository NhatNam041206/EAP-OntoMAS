"""Duong goi that, nhung toi may chu gia tren may nay: kiem tra tham so gui di va cach doc ket qua."""
import json, os, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import pytest
from ontomas import systems
from ontomas.data import load
from ontomas.llm import BadOutput, BudgetStop, Client
ROOT = Path(__file__).resolve().parent.parent; CFG = json.loads((ROOT / "models.json").read_text("utf-8")) | json.loads((ROOT / "tests/dich_vu_khac.json").read_text("utf-8")); E = load(ROOT / "probe/probe.jsonl")[0][0]
ANSWER = json.dumps({"TR": 6, "CC": 6, "LR": 6, "GRA": 5, "evidence": [{"criterion": "TR", "quote": "some health problem"}]})

@pytest.fixture
def server():
    seen = []
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            b = json.loads(self.rfile.read(int(self.headers["content-length"]))); seen.append((self.path, b))
            if "messages" in self.path and "chat" not in self.path:
                r = {"id": "m", "type": "message", "role": "assistant", "model": b["model"], "content": [{"type": "text", "text": ANSWER}], "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 7}}
            else:
                r = {"id": "c", "object": "chat.completion", "created": 1, "model": b["model"], "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": ANSWER}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1300, "estimated_cost": 0.0012, "prompt_tokens_details": {"cached_tokens": 40}}}
            d = json.dumps(r).encode(); self.send_response(200); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(d))); self.end_headers(); self.wfile.write(d)
    s = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start(); yield f"http://127.0.0.1:{s.server_port}", seen; s.shutdown()

@pytest.mark.parametrize("name", list(CFG))
def test_wire(name, server, tmp_path, monkeypatch):
    url, seen = server; cfg = CFG[name] | {"base_url": url}
    monkeypatch.setenv(cfg["key"], "k"); monkeypatch.setenv("ANTHROPIC_BASE_URL", url); monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    c = Client(name, cfg, tmp_path, "live", 1.0); r = systems.run_system(c, E, "pass2_t03", "M0-1"); b = seen[0][1]
    assert r["rounded_band"] == 6.0 and r["verified_quote_count"] == 1
    assert ("temperature" in b) == cfg["temperature"] and ("seed" in b) == cfg["seed"]
    out = 100 if name == "thu_a" else 300  # token suy luan bi tinh tien du khong nam trong completion_tokens
    assert c.spent == pytest.approx((1000 * cfg["price"][0] + out * cfg["price"][1]) / 1e6)
    assert (b["output_config"]["format"] if name == "thu_a" else b["response_format"])["type"] == "json_schema"
    u = json.loads((tmp_path / f"cache_live_{name}.jsonl").read_text("utf-8"))["usage_raw"]  # so lieu goc cua nha cung cap, de doi chieu hoa don
    assert u["cache_read_input_tokens"] == 7 if name == "thu_a" else u["estimated_cost"] == .0012 and u["prompt_tokens_details"]["cached_tokens"] == 40
    assert "k" not in (tmp_path / f"cache_live_{name}.jsonl").read_text("utf-8").split('"')

BAD = {"rao dau": ("```json\n" + ANSWER + "\n```", True), "suy luan": ("<think>{ hmm }</think>\n" + ANSWER, True), "band le": (ANSWER.replace('"TR": 6', '"TR": 6.5'), False), "band chu": (ANSWER.replace('"TR": 6', '"TR": "6"'), False), "band 12": (ANSWER.replace('"TR": 6', '"TR": 12'), False),
       "thieu quote": (ANSWER.replace('"quote"', '"q"'), False), "quote null": (ANSWER.replace('"some health problem"', "null"), False), "tieu chi la": (ANSWER.replace('"criterion": "TR"', '"criterion": "XX"'), False), "cut": (ANSWER[:30], False), "rong": ("", False), "mang": ("[]", False)}
@pytest.mark.parametrize("case", list(BAD))
def test_odd_answers_never_enter_the_cache(case, tmp_path, monkeypatch):
    text, ok = BAD[case]; c = Client("gemma", CFG["gemma"], tmp_path); monkeypatch.setattr(c, "_mock", lambda e, b: (text, 1, 1, "stop", None))
    if ok: assert systems.run_system(c, E, "pass1_t0", "M0-1")["rounded_band"] == 6
    else:
        with pytest.raises(BadOutput): systems.run_system(c, E, "pass1_t0", "M0-1")
        assert not c.cache and not Client("gemma", CFG["gemma"], tmp_path).cache

SPEND = [("gemma", 401, "bad key", 1), ("thu_a", 401, "bad key", 1), ("gemma", 429, "insufficient_quota", 1), ("gemma", 429, "organization_spend_limit_exceeded", 1), ("gemma", 429, "project_spend_limit_exceeded", 1), ("gemma", 429, "api_key_spend_limit_exceeded", 1), ("thu_a", 400, "You have reached your specified API usage limits.", 1),
         ("thu_a", 400, "You have reached your specified workspace API usage limits.", 1), ("thu_a", 429, "enforced_spend_limit_reached", 1), ("thu_g", 429, "loi chua biet", 5), ("gemma", 400, "bai nay bi loi", 5)]
@pytest.mark.parametrize("name,code,msg,calls", SPEND)
def test_refusal_stops_the_run(name, code, msg, calls, tmp_path, monkeypatch):
    """Het tien hay cham han muc: dung ngay. Loi khong ro: dung sau 5 lan hong lien tiep, khong chay het ca tap."""
    n = []
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self): self.rfile.read(int(self.headers["content-length"])); n.append(1); d = json.dumps({"error": {"message": msg, "code": msg}}).encode(); self.send_response(code); self.send_header("x-should-retry", "false"); self.send_header("content-length", str(len(d))); self.end_headers(); self.wfile.write(d)
    s = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start(); url = f"http://127.0.0.1:{s.server_port}"; monkeypatch.setenv(CFG[name]["key"], "secret-key-123"); monkeypatch.setenv("ANTHROPIC_BASE_URL", url); monkeypatch.setenv("NO_PROXY", "127.0.0.1"); c = Client(name, CFG[name] | {"base_url": url}, tmp_path, "live", 1.0); seen = []
    for _ in range(8):
        with pytest.raises(Exception) as x: systems.run_system(c, E, "pass1_t0", "M0-1")
        seen.append(isinstance(x.value, BudgetStop))
    s.shutdown(); assert len(n) == calls and seen == [i >= calls - 1 for i in range(8)] and str(code) in str(x.value) and "secret-key-123" not in str(x.value)

def test_warns_once_when_the_model_reorders_fields(tmp_path, monkeypatch, capsys):  # Ollama 0.40 xep khoa theo bang chu cai
    monkeypatch.setenv("DEEPINFRA_API_KEY", "k"); sch = systems.obj(spans=systems.arr(systems.STR), a_flag=systems.BOOL); out = {}
    def ask(c, essay_role): return c.call(essay=E, pass_id="pass1_t0", role=essay_role, system="s", user="u", schema_name="n", schema=sch, temperature=0, check=lambda d: None)
    for n, t in (("dung", '{"spans": [], "a_flag": true}'), ("sai", '{"a_flag": true, "spans": []}')):
        (tmp_path / n).mkdir(); c = Client("gemma", CFG["gemma"], tmp_path / n, "live", 1.0); c._live = lambda b, t=t: (t, 1, 1, "stop", None); ask(c, "r1"); ask(c, "r2"); out[n] = capsys.readouterr().out.count("CHU Y")
    assert out == {"dung": 0, "sai": 1}
