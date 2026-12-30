"""Kiem thu cac phan: du lieu, luat, cache, router, thong ke, khoa cau hinh, xuat bang, giao vien, phat hanh, trien khai."""
import csv, json, subprocess, sys, threading, unicodedata, urllib.request
from pathlib import Path
import numpy as np, pandas as pd, pytest
from pyshacl import validate
from rdflib import OWL, RDF, Graph
from ontomas import CRIT, PASSES, SYSTEMS, calibrate, cvi, evaluate as ev, gate, graph, layers as Y, publish, release, router, rules, stats, systems
from ontomas.data import Essay, clean, count_paragraphs, ielts_round, load
from ontomas.llm import Client, guard
ROOT = Path(__file__).resolve().parent.parent; CFG = json.loads((ROOT / "models.json").read_text("utf-8")); W = "alpha bravo carbon delta echo forest garden harbor island jungle kitchen ladder market number orange people quiet river summer travel under valley window yellow".split()

def fake_corpus(path, n=150, seed=1, paragraphs=True):
    r = np.random.default_rng(seed); recs = []
    for i in range(n):
        ws = list(r.choice(W, 280)); h = [int(np.clip(6 + r.integers(-2, 3), 0, 9)) for _ in CRIT]; mean = sum(h) / 4; b = ielts_round(mean); s = max(h) - min(h); sep = "\n\n" if paragraphs else " "
        text = sep.join(" ".join(ws[k:k + 70]) + "." for k in range(0, 280, 70)); h = dict(zip(CRIT, h)); r2 = {c: int(np.clip(v + r.integers(-1, 2), 0, 9)) for c, v in h.items()}
        recs.append({"essay_id": f"E{i:03d}", "student_id_anon": f"U{i:03d}", "split": "dev" if i < n // 5 else "test", "prompt_id": f"P{22 + i % 4}", "prompt_text": "Discuss both views.", "prompt_parts": [{"part_id": "P1", "description": "view one"}, {"part_id": "P2", "description": "view two"}],
                     "essay_text": text, "word_count": len(text.split()), "paragraph_count": 4 if paragraphs else 1, "human_scores": h | {"overall": b}, "rater_scores": {"rater_1": h, "rater_2": r2, "adjudicated": {}}, "provenance": {"source": "gia"},
                     "strata_flags": {"trait_spread": s, "is_jagged_l2": s >= 2, "band_stratum": ev.stratum(b)}})
    path.write_text("\n".join(json.dumps(x) for x in recs) + "\n", "utf-8"); return path

@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Chay that bang dong lenh: dev, khoa, test, xuat bang."""
    d = tmp_path_factory.mktemp("w"); c = fake_corpus(d / "corpus.jsonl"); o, l = d / "out", d / "lock.json"
    def cli(*a, ok=True):
        p = subprocess.run([sys.executable, "-m", "ontomas", *map(str, a)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8"); assert (p.returncode == 0) == ok, p.stdout + p.stderr; return p.stdout + p.stderr
    cli("run", "--corpus", c, "--split", "dev", "--models", "gemma", "--prompt", "b2", "--out", o); cli("lock", "--corpus", c, "--models", "gemma", "--prompt", "b2", "--mode", "mock", "--allow-mock", "--out", o, "--lock", l)
    cli("run", "--corpus", c, "--split", "test", "--models", "gemma", "--prompt", "b2", "--out", o); cli("publish", "--out", o, "--mode", "mock", "--dest", d / "pub", "--boot", 50, "--corpus", c)
    return d, c, o, l, cli

# --- du lieu va luat
def test_paragraphs_and_normalisation():
    assert count_paragraphs(clean("a\r\n\r\nb\r\n \r\nc")) == 3 and count_paragraphs("a\nb") == 1; assert clean("cafe\u0301") == "caf\u00e9"
def test_quote_check_is_nfc_and_exact():
    e = Essay("X", "p", (("P1", "a"),), clean("The caf\u00e9 is open."), 4, 1, True); sp = lambda q: [{"criterion": "LR", "quote": q, "prompt_part_id": "", "category": ""}]
    good, _ = rules.check_quotes(e, sp(unicodedata.normalize("NFD", "caf\u00e9"))); assert good[0]["start_char"] == 4 and good[0]["end_char"] == 8
    for q in ("Cafe", "the caf\u00e9", "", "  "): assert not rules.check_quotes(e, sp(q))[0], q
def test_ontology_and_shapes_are_valid():
    g = graph.ontology(); assert len(set(g.subjects(RDF.type, OWL.Class))) == 21; saved = Graph().parse(ROOT / "schemas/eap_ielts_task2.owl", format="xml"); assert len(saved) == len(g)
    shapes = Graph().parse(ROOT / "rules/eap_shacl_shapes.ttl", format="turtle"); assert validate(graph.essay_graph(load(ROOT / "probe/probe.jsonl")[0][0]), shacl_graph=shapes, meta_shacl=True)
def test_graph_never_holds_essay_text():
    e = load(ROOT / "probe/probe.jsonl")[0][0]; q = e.text[:40]; good, _ = rules.check_quotes(e, [{"criterion": "LR", "quote": q, "prompt_part_id": "", "category": "LexicalSpan"}]); t = graph.essay_graph(e, good).serialize(format="turtle"); assert q not in t and q[:15] not in t
def test_duplicate_quotes_count_once():
    s = lambda c, a, p: {"criterion": c, "start_char": a, "end_char": a + 5, "prompt_part_id": p}; f = systems.Runner.fresh
    assert len(f([], [s("CC", 1, ""), s("CC", 1, "P1"), s("CC", 9, "")])) == 2 and len(f([s("TR", 1, "P1")], [s("TR", 1, "P2"), s("TR", 1, "P1")])) == 1
def test_label_guard():
    guard("score this essay")
    with pytest.raises(RuntimeError): guard("x", '{"human_scores": 6}')

# --- cache
def test_cut_cache_line_does_not_spoil_the_next(tmp_path):
    e = load(ROOT / "probe/probe.jsonl")[0][0]; mk = lambda: Client("gemma", CFG["gemma"], tmp_path); systems.run_system(mk(), e, "pass1_t0", "M0-1", "b2"); p = tmp_path / "cache_mock_gemma.jsonl"
    whole = p.read_text("utf-8"); p.write_text(whole[:-40], "utf-8"); systems.run_system(mk(), e, "pass1_t0", "M0-1", "b2"); lines = p.read_text("utf-8").splitlines(); assert json.loads(lines[-1])["ok"] and len(mk().cache) == 1
def test_replicate_calls_again(tmp_path):
    e = load(ROOT / "probe/probe.jsonl")[0][0]; keys = set()
    for r in (0, 1, 2): c = Client("gemma", CFG["gemma"], tmp_path / str(r), replicate=r); systems.run_system(c, e, "pass1_t0", "M0-1", "b2"); keys |= set(c.cache)
    assert len(keys) == 3

# --- thong ke
def frame(n=60, seed=0, bias=0.0):
    r = np.random.default_rng(seed); H = r.integers(4, 9, (n, 4)); Yy = np.clip(H + r.integers(-1, 2, (n, 4)) + bias, 0, 9); d = pd.DataFrame({"essay_id": [f"e{i}" for i in range(n)], "student_id_anon": [f"s{i // 2}" for i in range(n)], "prompt_id": [f"P{22 + i % 4}" for i in range(n)], "model_id": "m", "system_id": "M3", "pass_id": "pass1_t0"})
    for j, c in enumerate(CRIT): d[c], d[f"human_{c}"], d[f"stage3_shift_{c}"] = Yy[:, j], H[:, j], 0
    d["raw_mean"], d["human_raw_mean"] = Yy.mean(1), H.mean(1); d["rounded_band"], d["human_rounded_band"] = d.raw_mean.map(ielts_round), d.human_raw_mean.map(ielts_round)
    return d.assign(unresolved_flag_count=r.integers(0, 2, n), total_shacl_flags=1, unverified_quote_count=0, has_unverified_quote=False, recovered_span_count=0, verified_quote_count=r.integers(2, 9, n), has_descriptor_contradiction=False)
def test_offset_only_when_ci_excludes_zero():
    assert calibrate.learn(frame(30))["offset"] == 0; c = calibrate.learn(frame(30, bias=1)); assert c["offset"] in (.75, 1.0, 1.25) and c["ci_95"][0] > 0; assert calibrate.apply(6.5, 1.0) == 5.5 and calibrate.apply(.25, 1) == 0 and calibrate.apply(9, -1) == 9
def test_offset_stays_zero_for_a_large_but_uncertain_bias():
    d = pd.DataFrame({"human_raw_mean": [6.0] * 8, "raw_mean": [8, 4, 8, 5, 8, 5, 7, 6]} | {c: [6] * 8 for c in CRIT} | {f"human_{c}": [6] * 8 for c in CRIT}); c = calibrate.learn(d); assert c["bias"] == .375 and c["ci_95"][0] < 0 and c["offset"] == 0
def test_high_risk_rule():
    row = lambda band, tr: {"rounded_band": band, "human_rounded_band": 6.0, **{c: 6 for c in CRIT}, **{f"human_{c}": 6 for c in CRIT}, "TR": tr}; assert router.high_risk(pd.DataFrame([row(6.5, 8), row(6.5, 7), row(7.0, 6), row(5.0, 6), row(6.0, 4), row(5.5, 6)])).tolist() == [1, 0, 1, 1, 1, 0]
def test_qwk_equals_its_definition():
    r = np.random.default_rng(2); a = r.integers(8, 17, 50) / 2; b = np.clip(a + r.integers(-3, 4, 50) / 2, 0, 9); assert stats.qwk(a, b) == pytest.approx(1 - ((a - b) ** 2).mean() / (np.subtract.outer(a, b) ** 2).mean())
def test_router_ties_do_not_depend_on_row_order():
    d = frame(); a, _ = router.evaluate(d, 0); b, _ = router.evaluate(d.sample(frac=1, random_state=3), 0)
    for n in ("R0", "R1"): assert a["routers"][n]["aurc_high_risk"] == pytest.approx(b["routers"][n]["aurc_high_risk"], abs=2e-4) and a["routers"][n]["budgets"] == b["routers"][n]["budgets"]
    p = a["high_risk_prevalence"]; assert a["routers"]["R0"]["aurc_high_risk"] == p; o = a["oracle_same_budget"]["20%"]["hybrid_system_mae"]; assert o <= a["routers"]["R2"]["budgets"]["20%"]["hybrid_system_mae"]
def test_r2_folds_keep_students_together():
    g = np.array([f"s{i // 3}" for i in range(60)]); f = router.folds(g); assert all(len(set(f[g == s])) == 1 for s in set(g)) and set(f) == set(range(5))
def test_features_match_spec_table():
    d = frame(1).assign(TR=7, CC=6, LR=6, GRA=6, raw_mean=6.25, unresolved_flag_count=2, unverified_quote_count=1, recovered_span_count=3, verified_quote_count=4, stage3_shift_TR=-1, stage3_shift_CC=2); assert router.features(d)[0].tolist() == pytest.approx([2, 3, 5, 1.25 / 1.5, 1, 1, 3])
def test_mixedlm_recovers_a_known_effect():
    r = np.random.default_rng(5); ds = []
    base = frame(120, 1); u = r.normal(0, .3, 60)
    for s, k in (("M3", 0), ("M1", .5)): ds.append(base.assign(system_id=s, y=1 + k + u[[int(x[1:]) for x in base.student_id_anon]] + r.normal(0, .2, 120)))
    f = ev._fit(pd.concat(ds), "y ~ C(system_id, Treatment(reference='M3'))", False); b = f["fixed_effects"]["C(system_id, Treatment(reference='M3'))[T.M1]"]; assert abs(b["beta"] - .5) < 3 * b["se"] and b["p_value"] < 1e-6 and abs(f["variance_components"]["student_id_anon"] - .09) < .05
def test_mcnemar_holm_by_hand():
    d = pd.DataFrame([{"model_id": "m", "essay_id": i, "system_id": s, "f": v} for i in range(12) for s, v in (("M3", False), ("A", i < 10), ("B", i < 6))]); o = ev.cochran_mcnemar(d, "f"); p = {x["comparator"]: x for x in o["pairwise_mcnemar_holm"]}
    assert p["A"]["p_raw"] == pytest.approx(2 / 2 ** 10) and p["A"]["p_holm"] == pytest.approx(4 / 2 ** 10) and p["B"]["p_holm"] == pytest.approx(2 / 2 ** 6)
def test_omitted_prf(): assert ev.omitted_prf({"a": True, "b": True, "c": False}, {"a": True, "b": False, "c": True}) == {"n": 3, "tp": 1, "fp": 1, "fn": 1, "precision": .5, "recall": .5, "f1": .5}
def test_cvi_gate_and_second_round():
    ku = [f"K{i}" for i in range(4)]; rows = [{"expert_id": e, "ku_id": k, "round": 1, "relevance": 2 if (k, e) in (("K0", "a"), ("K1", "b")) else 4} for k in ku for e in "abc"]; a = cvi.evaluate(rows, ku); assert not a["gate_passed"] and a["s_cvi_ave"] == pytest.approx(.8333, abs=1e-4)
    b = cvi.evaluate(rows + [{"expert_id": e, "ku_id": k, "round": 2, "relevance": 4} for k in ("K0", "K1") for e in "abc"], ku); assert b["gate_passed"] and b["s_cvi_ave"] == 1 and b["round1_s_cvi_ave"] == a["s_cvi_ave"]
    with pytest.raises(ValueError): cvi.evaluate(rows[:-1], ku)

# --- cong du lieu, khoa
def test_gate_accepts_v2_and_names_v1_faults(tmp_path):
    good = {k: ok for k, ok, _ in gate.check_corpus(fake_corpus(tmp_path / "v2.jsonl"))}; bad = {k: ok for k, ok, _ in gate.check_corpus(fake_corpus(tmp_path / "v1.jsonl", paragraphs=False))}
    assert [k for k, ok in good.items() if not ok] == ["V2 chu ky sha256"] and [k for k, ok in bad.items() if not ok] == ["V2 chu ky sha256", "V2.1 co ngat doan \\n\\n va paragraph_count khop"]
def test_lock_guards_the_test_split(world, tmp_path):
    d, c, o, l, cli = world; run = ("run", "--corpus", c, "--split", "test", "--models", "gemma", "--mode", "live", "--yes", "--out", tmp_path / "x"); assert "chua co file khoa" in cli(*run, "--prompt", "b2", "--lock", tmp_path / "none.json", ok=False); assert "prompt" in cli(*run, "--prompt", "b1", "--lock", l, ok=False)
    m = json.loads((ROOT / "models.json").read_text("utf-8")); m["gemma"]["extra"] = {"x": 1}; (tmp_path / "m.json").write_text(json.dumps(m)); assert "models" in cli(*run, "--prompt", "b2", "--lock", l, "--model-file", tmp_path / "m.json", ok=False)
    assert gate.verify_lock(l, "b2", ROOT / "models.json", ["gemma"], load(c)[2]) == "" and "da co" in cli("lock", "--corpus", c, "--models", "gemma", "--prompt", "b2", "--mode", "mock", "--allow-mock", "--out", o, "--lock", l, ok=False)

# --- xuat bang
def test_publish_files_and_three_way_check(world):
    d, *_ = world; p = d / "pub"; T = json.loads((p / "tables/tables_locked.json").read_text("utf-8")); assert list(T) == ["schema_version", "paper_mode", "proposed_method", "primary_metric", "higher_is_better", "min_seeds", "methods", "summary_values", "pairwise_tests", "ablation_variants", "compute_cost", "figures"]
    assert T["paper_mode"] == "mock_v2_pretest" and T["methods"] == publish.LONG and {f.stem for f in (p / "experiments/logs").glob("*.csv")} == set(SYSTEMS.values()) and publish.verify_three_way(p) == []
    f = p / "experiments/logs/M1_PlainJSON_MAS.csv"; keep = f.read_text("utf-8"); x = pd.read_csv(f); x.loc[0, "rounded_band"] = 9.0; x.loc[1, "rounded_band"] = 1.0; x.to_csv(f, index=False); assert publish.verify_three_way(p); f.write_text(keep, "utf-8")
    from PIL import Image
    for n in T["figures"].values(): assert round(Image.open(p / n).info["dpi"][0]) == 300
    b = json.loads((p / "experiments/logs/audit_app_bundle.json").read_text("utf-8")); assert b["cot_free_enforced"] and len(b["cards"]) == 150 and len(b["allowed_card_keys"]) == 15
def test_baselines_are_checked_with_m3_evidence(world):
    r = pd.read_csv(world[2] / "log_mock_gemma.csv", keep_default_na=False); assert len(r) == 1050 and not (r.has_descriptor_contradiction.astype(str) == "").any() and set(r[r.system_id == "M2"].stage3_shift_TR) == {0}
def test_baseline_run_later_uses_cached_evidence(world, tmp_path):
    d, c, o, l, cli = world; a = ("run", "--corpus", c, "--split", "dev", "--limit", 3, "--models", "gemma", "--prompt", "b2", "--out", tmp_path); assert "chua co bang chung" in cli(*a, "--systems", "M1"); cli(*a, "--systems", "M3"); cli(*a, "--systems", "M1")
    r = pd.read_csv(tmp_path / "log_mock_gemma.csv", keep_default_na=False); assert not (r[r.system_id == "M1"].has_descriptor_contradiction.astype(str) == "").any(); assert set(json.loads((tmp_path / "spans_mock_gemma.json").read_text("utf-8"))["items"]) == {f"{s}|E00{i}" for s in ("M1", "M3") for i in range(3)}
def test_completeness_check_finds_gaps(world):
    d = publish.read_logs(world[2], "mock"); assert publish.check_complete(d, "test")["incomplete_cells"] == []; g = publish.check_complete(pd.concat([d.drop(d[(d.system_id == "M1") & (d.split == "test")].index[0]), d.tail(1)]), "test"); assert len(g["incomplete_cells"]) == 1 and g["duplicates"] == 1
def test_card_filter_blocks_reasoning(world):
    c = json.loads((world[2] / "audit_cards_mock_gemma.json").read_text("utf-8"))["items"]["E000"]; assert len(publish.sanitize(c | {"la": 1})) == 15
    for k in publish.FORBIDDEN:
        with pytest.raises(ValueError): publish.sanitize(c | {"stage3_shifts": {"TR": 0, k: "vi sao"}})

# --- giao vien
def test_schedule_is_balanced():
    ids = [f"E{i}" for i in range(66)]; s = pd.DataFrame(Y.schedule(ids, {e: i % 5 for i, e in enumerate(ids)})); assert len(s) == 128 and s.essay_id.nunique() == 64 and not s.duplicated(["teacher_id", "essay_id"]).any()
    assert set(map(tuple, s.groupby("essay_id").condition.agg(sorted))) == {("audit_card", "unaided_blind")} and set(s.groupby(["teacher_id", "period"]).size()) == {16} and set(s.groupby(["condition", "period"]).size()) == {32}
def test_teacher_server_end_to_end(world, tmp_path):
    from ontomas.teacher import App, serve
    d, c, o, *_ = world; app = App(c, o / "audit_cards_mock_gemma.json", o / "spans_mock_gemma.json", tmp_path / "t"); s = serve(app, 0); threading.Thread(target=s.serve_forever, daemon=True).start(); url = f"http://127.0.0.1:{s.server_port}"
    def post(p, b, head=None):
        try: return json.loads(urllib.request.urlopen(urllib.request.Request(url + p, json.dumps(b).encode(), {"Content-Type": "application/json", **(head or {})})).read())
        except urllib.error.HTTPError as e: return {"http": e.code, **json.loads(e.read())}
    r = np.random.default_rng(0); gold = {e: ielts_round(sum(m["human"].values()) / 4) for e, m in load(c)[1].items()}
    for t in Y.SQUARE:
        for _ in range(32):
            q = post("/next3", {"who": t}); assert (q["card"] is None) == (q["condition"] == "unaided_blind")
            if q["card"] is None: assert "provisional" not in json.dumps(q)
            aid = q["card"] is not None; sc = [int(np.clip(round(gold[q["essay_id"]]) + r.integers(-1, 2), 0, 9)) for _ in CRIT]; b = {"who": t, "trial_id": q["trial_id"], "scores": dict(zip(CRIT, sc)), "confidence": 4, "review_time_sec": float(300 + 30 * r.normal() - 100 * aid)}
            assert "http" in post("/save3", b | {"scores": {}}) and "http" in post("/save3", b | {"trial_id": "T1_P9_99"}); assert post("/save3", b) == {"ok": True}
    assert post("/next3", {"who": "T1"})["done"] and post("/save3", b, {"Content-Type": "text/plain"})["http"] == 403; f = tmp_path / "t/layer3_trials.csv"; assert Y.verify_sheet(f, Y.L3) == [] and list(pd.read_csv(f)) == Y.L3 and len(Y.L3) == 19
    a = Y.analyze_layer3(f, c); b = a["time_mixedlm"]["fixed_effects"]["C(condition, Treatment(reference='unaided_blind'))[T.audit_card]"]; assert a["n_trials"] == 128 and abs(b["beta"] + 100) < 4 * b["se"] and 25 < a["relative_time_reduction_pct"] < 42 and a["error_mixedlm"]["converged"]
    q = post("/next2", {"who": "A"}); assert q["item"]["kind"] == "part" and not {"M3", "M1", "M0-1"} & set(json.dumps(q).replace('"', " ").split())
    for _ in range(len(app.items)):
        q = post("/next2", {"who": "A"}); i = q["item"]; x = {"who": "A", "essay_id": q["essay_id"], "blind_system_code": i["blind_system_code"], "span_id": i["span_id"]}
        assert post("/save2", x | ({"descriptor_status": "covered"} if i["kind"] == "part" else {"quote_status": "correct" if q["text"][1] else "wrong", "descriptor_status": "consistent"})) == {"ok": True}
        if q["text"][1]: assert q["text"][1] == i["quote"]
    g = tmp_path / "t/layer2_audit.csv"; z = Y.layer2_summary(g, tmp_path / "t/layer2_key_KHONG_MO.json", {e: False for e in load(c)[1]}); assert list(pd.read_csv(g)) == Y.L2 and z["n_essays_labelled"] == 36 and set(z["by_system"]) == {"M3", "M1", "M0-1"} and all(v["auto_vs_human_agreement"] == 1 for v in z["by_system"].values())
    g.write_text(g.read_text("utf-8").replace("consistent", "contradiction", 1), "utf-8"); assert Y.verify_sheet(g, Y.L2); s.shutdown()

# --- trien khai, phat hanh
def test_deploy_keeps_raw_band_and_refers_budget(world, tmp_path):
    d, c, o, l, cli = world; L = json.loads(l.read_text("utf-8")); a = ("deploy", "--corpus", c, "--model", "gemma", "--mode", "mock", "--out", tmp_path, "--lock", l); assert "prompt" in cli(*a, "--prompt", "b1", ok=False); cli(*a, "--prompt", "b2"); r = pd.read_csv(tmp_path / "deploy.csv"); off = L["offsets"]["gemma"]["offset"]
    assert len(r) == 150 and (r.can_giao_vien == "co").sum() == 30 and (r.band_goc == r.raw_mean.map(ielts_round)).all() and (r.band_hieu_chinh == [calibrate.apply(x, off) for x in r.raw_mean]).all() and r.risk.is_monotonic_decreasing
    said = cli(*a, "--prompt", "b2", "--budget", "1"); assert "mau ngau nhien" in str(said); r = pd.read_csv(tmp_path / "deploy.csv"); assert (r.risk == 0).any() and (r.risk > 0).any() and ((r.reason == "mau ngau nhien") == (r.risk == 0)).all()  # cho con trong phai ghi ro la ngau nhien
def test_release_is_clean_and_catches_leaks(world, tmp_path):
    n, f = release.pack(tmp_path / "p.zip", world[1]); assert not any(f.values()), f; assert (tmp_path / "p.zip").exists() and n > 20
    t = json.loads(world[1].read_text("utf-8").splitlines()[7])["essay_text"]; x = release.scan({"a.py": "s = '" + " ".join(t.split()[10:20]) + "'", "b.txt": "essay_id,human_TR\nE001,6", "c.py": "p = 'C:\\\\Users\\\\abc'", "d.py": "# Truong Demo"}, world[1], ["Truong Demo"])
    assert x == {"raw_essay_files_leaked": ["a.py"], "derived_score_tables_leaked": ["b.txt"], "anonymity_leaks": ["c.py: duong dan may", "d.py: tu cam"]}
