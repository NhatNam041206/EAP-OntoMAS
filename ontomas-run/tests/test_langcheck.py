"""Kiem thu R3 (phan bo sung). Dung LanguageTool gia: khong can Java, khong can mang."""
import csv, sys, types
from types import SimpleNamespace as NS
import numpy as np, pandas as pd, pytest
from ontomas import langcheck as C
from ontomas.data import load
from test_modules import world  # noqa: F401
M = lambda o, n, rule, cat: NS(offset=o, error_length=n, rule_id=rule, category=cat)

class Fake:
    url, is_remote, seen = "http://127.0.0.1:8099/v2/", False, []
    def __init__(s, lang, **k): assert "remote_server" not in k; s.language = lang
    def __enter__(s): return s
    def __exit__(s, *a): pass
    def check(s, t):
        Fake.seen.append(t); r = [M(0, 3, f"MORFOLOGIK_RULE_{s.language}", "TYPOS"), M(5, 2, "HE_VERB_AGR", "GRAMMAR"), M(9, 1, "WHITESPACE_RULE", "TYPOGRAPHY")]
        return r + ([M(12, 6, "MORFOLOGIK_RULE_EN_US", "TYPOS")] if s.language == "en-US" else [])  # "colour": chi tieng Anh My coi la sai

@pytest.fixture
def lt(monkeypatch): Fake.seen = []; monkeypatch.setitem(sys.modules, "language_tool_python", types.SimpleNamespace(LanguageTool=Fake)); return Fake

def test_error_counts_only_when_both_varieties_agree(lt): assert C.count({"A": "abc", "B": "xyz"}) == {"A": (1, 1), "B": (1, 1)}
def test_never_uses_a_public_server(lt, monkeypatch):
    for bad in ({"url": "https://api.languagetool.org/v2/"}, {"is_remote": True}, {"url": "http://127.0.0.1.evil.com:80/v2/"}):
        with monkeypatch.context() as m:
            for k, v in bad.items(): m.setattr(Fake, k, v)
            with pytest.raises(SystemExit): C.count({"A": "abc"})
    assert not lt.seen
def test_cache_is_reused_and_redone_when_text_changes(lt, tmp_path):
    p = tmp_path / "n.csv"; C.cached({"A": "abc", "B": "xyz"}, p); assert len(lt.seen) == 4; C.cached({"A": "abc", "B": "xyz"}, p); assert len(lt.seen) == 4; C.cached({"A": "abc", "B": "new"}, p); assert lt.seen[4:] == ["new", "new"]
    C.cached({"C": "abc"}, p); C.cached({"A": "abc", "B": "new", "C": "abc"}, p); assert len(lt.seen) == 8  # dem bai khac khong lam mat bai cu
    assert "abc" not in p.read_text("utf-8") and len(list(csv.DictReader(p.open()))) == 3  # khong ghi noi dung bai
def test_scores_move_the_right_way_and_never_warn_below_zero():
    t = "The city council should improve public transport because many people travel to work every day. " * 12; s = C.tool_score({"it": t, "nhieu": t}, {"it": (0, 0), "nhieu": (15, 20)}); assert s["it"] > s["nhieu"]
    k = C.learn_scale([2, 3, 4], [5, 5.5, 6]); assert C.r3([4], [5], k)[0] > C.r3([4], [6], k)[0]; r = C.risk({"it": t, "nhieu": t}, {"it": (0, 0), "nhieu": (15, 20)}, {"it": (5, 5), "nhieu": (5, 5)}, {**k, "tool_mean": np.mean(list(s.values())), "tool_std": .1, "ai_mean": 5, "ai_std": .5}); assert r["it"] > 0 and r["nhieu"] == 0
def test_r3_report_and_deploy_leave_scores_alone(world, tmp_path):
    d, c, o, l, cli = world; E, _, _ = load(c); n, sc = tmp_path / "n.csv", tmp_path / "r3.json"; g = np.random.default_rng(0)
    with n.open("w", newline="") as f: w = csv.writer(f); w.writerow(["essay_id", "text_sha", "lt", "spelling", "grammar"]); w.writerows([e.essay_id, C.sha(e.text), C.LT, *g.integers(0, 20, 2)] for e in E)
    a = ("r3", "--corpus", c, "--out", o, "--counts", n, "--scale", sc); logs = {p: p.read_bytes() for p in o.glob("log_*.csv")}; assert "Chua co thang" in cli(*a, "--split", "test", ok=False); assert "| google/gemma-4-31B-it | R3 |" in cli(*a); s0 = sc.read_bytes(); cli(*a, "--split", "test"); assert sc.read_bytes() == s0 and logs == {p: p.read_bytes() for p in o.glob("log_*.csv")}
    q = ("deploy", "--corpus", c, "--model", "gemma", "--mode", "mock", "--lock", l, "--prompt", "b2"); cli(*q, "--out", tmp_path / "a"); cli(*q, "--out", tmp_path / "b", "--r3", sc, "--counts", n); A, B = (pd.read_csv(tmp_path / x / "deploy.csv").set_index("essay_id").sort_index() for x in "ab")
    keep = ["TR", "CC", "LR", "GRA", "raw_mean", "band_goc", "band_hieu_chinh", "risk", "flags"]; pd.testing.assert_frame_equal(A[keep], B[keep]); assert (A.can_giao_vien == "co").sum() == (B.can_giao_vien == "co").sum() and "r3" not in A and B.r3.min() >= 0
    z = B[B.risk == 0]; y, x = z[z.can_giao_vien == "co"], z[z.can_giao_vien == "khong"]; assert not len(y) or y.r3.min() >= x.r3.max(); assert (y.reason.str.startswith("R3") == (y.r3 > 0)).all()
    sc.write_text(sc.read_text().replace('"weights_sha256": "', '"weights_sha256": "0')); assert "Trong so R3 da doi" in cli(*a, "--split", "test", ok=False)
