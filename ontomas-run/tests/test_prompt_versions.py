"""Ban prompt nguoi dung sua: luu, kiem loi, xem truoc, chay va khoa cau hinh."""
import hashlib, json, os, subprocess, sys
from pathlib import Path
import pytest
from ontomas import gate, prompts
from ontomas.data import load
ROOT = Path(__file__).resolve().parent.parent; PROBE = ROOT / "probe/probe.jsonl"; ESSAY = load(PROBE)[0][0]; ROLES = prompts._ROLES

@pytest.fixture(autouse=True)
def box(tmp_path, monkeypatch): monkeypatch.setattr(prompts, "DIR", tmp_path / "prompts"); return tmp_path / "prompts"

def cli(box, *a): return subprocess.run([sys.executable, "-m", "ontomas", *map(str, a)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env={**os.environ, "ONTOMAS_PROMPT_DIR": str(box), "PYTHONIOENCODING": "utf-8"})

def test_builtin_wording_is_pinned():  # b1, b2 da co ket qua, nen khong duoc doi mot chu nao
    got = {v: hashlib.sha256(json.dumps([[r, prompts.preview(v, ESSAY, r)] for r in ROLES], ensure_ascii=False).encode()).hexdigest()[:16] for v in prompts.BUILTIN}
    assert got == {"b1": "7f350b01f735e815", "b2": "7625ecc6f4de3afb"}

def test_save_never_touches_other_versions(box):
    assert prompts.names() == ["b1", "b2"]; before = prompts.sha("b2")
    a = prompts.save("b2", {"who": "You are a careful examiner."}, "thử"); first = (box / "b3.json").read_bytes(); b = prompts.save(a, {"p2_final": "Decide.\n{rubric}\n"})
    assert (a, b) == ("b3", "b4") and prompts.names() == ["b1", "b2", "b3", "b4"] and (box / "b3.json").read_bytes() == first and prompts.sha("b2") == before
    assert prompts.texts("b4")["who"] == "You are a careful examiner." and prompts.texts("b3")["p2_final"] == prompts.texts("b2")["p2_final"]
    v = {x["name"]: x for x in prompts.versions()}; assert v["b3"]["note"] == "thử" and v["b4"]["base"] == "b3" and not v["b3"]["builtin"] and v["b1"]["builtin"]

@pytest.mark.parametrize("changes,word", [({}, "chưa sửa"), ({"who": prompts.BUILTIN["b2"]["who"]}, "chưa sửa"), ({"who": "  "}, "để trống"), ({"s2": "Score {name}.{quote}"}, "{rubric}"), ({"who": "You judge {name}."}, "{name}"),
    ({"s1": "Extract quotes."}, "stance_clear"), ({"end": "Return only JSON."}, "không sửa được"), ({"bands_para": "0 to 10"}, "không sửa được"), ({"rubric_TR": "Be fair."}, "5:"), ({"who": "Use human_scores."}, "người chấm"), ({"zzz": "x"}, "Không có câu"), ({"who": 5}, "Không có câu")])
def test_bad_edits_are_refused(box, changes, word):
    with pytest.raises(ValueError) as x: prompts.save("b2", changes)
    assert word in str(x.value) and not list(box.glob("*"))

def test_same_text_twice_and_unknown_base():
    prompts.save("b2", {"who": "A."})
    with pytest.raises(ValueError, match="b3"): prompts.save("b2", {"who": "A."})
    for bad in ("b9", "../b3", "", None):
        with pytest.raises(ValueError): prompts.texts(bad)

def test_hand_edited_file_is_not_usable(box):
    prompts.save("b2", {"who": "A."}); p = box / "b3.json"; p.write_text(p.read_text("utf-8").replace('"A."', '"B."'), "utf-8")
    assert prompts.names() == ["b1", "b2"] and "sửa bằng tay" in prompts.versions()[2]["error"]
    with pytest.raises(ValueError, match="sửa bằng tay"): prompts.texts("b3")
    assert prompts.save("b2", {"who": "C."}) == "b4"  # khong dung lai ten cua tep hong

def test_every_field_reaches_the_roles_it_names():
    F = prompts.fields("b2"); assert [f["id"] for f in F if not f["editable"]] == ["bands", "end", "bands_para", "end_para"] and {f["id"] for f in F} == set(prompts.BUILTIN["b2"])
    base = {r: prompts.preview("b1", ESSAY, r) for r in ROLES}; assert len(base) == 36
    for f in prompts.fields("b1"):
        if f["id"].endswith("_para") or not f["editable"]: continue
        new = {f["id"]: f["text"] + " ZQX {riêng}"}; hit = {r for r in ROLES if "ZQX {riêng}" in prompts.preview("b1", ESSAY, r, new)["system"]}
        assert hit == set(f["roles"]), f["id"]

def test_preview_shows_what_is_sent_and_marks_samples():
    for r in ROLES:
        p = prompts.preview("b2", ESSAY, r); assert ESSAY.text in p["user"] and "{rubric}" not in p["system"] and "{name}" not in p["system"] and "{quote}" not in p["system"]
    assert not prompts.preview("b2", ESSAY, "m0_1_zeroshot")["sample"] and prompts.preview("b2", ESSAY, "stage3_reviewer_CC")["sample"] and "[trích dẫn từ bước trước]" in prompts.preview("b2", ESSAY, "stage2_scorer_TR")["user"]
    with pytest.raises(ValueError): prompts.preview("b2", ESSAY, "la")

def test_run_with_saved_version_keeps_its_text_and_refuses_mixing(box, tmp_path):
    prompts.save("b2", {"who": "You are examiner QQ."}); out = tmp_path / "o"; go = lambda v, o=out: cli(box, "run", "--corpus", PROBE, "--split", "all", "--systems", "M3", "--models", "gemma", "--mode", "mock", "--prompt", v, "--out", o)
    r = go("b3"); assert r.returncode == 0, r.stderr
    assert prompts.preview("b3", ESSAY, "stage1_extractor")["system"].startswith("You are examiner QQ. Extract evidence") and json.loads((out / "prompt_b3.json").read_text("utf-8"))["texts"]["who"] == "You are examiner QQ."
    assert go("b2").returncode != 0 and not (out / "prompt_b2.json").exists() and go("b7").returncode == 2
    (box / "b3.json").unlink(); prompts.save("b2", {"who": "Another."}); r = go("b3"); assert r.returncode != 0 and "noi dung khac" in r.stderr
    old = tmp_path / "cu"; old.mkdir(); (old / "log_mock_gemma.csv").write_text("essay_id,system_id,x\nS1,P2_MATE,1\n", "utf-8"); r = go("b2", old); assert r.returncode != 0 and "P2_MATE" in r.stderr

def test_lock_follows_only_the_locked_version(box, tmp_path):
    prompts.save("b2", {"who": "A."}); L = tmp_path / "lock.json"; M = ROOT / "models.json"; gate.write_lock(L, "b3", M, ["gemma"], {}, "s", "")
    prompts.save("b2", {"who": "B."}); assert gate.verify_lock(L, "b3", M, ["gemma"], "s") == "" and "prompt" in gate.verify_lock(L, "b4", M, ["gemma"], "s")
    (box / "b3.json").unlink(); (box / "b4.json").unlink(); prompts.save("b2", {"who": "C."}); assert "prompts/b3" in gate.verify_lock(L, "b3", M, ["gemma"], "s")

def test_blank_quotes_are_dropped_without_a_repair_call(monkeypatch, capsys, tmp_path):
    from ontomas import systems
    class C(prompts._Peek):
        say = [" "]
        def call(self, *, role, **k):
            d, r = super().call(role=role, **k)
            if role == "stage1_extractor": d["spans"] = [dict(s, quote=q) for s, q in zip(d["spans"], self.say)]
            return d, r
    c = C(); r = systems.run_system(c, ESSAY, "pass1_t0", "M2"); assert "stage1_quote_repair" not in c.seen and r["bad_spans"] == [] and r["initial_unverified_quote_count"] == 1
    c = C(); c.say = [" ", "khong co"]; systems.run_system(c, ESSAY, "pass1_t0", "M2"); assert c.seen["stage1_quote_repair"][1].count("part=") == 1
