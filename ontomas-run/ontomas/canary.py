"""Chay thu 5 bai dau cua moi model (2 bai tu viet, 3 bai dev), soat tung luot goi va dung ngay khi gap bat thuong.
Khong doi diem, prompt hay luat. Chi soat loi van hanh; 3 bai dev khong du de ket luan ve do chinh xac."""
import argparse, contextlib, csv, io, json, re, statistics, sys, time, unicodedata
from pathlib import Path
from . import CRIT, SYSTEMS
from .data import ielts_round, load
from .llm import BudgetStop
ROOT = Path(__file__).resolve().parent.parent
DEV = "S120,S046,S102"  # 3 bai dev, chon ngau nhien theo band
# So luot goi theo dung cach viet cua tung he (systems.py). M3: 5 luot, co the them 1 lan sua trich dan va toi da 4 lan ra lai.
CALLS = {"M0-1": (1, 1), "M0": (7, 7), "M1": (5, 5), "M2": (5, 6), "M3": (5, 10), "P1_AutoSCORE": (6, 6), "P2_MATE": (7, 7)}
# Ma tieu chi dung: ten, can cu
STOP = {"goi-api": ("Gọi API thất bại", "nhà cung cấp từ chối hoặc không trả lời sau 5 lần thử lại"),
        "bi-cat": ("Câu trả lời bị cắt hoặc bị từ chối", "trần 4.096 token cao hơn câu trả lời hợp lệ dài nhất đã đo (3.429 token)"),
        "sai-khuon": ("Câu trả lời sai khuôn, hoặc điểm ngoài 0 đến 9", "mọi model đều được yêu cầu trả đúng khuôn JSON"),
        "thu-tu": ("Các trường bị đảo thứ tự", "prompt yêu cầu trích dẫn trước rồi mới đặt cờ"),
        "suy-luan": ("Có token suy luận dù đã tắt", "cấu hình tắt suy luận để các model ngang nhau"),
        "sai-model": ("Model trả lời khác model đã gọi", "tên model do nhà cung cấp trả về"),
        "thieu-token": ("Thiếu số token", "không có số token thì không tính được tiền"),
        "cat-prompt": ("Prompt bị cắt trước khi tới model", "số token vào ít hơn số từ của prompt"),
        "lech-gia": ("Nhà cung cấp tính tiền cao hơn bảng giá trong code", "trần chi tiêu dựa vào bảng giá này"),
        "thieu-dong": ("Thiếu kết quả của một hệ", "mỗi bài phải có đủ 7 hệ"),
        "sai-band": ("Band không khớp bốn điểm thành phần", "tính lại theo quy tắc làm tròn IELTS"),
        "so-luot": ("Số lượt gọi sai với thiết kế của hệ", "đếm theo cách viết của từng hệ"),
        "trich-dan": ("Trích dẫn ghi là đúng nhưng không có trong bài", "so lại từng ký tự với bài gốc"),
        "khong-bang-chung": ("Tầng 1 không trích được câu nào, hoặc M3 không có trích dẫn đúng nào", "Tầng 2 của M3 chấm dựa trên trích dẫn"),
        "diem-hang-so": ("M3 cho mọi bài và mọi tiêu chí cùng một điểm", "3 bài dev cách nhau tới 3 band theo người chấm")}

def plain(t): return "".join(c for c in unicodedata.normalize("NFD", t.replace("đ", "d").replace("Đ", "D")) if not unicodedata.combining(c))  # cua so lenh Windows hay loi dau

class Guard:
    def __init__(self, accept=()): self.accept, self.hit, self.notes, self.seen, self.slow, self.off, self.screen = set(accept), None, [], set(), (0, ""), 0.0, sys.stdout
    def note(self, t):
        if t not in self.notes: self.notes.append(t)
    def stop(self, code, detail):
        if code in self.accept: self.note(f"Đã cho qua ({code}): {STOP[code][0]}. {detail}"); return False
        if not self.hit: self.hit = (code, detail)
        return True

    def call(self, client, r, schema, body):
        """Soat mot luot goi. Dat client.dead de khong luot nao duoc goi them."""
        where, cfg, u = f"{r['essay_id']}, bước {r['role']}", client.cfg, r.get("usage_raw") or {}; bad = []; new = r["key"] not in self.seen; self.seen.add(r["key"])
        if new: self.slow = max(self.slow, (r["ms"] / 1000, where)); print(".", end="", file=self.screen, flush=True)  # thay duoc la chuong trinh con chay
        if r["stop"] not in ("stop", "end_turn", "mock"): bad.append(("bi-cat", f"{where}: lý do dừng là {r['stop']}, {r['tokens_out']} token ra"))
        elif not r["ok"]: bad.append(("sai-khuon", f"{where}: {str(r['err'])[:120]}"))
        elif list(json.loads(r["text"])) != list(schema["properties"]): bad.append(("thu-tu", f"{where}: nhận {', '.join(list(json.loads(r['text']))[:4])}..."))
        elif r["role"] == "stage1_extractor" and not json.loads(r["text"])["spans"]: bad.append(("khong-bang-chung", f"{where}: danh sách trích dẫn rỗng"))
        if client.mode == "live":
            if r["tokens_in"] <= 0 or r["tokens_out"] <= 0 or not u: bad.append(("thieu-token", f"{where}: vào {r['tokens_in']}, ra {r['tokens_out']}"))
            words = len((body["system_prompt"] + " " + body["user_prompt"]).split())
            if 0 < r["tokens_in"] < words: bad.append(("cat-prompt", f"{where}: prompt có {words} từ nhưng chỉ tính {r['tokens_in']} token vào"))
            d = u.get("completion_tokens_details") or u.get("output_tokens_details") or {}; think = max(d.get("reasoning_tokens") or d.get("thinking_tokens") or 0, (u.get("total_tokens") or 0) - (u.get("prompt_tokens") or 0) - (u.get("completion_tokens") or 0))
            if think > 0 and cfg["extra"].get("reasoning_effort", "none") == "none": bad.append(("suy-luan", f"{where}: {think} token suy luận"))
            base = lambda m: m.lower().split("/")[-1]; got = r.get("model_served")
            if not got: self.note("Nhà cung cấp không cho biết tên model đã trả lời.")
            elif not (base(got).startswith(base(cfg["model"])) or base(cfg["model"]).startswith(base(got))): bad.append(("sai-model", f"{where}: gọi {cfg['model']}, nhận {got}"))
            est = u.get("estimated_cost")
            if est is not None:
                self.off += (est - r["usd"]) * new
                if est > r["usd"] + 1e-6: bad.append(("lech-gia", f"{where}: nhà cung cấp tính {est:.6f} USD, code tính {r['usd']:.6f} USD"))
        for code, detail in bad:
            if self.stop(code, detail): client.dead = f"{code}: {detail}"; raise BudgetStop(client.dead)

    def essay(self, e, rows, spans, errors):
        """Soat ket qua cua mot bai sau khi du 7 he."""
        for s in SYSTEMS:
            r = rows.get((e.essay_id, s))
            if not r: self.stop("thieu-dong", f"{e.essay_id}, hệ {s}" + (f": {errors[0][3][:120]}" if errors else "")); continue
            t = [int(r[c]) for c in CRIT]; mean = sum(t) / 4
            if float(r["raw_mean"]) != mean or float(r["rounded_band"]) != ielts_round(mean): self.stop("sai-band", f"{e.essay_id}, hệ {s}: điểm {t}, band {r['rounded_band']}")
            lo, hi = CALLS[s]
            if not lo <= int(r["agent_calls"]) <= hi: self.stop("so-luot", f"{e.essay_id}, hệ {s}: {r['agent_calls']} lượt, đúng ra {lo} đến {hi}")
            for q in spans.get(f"{s}|{e.essay_id}", []):
                if q["verified"] and e.text[int(q["start_char"]):int(q["end_char"])] != q["quote"]: self.stop("trich-dan", f"{e.essay_id}, hệ {s}"); break
        m = rows.get((e.essay_id, "M3"))
        if not m: return
        qs = [q for q in spans.get(f"M3|{e.essay_id}", []) if q["verified"]]; n = {c: sum(q["criterion"] == c for q in qs) for c in CRIT}
        if not qs: self.stop("khong-bang-chung", e.essay_id)
        elif min(n.values()) == 0: self.note(f"{e.essay_id}: M3 không có trích dẫn đúng cho {', '.join(c for c in CRIT if not n[c])}.")
        if int(m["initial_unverified_quote_count"]): self.note(f"{e.essay_id}: M3 có {m['initial_unverified_quote_count']} trích dẫn sai ở lần đầu, còn {m['unverified_quote_count']} sau khi sửa.")
        if len({m[c] for c in CRIT}) == 1: self.note(f"{e.essay_id}: M3 cho cả bốn tiêu chí cùng một điểm ({m['TR']}).")

def cmd_canary(a):
    from .__main__ import cmd_run
    corpus = Path(a.corpus); ids = [x for x in a.dev_ids.split(",") if x]
    if not corpus.exists(): sys.exit(f"Khong thay {corpus}. Them --corpus <duong dan toi corpus.jsonl>.")
    recs = {r["essay_id"]: r for r in map(json.loads, filter(str.strip, corpus.read_text("utf-8").splitlines()))}
    if [i for i in ids if recs.get(i, {}).get("split") != "dev"]: sys.exit("Chi duoc dung bai cua tap dev.")
    cfgs = json.loads(Path(a.model_file).read_text("utf-8")); names = a.models.split(",")
    if set(names) - set(cfgs): sys.exit(f"Khong biet model: {set(names) - set(cfgs)}. Chon trong {', '.join(cfgs)}.")
    if a.mode == "live" and not a.yes: sys.exit("Se goi API that va gui bai toi nha cung cap. Them --yes de chay.")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True); (out / "bai_dev.jsonl").write_text("".join(json.dumps(recs[i], ensure_ascii=False) + "\n" for i in ids), "utf-8", newline="\n")
    parts = [("probe", ROOT / "probe/probe.jsonl", out), ("dev", out / "bai_dev.jsonl", out / "dev")]
    ok = True
    for name in names:
        ok = one_model(a, name, cfgs[name], parts, cmd_run)
        if not ok: break
    sys.exit(0 if ok else 3)

def one_model(a, name, cfg, parts, cmd_run):
    g, res, t0, spent, total = Guard(a.accept.split(",") if a.accept else ()), [], time.time(), {}, sum(len(load(p[1])[0]) for p in parts)
    print(plain(f"\n{name} ({cfg['model']}): {total} bài, 7 hệ. Dừng ngay nếu gặp bất thường. Trần {a.max_usd} USD."), flush=True)
    for split, path, out in parts:
        essays, meta, _ = load(path)
        for k, e in enumerate(essays, 1):
            t1 = time.time(); left = a.max_usd - sum(v for p, v in spent.items() if p != out)
            ns = argparse.Namespace(corpus=str(path), split=split, models=name, systems="all", passes="pass1_t0", mode=a.mode, max_usd=left, prompt=a.prompt, model_file=a.model_file, lock="", replicate=0, limit=k, workers=1, yes=True, out=str(out), watch=g.call)
            with contextlib.redirect_stdout(io.StringIO()): stop, errors = cmd_run(ns)[name]
            spent[out] = sum(json.loads(l)["usd"] for l in (out / f"cache_{a.mode}_{name}.jsonl").read_text("utf-8").splitlines() if l.endswith("}")) if (out / f"cache_{a.mode}_{name}.jsonl").exists() else 0
            if stop and not g.hit: g.hit = ("goi-api", str(stop))
            if not stop:
                rows = {(r["essay_id"], r["system_id"]): r for r in csv.DictReader((out / f"log_{a.mode}_{name}.csv").open(encoding="utf-8"))}; sp = out / f"spans_{a.mode}_{name}.json"
                g.essay(e, rows, json.loads(sp.read_text("utf-8"))["items"] if sp.exists() else {}, [x for x in errors if x[0] == e.essay_id])
                res.append((e, meta[e.essay_id], {s: rows[e.essay_id, s] for s in SYSTEMS if (e.essay_id, s) in rows}))
            if g.hit: break
            print(plain(f"\n  {len(res)}/{total} {e.essay_id}: đủ 7 hệ, M3 band {res[-1][2]['M3']['rounded_band']}, {time.time() - t1:.0f} giây, đã chi {sum(spent.values()):.4f} USD"), flush=True)
        if g.hit: break
    m3 = [r["M3"] for _, _, r in res if "M3" in r]
    if not g.hit and len(m3) == total and len({x[c] for x in m3 for c in CRIT}) == 1: g.stop("diem-hang-so", f"{total} bài đều nhận {m3[0]['TR']}")
    dev = [(m, r) for _, m, r in res if m["human"]]; band = lambda m: ielts_round(sum(m["human"].values()) / 4)
    if len(dev) > 1:
        lo, hi = min(dev, key=lambda x: band(x[0])), max(dev, key=lambda x: band(x[0]))
        if float(lo[1]["M3"]["raw_mean"]) > float(hi[1]["M3"]["raw_mean"]): g.note(f"M3 xếp ngược: bài người chấm {band(lo[0])} được điểm cao hơn bài {band(hi[0])}.")
    if g.off < -1e-6: g.note(f"Nhà cung cấp tính ít hơn code {-g.off:.5f} USD, thường là do giảm giá phần prompt lặp lại.")
    text = report(a, name, cfg, g, res, total, sum(spent.values()), time.time() - t0, band); path = Path(a.out) / f"giam_sat_{name}.md"; path.write_text(text, "utf-8")
    print(plain("\n" + "\n".join(text.split("\n")[2:])) + f"\nBao cao: {path}", flush=True); return not g.hit

def report(a, name, cfg, g, res, total, usd, sec, band):
    L = [f"# Giám sát 5 bài đầu: {name}", ""]
    if a.mode == "mock": L += ["**Điểm giả lập, không gọi model thật.**", ""]
    if g.hit: c, d = g.hit; L += [f"**ĐÃ DỪNG vì bất thường: {STOP[c][0]}.**", "", f"- Mã: {c}", f"- Chi tiết: {d}", f"- Căn cứ: {STOP[c][1]}", "- Không có lượt gọi nào được gửi thêm sau lỗi này."]
    else: L += [f"**KHÔNG THẤY BẤT THƯỜNG sau {total} bài.**"]
    L += ["", f"Model {cfg['model']}, prompt {a.prompt}. Xong {len(res)}/{total} bài, {len(g.seen)} lượt gọi, {usd:.5f} USD, {sec / 60:.1f} phút. Lượt gọi lâu nhất {g.slow[0]:.0f} giây ({g.slow[1]}).", ""]
    if res:
        L += ["| Bài | Người chấm | " + " | ".join(SYSTEMS) + " | M3 TR/CC/LR/GRA | Trích dẫn M3 đúng/sai |", "|" + "---|" * (len(SYSTEMS) + 4)]
        for e, m, r in res:
            b = r.get("M3"); L.append(f"| {e.essay_id} | {band(m) if m['human'] else 'tự viết'} | " + " | ".join(r[s]["rounded_band"] if s in r else "thiếu" for s in SYSTEMS) + (f" | {'/'.join(b[c] for c in CRIT)} | {b['verified_quote_count']}/{b['unverified_quote_count']} |" if b else " | | |"))
        L += ["", "3 bài dev là quá ít để kết luận model chấm đúng hay sai."]
    if g.notes: L += ["", "Cần để ý, chưa phải lý do dừng:", ""] + [f"- {n}" for n in g.notes]
    return "\n".join(L) + "\n"
