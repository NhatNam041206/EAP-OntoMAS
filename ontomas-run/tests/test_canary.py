"""Lenh canary voi nha cung cap gia: chay dung thi khong dung oan, moi loai bat thuong phai dung ngay tai luot do."""
import argparse, json, re, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import pytest
from ontomas import CRIT, canary
from ontomas.data import load
ROOT = Path(__file__).resolve().parent.parent; KEY = "sk-bi-mat-1234567890"; TEXT = "Many people believe that cities should invest more money in public transport because it reduces traffic and pollution. However, others think that roads are more important for the local economy and daily life."
DEV = [("D1", 6), ("D2", 4), ("D3", 8)]

def corpus(tmp, split="dev"):
    p = tmp / "c.jsonl"; p.write_text("".join(json.dumps({"essay_id": i, "split": split, "prompt_id": "P", "student_id_anon": i, "prompt_text": "Discuss.", "prompt_parts": [{"part_id": "P1", "description": "view"}], "essay_text": f"{TEXT} Essay {i} ends here.", "human_scores": {c: h for c in CRIT}}) + "\n" for i, h in DEV), "utf-8"); return p

def answer(s, words, n, name=""):
    t = s["type"]
    if t == "object": return {k: answer(v, words, n, k) for k, v in s["properties"].items()}
    if t == "array": return [answer(s["items"], words, n, name)]
    if t == "integer": return 5 + n % 3
    return False if t == "boolean" else s["enum"][0] if "enum" in s else words if name == "quote" else ""

@pytest.fixture
def go(tmp_path, monkeypatch, capsys):
    hits, state = [], {"at": 0, "fault": None}
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            b = json.loads(self.rfile.read(int(self.headers["content-length"]))); hits.append(b); n = len(hits); f = state["fault"] if n == state["at"] or state["at"] < 0 else None
            u = b["messages"][1]["content"]; essay = re.search(r"<essay>\n(.*)\n</essay>", u, re.S)[1]; a = answer(b["response_format"]["json_schema"]["schema"], "khong co trong bai" if f == "quote" else " ".join(essay.split()[2:9]), 0 if f == "const" else n)
            use = {"prompt_tokens": 5000, "completion_tokens": 100, "total_tokens": 5100, "estimated_cost": (5000 * .2 + 100 * .4) / 1e6}; out = {"id": "c", "object": "chat.completion", "created": 1, "model": b["model"], "usage": use}; stop, code = "stop", 200
            if f == "order": a = dict(reversed(a.items()))
            if f == "blank" and "spans" in a: a["spans"] = []
            text = json.dumps(a)
            if f == "json": text = text[:-3]
            if f == "cut": stop = "length"
            if f == "think": use |= {"completion_tokens_details": {"reasoning_tokens": 40}}
            if f == "model": out["model"] = "someone/else-7b"
            if f == "usage": use |= {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
            if f == "short": use |= {"prompt_tokens": 20, "total_tokens": 120}
            if f == "price": use |= {"estimated_cost": .01}
            if f == "http": code = 401; out = {"error": {"message": f"Incorrect API key provided: {KEY}"}}
            elif f == "bad": code = 400; out = {"error": {"message": "json_schema is not supported"}}
            else: out["choices"] = [{"index": 0, "finish_reason": stop, "message": {"role": "assistant", "content": text}}]
            d = json.dumps(out).encode(); self.send_response(code); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(d))); self.end_headers(); self.wfile.write(d)
    s = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
    m = json.loads((ROOT / "models.json").read_text("utf-8")); [v.update(base_url=f"http://127.0.0.1:{s.server_port}/v1") for v in m.values()]; (tmp_path / "m.json").write_text(json.dumps(m))
    for k in ("NO_PROXY", "no_proxy"): monkeypatch.setenv(k, "127.0.0.1")
    for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"): monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DEEPINFRA_API_KEY", KEY)
    def run(fault=None, at=0, accept="", **kw):
        state.update(fault=fault, at=at); a = argparse.Namespace(**{"models": "gemma", "corpus": str(corpus(tmp_path)), "dev_ids": "D1,D2,D3", "prompt": "b2", "accept": accept, "max_usd": .5, "mode": "live", "out": str(tmp_path / "o"), "model_file": str(tmp_path / "m.json"), "yes": True} | kw)
        with pytest.raises(SystemExit) as x: canary.cmd_canary(a)
        return x.value.code, (tmp_path / "o/giam_sat_gemma.md").read_text("utf-8"), len(hits), capsys.readouterr().out
    yield run; s.shutdown()

def test_clean_run_passes_and_leaks_nothing(go):
    code, md, n, screen = go(); assert code == 0 and "KHÔNG THẤY BẤT THƯỜNG sau 5 bài" in md and f"{n} lượt gọi" in md and 5 * 31 <= n <= 5 * 36
    w = TEXT.split(); assert not [i for i in range(len(w) - 3) if " ".join(w[i:i + 4]) in md + screen] and KEY not in md + screen and screen.isascii()
    assert go()[2] == n  # chay lai: lay tu cache, khong tra tien lan nua

@pytest.mark.parametrize("fault,mark", [("order", "thu-tu"), ("json", "sai-khuon"), ("cut", "bi-cat"), ("think", "suy-luan"), ("model", "sai-model"), ("usage", "thieu-token"), ("short", "cat-prompt"), ("price", "lech-gia"), ("http", "goi-api"), ("bad", "goi-api")])
@pytest.mark.parametrize("at", [1, 34])  # 34: giua bai thu hai
def test_each_fault_stops_at_that_very_call(go, fault, mark, at):
    code, md, n, screen = go(fault, at); assert code == 3 and f"Mã: {mark}" in md and n == at and KEY not in md + screen and f"Ma: {mark}" in screen

def test_seen_fault_still_stops_from_cache_until_accepted(go):
    assert go("order", 3)[2] == 3; code, md, n, _ = go(); assert code == 3 and n == 3 and "thu-tu" in md
    code, md, n, _ = go(accept="thu-tu"); assert code == 0 and n > 100 and "Đã cho qua (thu-tu)" in md

def test_constant_scores_are_reported(go):
    code, md, _, _ = go("const", -1); assert code == 3 and "Mã: diem-hang-so" in md

def test_no_evidence_stops_after_first_essay(go):
    code, md, n, _ = go("quote", -1); assert code == 3 and "Mã: khong-bang-chung" in md and n <= 36

def test_blank_stage1_stops_at_that_call(go):  # DeepSeek voi b1: 18/30 bai co danh sach trich dan rong, log cuoi van trong binh thuong
    code, md, n, _ = go("blank", -1); assert code == 3 and "danh sách trích dẫn rỗng" in md and n <= 9

def test_only_dev_essays_and_explicit_yes(go, tmp_path):
    a = dict(models="gemma", dev_ids="D1", prompt="b2", accept="", max_usd=.5, mode="live", out=str(tmp_path / "o"), model_file=str(tmp_path / "m.json"))
    with pytest.raises(SystemExit, match="--yes"): canary.cmd_canary(argparse.Namespace(**a, corpus=str(corpus(tmp_path)), yes=False))
    with pytest.raises(SystemExit, match="dev"): canary.cmd_canary(argparse.Namespace(**a, corpus=str(corpus(tmp_path, "test")), yes=True))

def test_result_checks(tmp_path):
    e = load(corpus(tmp_path))[0][0]; good = {(e.essay_id, s): {"TR": "6", "CC": "6", "LR": "6", "GRA": "7", "raw_mean": "6.25", "rounded_band": "6.5", "agent_calls": str(canary.CALLS[s][0]), "initial_unverified_quote_count": "0", "unverified_quote_count": "0"} for s in canary.SYSTEMS}
    q = {"criterion": "TR", "quote": e.text[5:20], "start_char": 5, "end_char": 20, "verified": True}
    def hit(change=None, sp=q, drop=None):
        rows = {k: dict(v) for k, v in good.items()}; g = canary.Guard()
        if change: rows[e.essay_id, "M3"] |= change
        if drop: rows.pop((e.essay_id, drop))
        g.essay(e, rows, {f"M3|{e.essay_id}": [sp]}, []); return g.hit and g.hit[0]
    assert hit() is None and hit({"rounded_band": "6.0"}) == "sai-band" and hit({"agent_calls": "4"}) == "so-luot" and hit(sp=q | {"quote": "khac"}) == "trich-dan" and hit(drop="P2_MATE") == "thieu-dong"
