import copy, json, subprocess, sys
from pathlib import Path
import numpy as np, pytest
from ontomas import CRIT, PASSES, SYSTEMS, rules, stats, systems
from ontomas.data import Essay, ielts_round, load
from ontomas.llm import BadOutput, BudgetStop, Client
ROOT = Path(__file__).resolve().parent.parent; CFG = json.loads((ROOT / "models.json").read_text("utf-8")) | json.loads((ROOT / "tests/dich_vu_khac.json").read_text("utf-8"))
E = load(ROOT / "probe/probe.jsonl")[0][0]
S1 = dict(stance_clear=True, unextended_single_claim=False, mechanical_linker_flag=False, dense_error_flag=False, narrow_lexis_flag=False, frequent_grammar_error_flag=False, faulty_punctuation_flag=False)
LONG = Essay("L", "p", (("P1", "a"), ("P2", "b")), "word " * 300, 300, 4, True)
SPANS = [dict(criterion=c, prompt_part_id=p) for c, p in (("TR", "P1"), ("TR", "P2"), ("CC", ""), ("CC", ""), ("LR", ""), ("LR", ""), ("GRA", ""), ("GRA", ""))]
def ids(f, band=7): return [k for v in rules.audit(f, dict.fromkeys(CRIT, band)).values() for k in v]

def test_round(): assert [ielts_round(x) for x in (6.0, 6.25, 6.5, 6.75, 5.25, 8.875)] == [6, 6.5, 6.5, 7, 5.5, 9]
def test_clean_essay_has_no_flags(): assert ids(rules.facts(LONG, S1, SPANS), 9) == []
@pytest.mark.parametrize("ku,change", [("KU-TR-01", "p2"), ("KU-TR-02", "stance_clear"), ("KU-TR-03", "unextended_single_claim"), ("KU-CC-01", "paras"), ("KU-CC-02", "mechanical_linker_flag"), ("KU-CC-03", "CC"),
    ("KU-LR-01", "dense_error_flag"), ("KU-LR-02", "LR"), ("KU-LR-03", "narrow_lexis_flag"), ("KU-GRA-01", "frequent_grammar_error_flag"), ("KU-GRA-02", "GRA"), ("KU-GRA-03", "faulty_punctuation_flag")])
def test_each_rule_fires_alone_and_only_from_7(ku, change):
    s1, sp, e = dict(S1), list(SPANS), LONG
    if change in s1: s1[change] = not s1[change]
    elif change == "p2": sp = [s for s in sp if s["prompt_part_id"] != "P2"]
    elif change == "paras": e = Essay(*[*LONG.__dict__.values()][:5], 2, True)
    else: sp.remove(next(s for s in sp if s["criterion"] == change))
    f = rules.facts(e, s1, sp); assert ids(f, 7) == [ku] and ids(f, 6) == []
def test_lost_paragraphs_skip_cc01(): assert "KU-CC-01" not in ids(rules.facts(Essay(*[*LONG.__dict__.values()][:5], 1, False), S1, SPANS))
def test_quotes():
    mk = lambda q, p="": dict(criterion="TR", category="", quote=q, prompt_part_id=p)
    good, bad = rules.check_quotes(E, [mk("some health problem", "P2"), mk("some health problems"), mk(""), mk("cooking", "P9")])
    assert len(good) == 1 and len(bad) == 3 and E.text[good[0]["start_char"]:good[0]["end_char"]] == "some health problem"
def test_no_human_scores_in_prompt(tmp_path):
    seen = []; c = Client("gemma", CFG["gemma"], tmp_path); m = c._mock; c._mock = lambda e, b: (seen.append(b["system_prompt"] + b["user_prompt"]), m(e, b))[1]
    for s in SYSTEMS: systems.run_system(c, E, "pass1_t0", s)
    assert seen and not any("human" in x or "rater" in x for x in seen)
def test_calls_and_reuse(tmp_path):
    c = Client("gemma", CFG["gemma"], tmp_path); n = {s: systems.run_system(c, E, "pass1_t0", s)["agent_calls"] for s in ("M0-1", "M0", "M1", "P1_AutoSCORE", "P2_MATE")}
    assert n == {"M0-1": 1, "M0": 7, "M1": 5, "P1_AutoSCORE": 6, "P2_MATE": 7}
    systems.run_system(c, E, "pass1_t0", "M3"); k = len(c.cache); systems.run_system(c, E, "pass1_t0", "M2"); assert len(c.cache) == k
    c2 = Client("gemma", CFG["gemma"], tmp_path); systems.run_system(c2, E, "pass1_t0", "M3"); assert len(c2.cache) == k
def test_m0_temperature_and_reviewer_isolation(tmp_path):
    seen = []; c = Client("gemma", CFG["gemma"], tmp_path); m = c._mock
    def spy(e, b):
        seen.append(b); t, *r = m(e, b); d = json.loads(t)
        if "provisional_score" in d: d["provisional_score"] = 9
        if "dense_error_flag" in d: d["dense_error_flag"] = True
        return (json.dumps(d), *r)
    c._mock = spy; systems.run_system(c, E, "pass1_t0", "M0"); assert [b["temperature"] for b in seen] == [0.0] + [0.3] * 6
    seen.clear(); r = systems.run_system(c, E, "pass1_t0", "M3"); rev = [b for b in seen if b["role"] == "stage3_reviewer_LR"]
    assert len(rev) == 1 and "KU-LR-01" in rev[0]["user_prompt"] and not any(x in rev[0]["user_prompt"] for x in ("KU-TR", "KU-CC", "KU-GRA")) and r["total_shacl_flags"] > 0
def test_unsupported_temperature_not_in_request(tmp_path):
    seen = []; c = Client("thu_a", CFG["thu_a"], tmp_path); m = c._mock; c._mock = lambda e, b: (seen.append(b), m(e, b))[1]
    systems.run_system(c, E, "pass2_t03", "M0-1"); assert seen[0]["temperature"] is None
def test_cache_key_has_host_and_reasoning(tmp_path):
    a = Client("gemma", CFG["gemma"], tmp_path); systems.run_system(a, E, "pass1_t0", "M0-1")
    for change in ({"base_url": "x"}, {"extra": {"reasoning_effort": "high"}}):
        b = Client("gemma", CFG["gemma"] | change, tmp_path); n = len(b.cache); systems.run_system(b, E, "pass1_t0", "M0-1"); assert len(b.cache) == n + 1
def test_bad_json_retries_once_then_fails_and_budget_stops(tmp_path):
    c = Client("gemma", CFG["gemma"], tmp_path); n = []; c._mock = lambda e, b: (n.append(1), ("{", 1, 1, "length", None))[1]
    with pytest.raises(BadOutput): systems.run_system(c, E, "pass1_t0", "M0-1")
    assert len(n) == 2 and not c.cache
    c.mode, c.spent, c.max_usd = "live", 1.0, 1.0
    with pytest.raises(BudgetStop): systems.run_system(c, E, "pass2_t03", "M0-1")
def test_stats():
    h = np.array([5, 5.5, 6, 6.5, 7, 5]); assert stats.qwk(h, h) == 1 and stats.qwk(h, h[::-1]) < 1
    assert stats.icc21([[1, 1, 1], [2, 2, 2], [5, 5, 5]]) == pytest.approx(1)
    assert stats.icc21([[9, 2, 5, 8], [6, 1, 3, 2], [8, 4, 6, 8], [7, 1, 2, 6], [10, 5, 6, 9], [6, 2, 4, 7]]) == pytest.approx(.29, abs=.005)  # Shrout & Fleiss 1979
    assert stats.residual_mae([1, 0, 1, 0], [0] * 4, .5) == .25 and stats.residual_mae([1, 0, 1, 0], [1, 0, 1, 0], .5) == 0
def test_live_needs_yes(tmp_path):
    r = subprocess.run([sys.executable, "-m", "ontomas", "run", "--corpus", "probe/probe.jsonl", "--split", "probe", "--mode", "live", "--out", str(tmp_path)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8"); assert r.returncode and "--yes" in r.stderr
