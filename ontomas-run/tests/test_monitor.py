"""Langfuse: chay lenh run that voi hai may chu gia (nha cung cap va Langfuse) tren may nay."""
import csv, gzip, json, os, subprocess, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import pytest
from ontomas import monitor
ROOT = Path(__file__).resolve().parent.parent; PROBE = [json.loads(l) for l in (ROOT / "probe/probe.jsonl").read_text("utf-8").splitlines() if l.strip()]; QUOTE = " ".join(PROBE[0]["essay_text"].split()[3:12])

def answer(s, name=""):
    t = s["type"]
    if t == "object": return {k: answer(v, k) for k, v in s["properties"].items()}
    return [answer(s["items"], name)] if t == "array" else 6 if t == "integer" else False if t == "boolean" else s["enum"][0] if "enum" in s else QUOTE if name == "quote" else ""

@pytest.fixture
def servers():
    got = []
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def reply(self, d, kind="application/json"): self.send_response(200); self.send_header("content-type", kind); self.send_header("content-length", str(len(d))); self.end_headers(); self.wfile.write(d)
        def do_GET(self): self.reply(b"{}")
        def do_POST(self):
            b = self.rfile.read(int(self.headers["content-length"]))
            if "chat/completions" not in self.path: got.append(gzip.decompress(b) if self.headers.get("content-encoding") == "gzip" else b); return self.reply(b"", "application/x-protobuf")
            b = json.loads(b); a = json.dumps(answer(b["response_format"]["json_schema"]["schema"])); self.reply(json.dumps({"id": "c", "object": "chat.completion", "created": 1, "model": b["model"], "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": a}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}}).encode())
    s = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start(); yield f"http://127.0.0.1:{s.server_port}", got; s.shutdown()

def run(tmp, url, lf, usd="1"):
    m = json.loads((ROOT / "models.json").read_text("utf-8")); m["gemma"]["base_url"] = url + "/v1"; (tmp / "m.json").write_text(json.dumps(m)); env = os.environ | {"DEEPINFRA_API_KEY": "k", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "LANGFUSE_PUBLIC_KEY": "pk-lf-x" if lf else "", "LANGFUSE_SECRET_KEY": "sk-lf-x" if lf else "", "LANGFUSE_BASE_URL": lf or ""}
    p = subprocess.run([sys.executable, "-m", "ontomas", "run", "--corpus", "probe/probe.jsonl", "--split", "probe", "--models", "gemma", "--model-file", str(tmp / "m.json"), "--prompt", "b2", "--mode", "live", "--yes", "--max-usd", usd, "--out", str(tmp / "o")], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=100)
    assert p.returncode == 0, p.stderr; return p.stdout + p.stderr, [json.loads(l) for l in (tmp / "o/cache_live_gemma.jsonl").read_text("utf-8").splitlines()], (tmp / "o/log_live_gemma.csv").read_text("utf-8")

def spans(got):
    Q = pytest.importorskip("opentelemetry.proto.collector.trace.v1.trace_service_pb2").ExportTraceServiceRequest; out = []
    for b in got: q = Q(); q.ParseFromString(b); out += [{a.key: a.value.string_value for a in s.attributes} for rs in q.resource_spans for ss in rs.scope_spans for s in ss.spans]
    return out

def test_every_call_is_reported_without_essay_content(servers, tmp_path):
    pytest.importorskip("langfuse"); url, got = servers; _, cache, _ = run(tmp_path, url, url); s = spans(got); assert len(s) == len(cache) > 20 and all(json.loads(a["langfuse.observation.usage_details"]) == {"input": 1000, "output": 100} for a in s)
    sent = b"".join(got); words = [w for r in PROBE for w in (r["essay_text"], r["prompt_text"])]; assert not [g for t in words for i in range(len(t.split()) - 3) if (g := " ".join(t.split()[i:i + 4])).encode() in sent]
    assert not any(r["essay_id"].encode() in sent for r in PROBE) and b"criterion" not in sent and b"examiner" not in sent and b"sk-lf-x" not in sent
def test_budget_stop_still_sends_what_was_spent(servers, tmp_path):
    pytest.importorskip("langfuse"); url, got = servers; out, cache, _ = run(tmp_path, url, url, "0.0006"); assert "DUNG" in out and 0 < len(cache) < 20 and len(spans(got)) == len(cache)
def test_scores_are_the_same_without_langfuse_or_when_it_is_down(servers, tmp_path):
    url, got = servers; rows = []
    for n, lf in (("off", None), ("down", "http://127.0.0.1:1")): (tmp_path / n).mkdir(); rows.append([{k: v for k, v in r.items() if k != "latency_ms"} for r in csv.DictReader(run(tmp_path / n, url, lf)[2].splitlines())])
    assert rows[0] == rows[1] and len(rows[0]) == 14 and got == []
def test_each_token_is_counted_once():
    u = monitor.usage_details; assert u({"prompt_tokens_details": {"cached_tokens": 1000, "cache_write_tokens": 100}}, 1500, 50) == {"input": 400, "output": 50, "input_cache_read": 1000, "input_cache_creation": 100}
    assert u({"cache_read_input_tokens": 7, "cache_creation_input_tokens": None}, 1500, 50) == {"input": 1500, "output": 50, "input_cache_read": 7} and u(None, 5, 6) == {"input": 5, "output": 6}
