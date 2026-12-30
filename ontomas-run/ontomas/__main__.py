import argparse, csv, json, sys, traceback
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from . import CRIT, PASSES, SYSTEMS, canary, langcheck, monitor, stats
from .data import ielts_round, load
from .llm import BadOutput, BudgetStop, Client, NotCached, load_env
from .rules import audit
from .gate import verify_lock, write_lock, check_corpus
from . import prompts
from .systems import run_system
ROOT = Path(__file__).resolve().parent.parent
COLS = ["essay_id", "student_id_anon", "split", "prompt_id", "system_id", "system_long_id", "model_id", "pass_id", *CRIT, "raw_mean", "rounded_band", "predicted_trait_spread", *[f"human_{c}" for c in CRIT],
        "human_raw_mean", "human_rounded_band", *[f"stage3_shift_{c}" for c in CRIT], "total_shacl_flags", "unresolved_flag_count", "triggered_ku_ids", "verified_quote_count", "unverified_quote_count",
        "has_unverified_quote", "has_descriptor_contradiction", "recovered_span_count", "omitted_prompt_part_pred", "agent_calls", "tokens_used", "latency_ms", "tokens_in", "tokens_out", "mode", "corpus_sha256", "prompt_version", "initial_unverified_quote_count"]

def card(essay, r):
    risk = stats.r1_score({k: str(v) for k, v in r.items()}); why = [k for k, v in (("unresolved_flag", r["unresolved_flag_count"]), ("unverified_quote", r["unverified_quote_count"]), ("stage3_shift", any(r[f"stage3_shift_{c}"] for c in CRIT)), ("shacl_flag", r["total_shacl_flags"])) if v]
    keep = ("span_id", "criterion", "category", "quote", "start_char", "end_char", "prompt_part_id", "verified")
    return {"essay_id": essay.essay_id, "word_count": essay.word_count, "paragraph_count": essay.paragraph_count, "provisional_scores": {c: r[c] for c in CRIT}, "provisional_raw_mean": r["raw_mean"],
            "provisional_rounded_band": r["rounded_band"], "prompt_part_coverage": r["facts"]["covered"], "verified_spans": [{k: s[k] for k in keep} for s in r["spans"]], "shacl_flags_by_criterion": r["flags"],
            "triggered_ku_ids": [k for k in r["triggered_ku_ids"].split(";") if k], "stage3_shifts": {c: r[f"stage3_shift_{c}"] for c in CRIT}, "unresolved_flag_count": r["unresolved_flag_count"], "router_risk_score": risk,
            "router_priority_tier": {1.0: "high", 0.5: "medium", 0.0: "low"}[risk], "escalation_triggers": why}

def merge(path, tag, new):
    """Ghi them vao tep JSON, giu ket qua cac lan chay truoc neu cung du lieu va cung prompt."""
    old = json.loads(path.read_text("utf-8")) if path.exists() else {}; items = old["items"] if all(old.get(k) == v for k, v in tag.items()) and "items" in old else {}
    path.write_text(json.dumps({**tag, "items": dict(sorted((items | new).items()))}, ensure_ascii=False, indent=1), "utf-8")

def cmd_run(a):
    cfgs = json.loads(Path(a.model_file).read_text("utf-8")); essays, meta, sha = load(a.corpus)
    essays = [e for e in essays if a.split in ("all", meta[e.essay_id]["split"])][: a.limit or None]
    names = list(cfgs) if a.models == "all" else a.models.split(","); systems = list(SYSTEMS) if a.systems == "all" else a.systems.split(","); passes = list(PASSES) if a.passes == "all" else a.passes.split(",")
    for given, known in ((names, cfgs), (systems, SYSTEMS), (passes, PASSES)):
        if set(given) - set(known): sys.exit(f"Khong biet: {set(given) - set(known)}")
    out = Path(a.out + (f"_lap{a.replicate}" if a.replicate else "")); out.mkdir(parents=True, exist_ok=True)
    print(f"{len(essays)} bai x {len(systems)} he x {len(names)} model x {len(passes)} luot, che do {a.mode}, prompt {a.prompt}" + ("" if essays and essays[0].paragraphs_ok else ". Du lieu mat ngat doan: bo qua KU-CC-01"))
    if a.mode == "live" and not a.yes: sys.exit(f"Se goi API that, gui bai toi: {', '.join(cfgs[n]['key'][:-8] for n in names)}. Tran moi model {a.max_usd} USD. Them --yes de chay.")
    if a.mode == "live" and a.split in ("test", "all"):
        bad = verify_lock(a.lock, a.prompt, a.model_file, names, sha)
        if bad: sys.exit(f"Khong chay tap test khi chua khoa cau hinh: {bad}. Dung lenh lock sau khi chot tren dev.")
    kept = out / f"prompt_{a.prompt}.json"; mine = {"name": a.prompt, "sha256": prompts.sha(a.prompt), "texts": prompts.texts(a.prompt)}  # ket qua luon truy ra duoc chu da dung
    if kept.exists() and json.loads(kept.read_text("utf-8"))["sha256"] != mine["sha256"]: sys.exit(f"{out} dang chua ket qua cua mot noi dung khac cung ten {a.prompt}. Hay dung --out khac.")
    if not kept.exists() and any(",P2_MATE," in p.read_text("utf-8") for p in out.glob(f"log_{a.mode}_*.csv")): sys.exit(f"{out} co ket qua P2_MATE cham bang prompt cu, truoc khi prompt nay duoc sua. Hay dung --out khac.")
    done = {}
    for name in names:
        client = Client(name, cfgs[name], out, a.mode, a.max_usd, replicate=a.replicate); client.watch = getattr(a, "watch", None); peek = Client(name, cfgs[name], out, a.mode, 0, replicate=a.replicate, cache_only=True); no_facts = []; path = out / f"log_{a.mode}_{name}.csv"
        if a.mode == "live" and client.spent: print(f"{name}: {out} da chi {client.spent:.4f} USD tu cac lan chay truoc. Tran {a.max_usd} USD tinh ca phan do, con {max(0, a.max_usd - client.spent):.4f} USD cho lan nay.", flush=True)
        cards, spans = {}, {}
        rows = {(r["essay_id"], r["system_id"], r["pass_id"]): r | {"prompt_version": r.get("prompt_version") or "b1"} for r in (csv.DictReader(path.open(encoding="utf-8")) if path.exists() else [])}
        rows = {k: r for k, r in rows.items() if r["corpus_sha256"] == sha}  # doi du lieu thi chay lai
        if any((r.get("prompt_version") or "b1") != a.prompt for r in rows.values()): sys.exit(f"{out} dang chua ket qua cua ban prompt khac. Hay dung --out khac cho {a.prompt}.")
        kept.write_text(json.dumps(mine, ensure_ascii=False, indent=1), "utf-8")
        errors = []
        def one(job):
            e, p = job; res = {}; f = None
            if not {"M3", "M2"} & set(systems):  # chay he doi chung rieng: lay bang chung Tang 1 tu cache cua M3, khong goi them
                try: f = run_system(peek, e, p, "M2", a.prompt)["facts"]
                except (NotCached, BadOutput): no_facts.append(e.essay_id)
            for s in sorted(systems, key=list(SYSTEMS).index):
                try:
                    r = run_system(client, e, p, s, a.prompt); f = r.get("facts", f)
                    if "facts" not in r and f:  # doi chung: soat bang bang chung chung cua Tang 1
                        fl = audit(f, {c: r[c] for c in CRIT}); n = sum(map(len, fl.values()))
                        r.update(total_shacl_flags=n, unresolved_flag_count=n, triggered_ku_ids=";".join(k for c in CRIT for k in fl[c]), has_descriptor_contradiction=n > 0, omitted_prompt_part_pred="")
                    res[s] = r
                except BudgetStop: raise
                except Exception as x: errors.append([e.essay_id, s, p, f"{type(x).__name__}: {x}"[:400]])
            return e, p, res
        stop = None
        with ThreadPoolExecutor(a.workers) as ex:
            futs = [ex.submit(one, (e, p)) for p in passes for e in essays]
            for fu in futs:
                try: e, p, res = fu.result()
                except BudgetStop as x: stop = x; continue
                m = meta[e.essay_id]; h = m["human"]; hm = sum(h.values()) / 4 if h else None
                for s, r in res.items():
                    rows[e.essay_id, s, p] = {**{k: r.get(k, "") for k in COLS}, "essay_id": e.essay_id, "student_id_anon": m["student_id_anon"], "split": m["split"], "prompt_id": m["prompt_id"], "system_id": s, "system_long_id": SYSTEMS[s],
                        "model_id": client.cfg["model"], "pass_id": p, **({f"human_{c}": h[c] for c in CRIT} | {"human_raw_mean": hm, "human_rounded_band": ielts_round(hm)} if h else {}), "mode": a.mode, "corpus_sha256": sha, "prompt_version": a.prompt}
                    if p == "pass1_t0": spans[f"{s}|{e.essay_id}"] = [{k: q.get(k, "") for k in ("criterion", "quote", "prompt_part_id", "start_char", "end_char", "verified")} for q in (*r["spans"], *r["bad_spans"])]
                    if s == "M3" and p == "pass1_t0": cards[e.essay_id] = card(e, r)
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, COLS); w.writeheader(); w.writerows(rows[k] for k in sorted(rows))
        tag = {"corpus_sha256": sha, "prompt_version": a.prompt}
        if cards: merge(out / f"audit_cards_{a.mode}_{name}.json", tag | {"cot_free_enforced": True}, cards)
        if spans: merge(out / f"spans_{a.mode}_{name}.json", tag, spans)
        ef = out / f"errors_{a.mode}_{name}.csv"
        with ef.open("w", newline="", encoding="utf-8") as fh: csv.writer(fh).writerows([["essay_id", "system", "pass", "error"], *errors])
        want = len(essays) * len(systems) * len(passes); have = sum((e.essay_id, s, p) in rows for e in essays for s in systems for p in passes)
        print(f"{name:9} {have}/{want} dong, {len(errors)} loi, da chi {client.spent:.4f} USD" + (f" | DUNG: {stop}" if stop else ""))
        if no_facts: print(f"    {len(no_facts)} luot chua co bang chung Tang 1 cua M3 trong cache: cot luat cua he doi chung de trong. Chay M3 truoc roi chay lai lenh nay (khong mat phi).")
        cut = sorted({r["essay_id"] for r in client.cache.values() if r.get("cut")})
        if cut: print(f"    CHU Y: {len(cut)} bai co cau tra loi bi cat do model khong dung ({', '.join(cut[:8])}). Da giu phan hoan chinh, bo phan dang do.")
        again = sorted({r["essay_id"] for r in client.cache.values() if r.get("again")})
        if again: print(f"    CHU Y: {len(again)} bai phai goi lai kem cau nhac viet JSON tren mot dong, vi lan dau model viet khong dung ({', '.join(again[:8])}{'...' if len(again) > 8 else ''}).")
        blank = {r["essay_id"] for r in client.cache.values() if r["role"] == "stage1_extractor" and not json.loads(r["text"])["spans"]}
        if blank: print(f"    CHU Y: Tang 1 khong trich duoc cau nao o {len(blank)} bai ({', '.join(sorted(blank)[:8])}{'...' if len(blank) > 8 else ''}). Diem M2, M3 cua cac bai nay chi dua vao trich dan do buoc cham tu bo sung.")
        for m, n in Counter(x[3][:160] for x in errors).most_common(3): print("   ", n, "x", m)
        done[name] = (stop, errors)
    return done

def cmd_report(a):
    rows = [r for p in sorted(Path(a.out).glob(f"log_{a.mode}_*.csv")) for r in csv.DictReader(p.open(encoding="utf-8")) if r["split"] == a.split and r["human_rounded_band"]]
    if not rows: sys.exit("Chua co log.")
    by = defaultdict(dict)
    for r in rows: by[r["model_id"], r["system_id"], r["pass_id"]][r["essay_id"]] = r
    L = [f"# Bao cao {a.split}, che do {a.mode}", ""]
    if a.mode == "mock": L += ["**Diem gia lap, khong duoc dung de ket luan.**", ""]
    one = next(iter(by.values())); hb = np.array([float(r["human_rounded_band"]) for r in one.values()])
    L += [f"Moc luon doan 5.5: MAE {np.abs(hb - 5.5).mean():.3f}, dung trong 0.5 band {np.mean(np.abs(hb - 5.5) <= .5):.1%} (n={len(hb)}).", "", "## Do chinh xac, luot chuan", "",
          "| Model | He | n | QWK | KTC 95% | MAE | Do lech | Trong 0.5 band | Trich dan sai |", "|---|---|---|---|---|---|---|---|---|"]
    f = lambda d, k: np.array([float(r[k]) for r in d.values()])
    for (m, s, p), d in sorted(by.items()):
        if p != "pass1_t0": continue
        h, y = f(d, "human_rounded_band"), f(d, "rounded_band"); lo, hi = stats.boot_ci(h, y, [r["student_id_anon"] for r in d.values()], stats.qwk, a.boot)
        bad, good = f(d, "unverified_quote_count").sum(), f(d, "verified_quote_count").sum()
        L.append(f"| {m} | {s} | {len(d)} | {stats.qwk(h, y):.3f} | {lo:.3f} den {hi:.3f} | {np.abs(h - y).mean():.3f} | {(y - h).mean():+.3f} | {np.mean(np.abs(h - y) <= .5):.1%} | {bad / max(1, bad + good):.1%} |")
    L += ["", "## Do on dinh", "", "| Model | He | n | ICC(2,1) luot 1-4 | MAD doi thu tu | MAD doi cau lenh |", "|---|---|---|---|---|---|"]; k = len(L)
    for m, s in sorted({x[:2] for x in by}):
        ps = [by.get((m, s, p), {}) for p in PASSES]; ids = sorted(set.intersection(*map(set, ps)))
        if len(ids) < 3: continue
        v = np.array([[float(d[i]["raw_mean"]) for d in ps] for i in ids])
        L.append(f"| {m} | {s} | {len(ids)} | {stats.icc21(v[:, :4]):.3f} | {np.abs(v[:, 4] - v[:, 0]).mean():.3f} | {np.abs(v[:, 5] - v[:, 0]).mean():.3f} |")
    if len(L) == k: L.append("| (chua chay du 6 luot) | | | | | |")
    L += ["", "## Chuyen bai theo R1 (M3, luot chuan)", "", "MAE con lai neu bai duoc chuyen duoc cham dung. Cot ngau nhien la moc so sanh.", "", "| Model | Muc chuyen | R1 | Ngau nhien | Tot nhat co the |", "|---|---|---|---|---|"]
    for (m, s, p), d in sorted(by.items()):
        if s == "M3" and p == "pass1_t0":
            e = np.abs(f(d, "human_rounded_band") - f(d, "rounded_band")); r = [stats.r1_score(x) for x in d.values()]
            for b in (.15, .20, .25, .30): L.append(f"| {m} | {b:.0%} | {stats.residual_mae(e, r, b):.3f} | {stats.residual_mae(e, np.zeros(len(e)), b):.3f} | {stats.residual_mae(e, e, b):.3f} |")
    L += ["", "## Token va luot goi trung binh moi bai moi luot", "", "| Model | He | Luot goi | Token vao | Token ra |", "|---|---|---|---|---|"]
    for m, s in sorted({x[:2] for x in by}):
        z = [r for x, d in by.items() if x[:2] == (m, s) for r in d.values()]; L.append(f"| {m} | {s} | " + " | ".join(f"{np.mean([float(r[c]) for r in z]):.1f}" for c in ("agent_calls", "tokens_in", "tokens_out")) + " |")
    p = Path(a.out) / f"bao_cao_{a.mode}_{a.split}.md"; p.write_text("\n".join(L) + "\n", "utf-8"); print(p)

def cmd_compare(a):
    """Xuat human.csv, scores.csv cho cong cu so sanh truoc va sau hieu chinh."""
    H, S = {}, []
    for p in sorted(Path(a.out).glob(f"log_{a.mode}_*.csv")):
        for r in csv.DictReader(p.open(encoding="utf-8")):
            if r["system_id"] == "M3" and r["human_TR"]:
                H[r["essay_id"]] = [r["essay_id"], r["student_id_anon"], r["prompt_id"], r["split"], *[r[f"human_{c}"] for c in CRIT]]; S.append([r["model_id"], r["essay_id"], r["pass_id"], *[r[c] for c in CRIT]])
    for n, head, body in (("human.csv", ["essay_id", "student_id", "prompt_id", "split", *CRIT], H.values()), ("scores.csv", ["model", "essay_id", "pass_id", *CRIT], S)):
        with (Path(a.out) / n).open("w", newline="", encoding="utf-8") as fh: w = csv.writer(fh); w.writerow(head); w.writerows(body)
    print("Da ghi human.csv va scores.csv")

def cmd_publish(a):
    from . import cvi, publish
    cfgs = json.loads(Path(a.model_file).read_text("utf-8")); gate_ok = bool(a.corpus) and all(k[1] for k in check_corpus(a.corpus)); l3 = None
    if a.layer3:
        from .layers import analyze_layer3
        l3 = analyze_layer3(a.layer3, a.corpus)
    T, comp, bad = publish.build(a.out, a.dest, a.mode, a.split, cfgs, a.boot, cvi.from_file(a.cvi) if a.cvi else None, gate_ok, True, l3)
    print(f"Da ghi {a.dest}, paper_mode = {T['paper_mode']}"); print("Day du:", json.dumps(comp, ensure_ascii=False)); print("Doi chieu CSV, JSON, tex:", "khop" if not bad else bad)
    if bad: sys.exit(1)

def cmd_check(a):
    rows = check_corpus(a.corpus); [print("DAT  " if ok else "CHUA ", k, "|", n) for k, ok, n in rows]; a1 = all(ok for k, ok, _ in rows if k.startswith("A1") and "overall" not in k); v2 = all(ok for _, ok, _ in rows)
    print("\nChay thu duoc:", "co" if a1 else "khong", "| Dung cho ket qua chinh thuc (v2):", "co" if v2 else "khong"); sys.exit(0 if a1 else 1)

def cmd_lock(a):
    """Khoa prompt, luat, model va muc hieu chinh hoc tu dev. Chi khoa khi dev da du."""
    from . import calibrate, publish
    _, _, sha = load(a.corpus); cfgs = json.loads(Path(a.model_file).read_text("utf-8")); names = list(cfgs) if a.models == "all" else a.models.split(","); d = publish.read_logs(a.out, a.mode); off = {}
    for n in names:
        q = d[(d.model_key == n) & (d.system_id == "M3") & (d.pass_id == "pass1_t0") & (d.split == "dev")]
        if len(q) != 30 or set(q.prompt_version) != {a.prompt} or set(q.corpus_sha256) != {sha}: sys.exit(f"{n}: can du 30 bai dev cua M3 voi prompt {a.prompt} va dung ban du lieu nay, hien co {len(q)} bai, prompt {sorted(set(q.prompt_version))}, {q.corpus_sha256.nunique()} ban du lieu")
        off[n] = calibrate.learn(q)
    if a.mode != "live" and not a.allow_mock: sys.exit("Chi khoa tu ket qua live.")
    if Path(a.lock).exists() and not a.force: sys.exit(f"{a.lock} da co. Them --force neu that su muon khoa lai.")
    print("Da khoa:", write_lock(a.lock, a.prompt, a.model_file, names, off, sha, a.note)); [print(f"  {n}: lech {o['bias']:+.3f}, KTC {o['ci_95']}, tru {o['offset']:+.2f}") for n, o in off.items()]

def cmd_deploy(a):
    """Ban trien khai da khoa: M3 goc, tru do lech hoc tren dev, R1 chon bai can giao vien xem."""
    from .calibrate import apply
    from .llm import stable_seed
    bad = verify_lock(a.lock, a.prompt, a.model_file, [a.model], None)
    if bad: sys.exit(f"Chua chay duoc ban trien khai: {bad}")
    if a.mode == "live" and not a.yes: sys.exit("Se gui bai toi API that. Them --yes de chay.")
    off = json.loads(Path(a.lock).read_text("utf-8"))["offsets"][a.model]["offset"]; cfg = json.loads(Path(a.model_file).read_text("utf-8"))[a.model]; essays, _, _ = load(a.corpus); out = Path(a.out); out.mkdir(parents=True, exist_ok=True); client = Client(a.model, cfg, out, a.mode, a.max_usd); rows, cards = [], {}
    def one(e):
        try: r = run_system(client, e, "pass1_t0", "M3", a.prompt); return e, r, card(e, r)
        except Exception as x: return e, None, f"{type(x).__name__}: {x}"[:200]
    with ThreadPoolExecutor(a.workers) as ex:
        for e, r, c in ex.map(one, essays):
            if r is None: rows.append({"essay_id": e.essay_id, "risk": 9.0, "flags": 0, "reason": "khong cham duoc: " + c}); continue  # may khong cham duoc thi luon chuyen nguoi
            cards[e.essay_id] = c; rows.append({"essay_id": e.essay_id, **{k: r[k] for k in CRIT}, "raw_mean": r["raw_mean"], "band_goc": r["rounded_band"], "do_lech_da_tru": off, "band_hieu_chinh": apply(r["raw_mean"], off), "risk": c["router_risk_score"], "flags": r["unresolved_flag_count"], "reason": ", ".join(c["escalation_triggers"])})
    if a.r3:  # phan bo sung: trong cung muc R1, bai ma cong cu dem loi thay AI cham thap duoc xem truoc
        sc = langcheck.load_scale(a.r3)["models"]; T = {e.essay_id: e.text for e in essays}; N = langcheck.cached(T, a.counts)
        if cfg["model"] not in sc: sys.exit(f"Tep {a.r3} chua co thang cho {a.model}. Chay lai r3 --split dev.")
        q = langcheck.risk(T, N, {r["essay_id"]: (r["LR"], r["GRA"]) for r in rows if "LR" in r}, sc[cfg["model"]])
        for r in rows: r["loi_chinh_ta"], r["loi_ngu_phap"] = N[r["essay_id"]]; r["r3"] = round(q.get(r["essay_id"], 0.0), 3)
    rows.sort(key=lambda r: (-r["risk"], -r["flags"], -r.get("r3", 0), stable_seed(r["essay_id"]))); k = max(int(a.budget * len(rows) + 1e-9), sum(r["risk"] == 9 for r in rows))
    for i, r in enumerate(rows):
        r["can_giao_vien"] = "co" if i < k else "khong"
        if i < k and r["risk"] == 0: r["reason"] = "R3: it loi hon muc AI cham LR, GRA" if r.get("r3", 0) > 0 else "mau ngau nhien"  # R1 khong bao gi: cho con trong duoc lap ngau nhien, ghi ro de khong nham la bai rui ro
    with (out / "deploy.csv").open("w", newline="", encoding="utf-8-sig") as f: w = csv.DictWriter(f, ["essay_id", *CRIT, "raw_mean", "band_goc", "do_lech_da_tru", "band_hieu_chinh", "risk", "flags", *(["r3", "loi_chinh_ta", "loi_ngu_phap"] if a.r3 else []), "reason", "can_giao_vien"]); w.writeheader(); w.writerows(rows)
    (out / "deploy_cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=1), "utf-8"); high = sum(r["risk"] == 1 for r in rows); print(f"{len(rows)} bai, {k} bai can giao vien xem, da chi {client.spent:.4f} USD. Ket qua: {out / 'deploy.csv'}")
    if (rnd := sum(r["reason"] == "mau ngau nhien" for r in rows)): print(f"Luu y: khong co dau hieu rui ro o {rnd} trong {k} bai can xem, cac bai nay la mau ngau nhien.")
    if high > k: print(f"Luu y: co {high} bai rui ro cao nhung muc {a.budget:.0%} chi du cho {k} bai.")

def cmd_teacher(a):
    from .teacher import App, serve
    app = App(a.corpus, Path(a.out) / f"audit_cards_{a.mode}_{a.model}.json", Path(a.out) / f"spans_{a.mode}_{a.model}.json", a.dest, a.systems.split(","), a.n2, a.n3); print(f"Mo trinh duyet: http://127.0.0.1:{a.port} . Layer 2: {len(app.items)} muc, Layer 3: {len(app.plan)} luot. Ctrl+C de dung."); serve(app, a.port).serve_forever()

def cmd_release(a):
    from .release import pack
    n, found = pack(a.dest, a.corpus, a.terms.split(",") if a.terms else ()); [print(f"{k} = {len(v)}", v[:5] or "") for k, v in found.items()]
    if any(found.values()): sys.exit("Co ro ri, khong dong goi.")
    print(f"Da dong goi {n} tep vao {a.dest}")

def cmd_prompts(a):
    """So hai ban prompt theo cap tren cung bai. Hieu am = ban B sai it hon."""
    def read(d): return {(r["model_id"], r["system_id"], r["essay_id"]): r for p in sorted(Path(d).glob(f"log_{a.mode}_*.csv")) for r in csv.DictReader(p.open(encoding="utf-8")) if r["split"] == a.split and r["pass_id"] == "pass1_t0" and r["human_TR"]}
    A, B = read(a.a), read(a.b); by = defaultdict(list)
    for k in sorted(set(A) & set(B)):
        if A[k]["corpus_sha256"] != B[k]["corpus_sha256"]: sys.exit("Hai thu muc dung hai ban du lieu khac nhau.")
        by[k[:2]].append((A[k], B[k]))
    if not by: sys.exit("Khong co bai chung.")
    print("| Model | He | n | MAE A | MAE B | Hieu B-A | KTC 95% | Ket luan |\n|---|---|---|---|---|---|---|---|")
    err = lambda r: abs(float(r["raw_mean"]) - float(r["human_raw_mean"]))
    for (m, s), v in by.items():
        x, y = np.array([err(r) for r, _ in v]), np.array([err(r) for _, r in v]); lo, hi = stats.boot_ci(x, y, [r["student_id_anon"] for r, _ in v], lambda p, q: (q - p).mean(), a.boot)
        print(f"| {m} | {s} | {len(v)} | {x.mean():.3f} | {y.mean():.3f} | {(y - x).mean():+.3f} | {lo:+.3f} den {hi:+.3f} | {'B sai it hon' if hi < 0 else 'A sai it hon' if lo > 0 else 'chua phan biet duoc'} |")

def main():
    for f in (sys.stdout, sys.stderr): f.reconfigure(errors="replace")  # cua so lenh Windows khong in duoc moi ky tu
    ap = argparse.ArgumentParser(prog="ontomas"); sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--corpus", required=True); r.add_argument("--split", default="dev", choices=["dev", "test", "probe", "all"]); r.add_argument("--models", default="all"); r.add_argument("--systems", default="all")
    r.add_argument("--passes", default="pass1_t0"); r.add_argument("--mode", default="mock", choices=["mock", "live"]); r.add_argument("--max-usd", type=float, default=1.0, help="tran chi cho MOI model, cong don trong thu muc --out")
    r.add_argument("--prompt", default="b1", choices=prompts.names()); r.add_argument("--model-file", default=str(ROOT / "models.json")); r.add_argument("--lock", default=str(ROOT / "config.lock.json")); r.add_argument("--replicate", type=int, default=0, help="khac 0: goi lai tu dau, khong dung cache cu, de do do lap lai"); r.add_argument("--limit", type=int, default=0); r.add_argument("--workers", type=int, default=4); r.add_argument("--yes", action="store_true"); r.set_defaults(f=cmd_run)
    p = sub.add_parser("report"); p.add_argument("--split", default="dev"); p.add_argument("--boot", type=int, default=2000); p.set_defaults(f=cmd_report)
    c = sub.add_parser("export-compare"); c.set_defaults(f=cmd_compare)
    q = sub.add_parser("compare-prompts"); q.add_argument("--a", required=True); q.add_argument("--b", required=True); q.add_argument("--split", default="dev"); q.add_argument("--boot", type=int, default=2000); q.set_defaults(f=cmd_prompts)
    k = sub.add_parser("check"); k.add_argument("--corpus", required=True); k.set_defaults(f=cmd_check)
    l = sub.add_parser("lock"); l.add_argument("--corpus", required=True); l.add_argument("--models", default="all"); l.add_argument("--prompt", required=True, choices=prompts.names()); l.add_argument("--note", default=""); l.add_argument("--force", action="store_true"); l.add_argument("--allow-mock", action="store_true"); l.add_argument("--lock", default=str(ROOT / "config.lock.json")); l.set_defaults(f=cmd_lock)
    u = sub.add_parser("publish"); u.add_argument("--dest", required=True); u.add_argument("--split", default="test"); u.add_argument("--boot", type=int, default=2000); u.add_argument("--cvi"); u.add_argument("--layer3"); u.add_argument("--corpus"); u.set_defaults(f=cmd_publish)
    y = sub.add_parser("deploy"); y.add_argument("--corpus", required=True); y.add_argument("--model", required=True); y.add_argument("--prompt", required=True, choices=prompts.names()); y.add_argument("--budget", type=float, default=.2); y.add_argument("--workers", type=int, default=4); y.add_argument("--max-usd", type=float, default=1.0); y.add_argument("--yes", action="store_true"); y.add_argument("--lock", default=str(ROOT / "config.lock.json")); y.add_argument("--r3", default="", help="tep thang R3 hoc tu dev; bo trong thi chi dung R1 nhu dac ta"); y.add_argument("--counts", default="out/dem_loi.csv"); y.set_defaults(f=cmd_deploy)
    v = sub.add_parser("r3", help="phan bo sung: dem loi bang LanguageTool de tim bai AI cham thap, so voi R0, R1, R2"); v.add_argument("--corpus", required=True); v.add_argument("--split", default="dev", choices=["dev", "test"]); v.add_argument("--counts", default="out/dem_loi.csv"); v.add_argument("--scale", default="out/r3_dev.json"); v.add_argument("--budget", type=float, default=.2); v.set_defaults(f=lambda a: langcheck.cmd_r3(a))
    t = sub.add_parser("teacher"); t.add_argument("--corpus", required=True); t.add_argument("--model", required=True); t.add_argument("--dest", default="phieu_giao_vien"); t.add_argument("--systems", default="M3,M1,M0-1"); t.add_argument("--n2", type=int, default=36); t.add_argument("--n3", type=int, default=64); t.add_argument("--port", type=int, default=8765); t.set_defaults(f=cmd_teacher)
    z = sub.add_parser("release"); z.add_argument("--dest", required=True); z.add_argument("--corpus"); z.add_argument("--terms", default="", help="ten truong, ten nguoi can chan, cach nhau dau phay"); z.set_defaults(f=cmd_release)
    w = sub.add_parser("canary", help="chay thu 5 bai dau cua moi model, dung ngay khi gap bat thuong"); w.add_argument("--models", required=True); w.add_argument("--corpus", default=str(ROOT.parent / "EAP_OntoMAS_IELTS" / "corpus.jsonl")); w.add_argument("--dev-ids", default=canary.DEV); w.add_argument("--prompt", default="b2", choices=prompts.names())
    w.add_argument("--accept", default="", help="ma bat thuong da xem va cho qua, cach nhau dau phay"); w.add_argument("--max-usd", type=float, default=.3); w.add_argument("--mode", default="live", choices=["mock", "live"]); w.add_argument("--out", default="out/canary"); w.add_argument("--model-file", default=str(ROOT / "models.json")); w.add_argument("--yes", action="store_true"); w.set_defaults(f=canary.cmd_canary)
    for x in (l, u, y, t): x.add_argument("--model-file", default=str(ROOT / "models.json")); x.add_argument("--out", default="out"); x.add_argument("--mode", default="live", choices=["mock", "live"])
    for x in (r, p, c, v): x.add_argument("--out", default="out")
    for x in (p, c, q, v): x.add_argument("--mode", default="mock", choices=["mock", "live"])
    load_env(ROOT / ".env"); a = ap.parse_args()
    try: a.f(a)
    finally: monitor.flush()  # ke ca khi dung vi het ngan sach hoac Ctrl+C
if __name__ == "__main__": main()
