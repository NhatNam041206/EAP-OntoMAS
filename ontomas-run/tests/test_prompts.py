import hashlib, json, subprocess, sys
from pathlib import Path
import pytest
from ontomas import CRIT, SYSTEMS, prompts, systems
from ontomas.data import load
from ontomas.llm import Client
R = Path(__file__).resolve().parent.parent; E = load(R / "probe/probe.jsonl")[0][0]; CFG = json.loads((R / "models.json").read_text("utf-8"))

def bodies(tmp, v, p="pass1_t0"):
    c = Client("gemma", CFG["gemma"], tmp); m, seen = c._mock, []
    c._mock = lambda e, b: (seen.append(b), m(e, b))[1]
    for s in SYSTEMS: systems.run_system(c, E, p, s, v)
    return seen

def test_b2_has_every_band_and_flag():
    for c in CRIT:
        for b in range(3, 10): assert f"\n{b}: " in prompts.texts("b2")[f"rubric_{c}"]
    for f in systems.FLAGS: assert f"- {f}: true if" in prompts.texts("b2")["s1"] and "False if" in prompts.texts("b2")["s1"].split(f"- {f}:")[1].split("\n")[0]

def test_band_sentence_only_where_scoring(tmp_path):
    for v in prompts.BUILTIN:
        for b in bodies(tmp_path / v, v):
            assert ("integer bands" in b["system_prompt"]) == (v == "b1" or b["role"] not in prompts.NO_SCORE)

def test_versions_do_not_share_cache(tmp_path):
    a = bodies(tmp_path, "b1"); b = bodies(tmp_path, "b2")
    assert {x["role"] for x in b if x["role"].startswith("m0")}  # goi lai, khong lay tu cache cua b1

def cli(*a): return subprocess.run([sys.executable, "-m", "ontomas", *map(str, a)], cwd=R, capture_output=True, text=True)
def test_cli_keeps_versions_apart(tmp_path):
    run = lambda v, o: cli("run", "--corpus", R / "probe/probe.jsonl", "--split", "probe", "--models", "gemma", "--systems", "M3", "--prompt", v, "--out", tmp_path / o)
    assert run("b1", "a").returncode == 0; before = (tmp_path / "a/log_mock_gemma.csv").read_bytes()
    assert run("b2", "a").returncode != 0 and (tmp_path / "a/log_mock_gemma.csv").read_bytes() == before
    assert run("b2", "b").returncode == 0
