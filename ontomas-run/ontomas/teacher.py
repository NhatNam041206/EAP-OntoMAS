"""Cong cu cho giao vien, chay tren may nha truong (127.0.0.1). Thoi gian tinh khi cua so dang mo. Che do mu khong gui the AI toi trinh duyet."""
import json, random
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from . import CRIT, layers as Y, rules
from .data import ielts_round, load
from .publish import sanitize
PAGE = Path(__file__).with_name("teacher.html")

class App:
    def __init__(self, corpus, cards_file, spans_file, out, systems=("M3", "M1", "M0-1"), n2=36, n3=64):
        from .stats import r1_score
        essays, meta, sha = load(corpus); C, S = (json.loads(Path(f).read_text("utf-8")) for f in (cards_file, spans_file))
        if {C["corpus_sha256"], S["corpus_sha256"]} != {sha}: raise SystemExit("The kiem toan khong cung ban du lieu voi corpus.")
        self.E, out = {e.essay_id: e for e in essays}, Path(out); self.cards = {k: sanitize(c) for k, c in C["items"].items()}; test = [e for e, m in meta.items() if m["split"] == "test"]
        ids = Y.pick_layer2({e: meta[e] for e in test if any(f"{s}|{e}" in S["items"] for s in systems)}, n2); self.items, key = Y.layer2_items(essays, S["items"], ids, list(systems)); out.mkdir(parents=True, exist_ok=True)
        (out / "layer2_key_KHONG_MO.json").write_text(json.dumps(key), "utf-8"); (out / "layer2_essays.json").write_text(json.dumps(ids), "utf-8")
        esc = sorted((e for e in test if e in self.cards), key=lambda e: (-self.cards[e]["router_risk_score"], -self.cards[e]["unresolved_flag_count"], random.Random(e).random()))[:n3]
        self.plan = Y.schedule(esc, {e: self.cards[e]["provisional_rounded_band"] for e in esc}); self.s2, self.s3 = Y.Sheet(out / "layer2_audit.csv", Y.L2), Y.Sheet(out / "layer3_trials.csv", Y.L3)

    def base(self, e): x = self.E[e]; return {"essay_id": e, "prompt": x.prompt_text, "parts": [list(p) for p in x.parts], "words": x.word_count}

    def next2(self, who):
        done = {(r["essay_id"], r["blind_system_code"], r["span_id"]) for r in self.s2.rows() if r["auditor_id"] == who}; left = [i for i in self.items if (i["essay_id"], i["blind_system_code"], i["span_id"]) not in done]
        if not left: return {"done": True, "total": len(self.items)}
        i = left[0]; t = self.E[i["essay_id"]].text; a, b = (i["start_char"], i["end_char"]) if i.get("verified") else (0, 0)
        return {**self.base(i["essay_id"]), "n": len(self.items) - len(left) + 1, "total": len(self.items), "text": [t[:a], t[a:b], t[b:]], "item": {k: i.get(k, "") for k in ("blind_system_code", "span_id", "criterion", "kind", "quote", "text")}}

    def save2(self, who, d):
        i = next((i for i in self.items if (i["essay_id"], i["blind_system_code"], i["span_id"]) == (d["essay_id"], d["blind_system_code"], d["span_id"])), None)
        if not i or not who.strip(): raise ValueError("Không có mục này")
        q, s = d.get("quote_status", ""), d["descriptor_status"]
        if i["kind"] == "part": q, ok = "not_applicable", s in Y.PART
        else: ok = q in Y.QUOTE and s in Y.DESC
        if not ok: raise ValueError("Bạn chưa chọn đủ")
        return self.s2.add({"record_id": f"{who}_{i['essay_id']}_{i['blind_system_code']}_{i['span_id']}", "auditor_id": who, **{k: i[k] for k in ("essay_id", "blind_system_code", "span_id", "criterion")}, "quote_status": q, "descriptor_status": s, "substring_match_auto": i.get("verified", ""), "notes": str(d.get("notes", ""))[:500]}, ["record_id"])

    def next3(self, who):
        mine = [t for t in self.plan if t["teacher_id"] == who]
        if not mine: raise ValueError("Mã giáo viên phải là T1, T2, T3 hoặc T4")
        done = {r["trial_id"] for r in self.s3.rows()}; left = [t for t in mine if t["trial_id"] not in done]
        if not left: return {"done": True, "total": len(mine)}
        t = left[0]; return {**self.base(t["essay_id"]), "text": [self.E[t["essay_id"]].text, "", ""], "n": len(mine) - len(left) + 1, "total": len(mine), "trial_id": t["trial_id"], "period": t["period"], "condition": t["condition"], "card": self.cards[t["essay_id"]] if t["condition"] == "audit_card" else None, "ku_text": {k: rules.KUS[k]["text"] for k in self.cards[t["essay_id"]]["triggered_ku_ids"]} if t["condition"] == "audit_card" else {}}

    def save3(self, who, d):
        t = self.next3(who)
        if t.get("done") or t["trial_id"] != d["trial_id"]: raise ValueError("Phải chấm đúng thứ tự")
        s, sec, conf = [d["scores"].get(c) for c in CRIT], d["review_time_sec"], d["confidence"]
        if not all(type(v) is int and 0 <= v <= 9 for v in s) or type(conf) is not int or not 1 <= conf <= 5 or not isinstance(sec, (int, float)) or not 0 < sec < 14400: raise ValueError("Điểm, độ chắc chắn hoặc thời gian không hợp lệ")
        p = next(x for x in self.plan if x["trial_id"] == t["trial_id"]); ai = self.cards[p["essay_id"]]; same = s == [ai["provisional_scores"][c] for c in CRIT]
        return self.s3.add({**p, **{f"{c.lower()}_score": v for c, v in zip(CRIT, s)}, "teacher_raw_mean": sum(s) / 4, "teacher_rounded_band": ielts_round(sum(s) / 4), "ai_provisional_band": ai["provisional_rounded_band"],
                            "override_action": "not_applicable" if p["condition"] == "unaided_blind" else "accept" if same else "override", "review_time_sec": round(sec, 1), "confidence_1_to_5": conf, "notes": str(d.get("notes", ""))[:500]}, ["trial_id"])

def serve(app, port=8765):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def out(self, code, body, kind="application/json"):
            b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code); self.send_header("Content-Type", kind + "; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)
        def do_GET(self): self.out(200, PAGE.read_bytes(), "text/html") if self.path == "/" else self.out(404, {"error": "khong co"})
        def do_POST(self):
            if self.headers.get("Content-Type") != "application/json" or self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"): return self.out(403, {"error": "bi chan"})  # chan trang web khac ghi vao phieu
            try:
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); f = {"/next2": lambda: app.next2(d["who"]), "/next3": lambda: app.next3(d["who"]), "/save2": lambda: app.save2(d["who"], d) and {"ok": True}, "/save3": lambda: app.save3(d["who"], d) and {"ok": True}}[self.path]; self.out(200, f())
            except (ValueError, KeyError, TypeError) as e: self.out(400, {"error": str(e)})
    return ThreadingHTTPServer(("127.0.0.1", port), H)
