"""Cau tra loi bi cat vi model khong dung: giu phan hoan chinh, khong doan them."""
import json
from pathlib import Path
import pytest
from ontomas import llm, systems
from ontomas.data import load
R = Path(__file__).resolve().parent.parent; E = load(R / "probe/probe.jsonl")[0][0]; CFG = json.loads((R / "models.json").read_text("utf-8"))["gemma"]
SCORE = systems.obj(score=systems.INT, recovered_quotes=systems.arr(systems.REC)); SPANS = systems.obj(spans=systems.arr(systems.REC)); FLAG = systems.obj(spans=systems.arr(systems.REC), ok=systems.BOOL)
Q = '{"quote": "a b", "prompt_part_id": "P1"}'

@pytest.mark.parametrize("schema,text,want", [
    (SCORE, '{"score": 4, "recovered_quotes": [{"quote": "a b"', {"score": 4, "recovered_quotes": []}),
    (SCORE, '{"score": 5, "recovered_quotes": [{"quote": "a b\\u201d}, {"', {"score": 5, "recovered_quotes": []}),
    (SPANS, '{"spans": [' + (Q + ", ") * 190 + '{"quote": "a', {"spans": [json.loads(Q)] * 190}),
    (SPANS, '{"spans": [{"quote": "x ] } \\" [", "prompt_part_id": "P1"}, {"quo', {"spans": [{"quote": 'x ] } " [', "prompt_part_id": "P1"}]}),
    (FLAG, '{"spans": [' + Q, None), (SCORE, '{"score": ', None), (SCORE, "", None), (SCORE, "]]}}", None)])  # thieu truong bat buoc thi khong nhan
def test_keeps_only_what_is_complete(schema, text, want):
    got = llm.salvage(text, lambda d: llm.misfit(d, schema)); assert (json.loads(got) if got else None) == want

def ask(tmp, text, stop):
    c = llm.Client("gemma", CFG, tmp); calls = []; c._mock = lambda e, b: (calls.append(1), (text, 10, 8192, stop, {}))[1]
    go = lambda: c.call(essay=E, pass_id="pass1_t0", role="r", system="s", user="u", schema_name="n", schema=SCORE, temperature=0, check=lambda d: systems.band_ok(d["score"]))
    return go, calls, c

def test_cut_answer_costs_one_call_and_is_marked(tmp_path):
    go, calls, c = ask(tmp_path, '{"score": 4, "recovered_quotes": [{"quote": "a b"' + " " * 500, "length"); d, r = go(); go()
    assert d == {"score": 4, "recovered_quotes": []} and len(calls) == 1 and r["cut"] == 549 and json.loads(c.path.read_text("utf-8"))["ok"]

@pytest.mark.parametrize("text,stop", [('{"score": 4, "recovered_quotes": [{"quote": "a b"', "stop"), ('{"score": 40, "recovered_quotes": [', "length")])
def test_other_faults_still_fail(tmp_path, text, stop):  # khong phai bi cat, hoac diem ngoai thang
    go, calls, _ = ask(tmp_path, text, stop)
    with pytest.raises(llm.BadOutput): go()
    assert len(calls) == 2

def scripted(tmp, answers, **kw):
    """Client tra loi lan luot theo danh sach (chu, ly do dung)."""
    c = llm.Client("gemma", CFG, tmp, **kw); seen = []; todo = list(answers)
    def fake(e, b): seen.append(b); t, stop = todo.pop(0); return t, 10, 4096 if stop == "length" else 20, stop, {}
    c._mock = fake; return c, seen, lambda: c.call(essay=E, pass_id="pass1_t0", role="r", system="s", user="u", schema_name="n", schema=EVID, temperature=0, check=lambda d: None)

EVID = systems.obj(score=systems.INT, evidence=systems.arr(systems.REC)); RUN = ('{"score": 5, "evidence":' + " " * 900, "length"); GOOD = ('{"score": 5, "evidence": []}', "stop")

def test_endless_answer_is_asked_again_in_other_words(tmp_path):  # Gemma M0-1: du bon diem, thieu truong evidence
    c, seen, go = scripted(tmp_path, [RUN, GOOD]); d, r = go()
    assert d == {"score": 5, "evidence": []} and r["again"] and [b["user_prompt"] for b in seen] == ["u", "u" + llm.AGAIN] and all(b["system_prompt"] == "s" for b in seen)
    c2, seen2, go2 = scripted(tmp_path, []); assert go2()[0] == d and not seen2  # chay lai: lay tu cache, khong goi them

def test_known_endless_call_is_not_paid_for_twice(tmp_path):  # het tran chi tieu ngay sau lan dau
    c, seen, go = scripted(tmp_path, [RUN, RUN])
    with pytest.raises(llm.BadOutput): go()
    c2, seen2, go2 = scripted(tmp_path, [GOOD]); go2(); assert len(seen) == 2 and [b["attempt"] for b in seen2] == [1]

def test_other_fault_is_asked_again_unchanged(tmp_path):
    c, seen, go = scripted(tmp_path, [("{", "stop"), GOOD]); _, r = go(); assert [b["user_prompt"] for b in seen] == ["u", "u"] and "again" not in r

def test_peek_finds_answer_of_second_try(tmp_path):  # he doi chung lay bang chung Tang 1 tu cache
    for first in (RUN, ("{", "stop")):
        d = tmp_path / first[1]; scripted(d, [first, GOOD])[2](); assert scripted(d, [], cache_only=True)[2]()[0]["score"] == 5
    with pytest.raises(llm.NotCached): scripted(tmp_path / "moi", [], cache_only=True)[2]()

def test_reminder_says_nothing_about_scoring():
    assert not any(w in llm.AGAIN.lower() for w in ("band", "score", "quote", "essay", "higher", "lower"))
