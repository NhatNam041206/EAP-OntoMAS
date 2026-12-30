"""Goi cong bo an danh (dac ta 3.4, muc 4). Chi dong goi tep trong danh sach cho phep, roi quet lai tung tep trong goi."""
import json, re, zipfile
from pathlib import Path
from .data import clean
ROOT = Path(__file__).resolve().parent.parent
PATTERNS = {"email": r"[\w.+-]+@[\w-]+\.[\w.]+", "duong dan may": r"[A-Za-z]:\\+(?:Users|Bin)|/(?:home|Users|mnt)/\w", "khoa API": r"\b(?:sk|AIza|hf|gsk)[-_A-Za-z0-9]{16,}", "lien ket rieng": r"claude\.ai/|github\.com/(?!explosion)"}
README = """# OntoMAS, anonymous package\n\nCode, rules, prompts and schemas only. No student essays, no scores, no model output.\nEssay data stay with the authors under their ethics approval. `python -m ontomas --help` lists the commands.\n"""

def public_files():
    return [p for g in ("ontomas/*.py", "ontomas/teacher.html", "rules/*", "schemas/*", "prompts/*.json", "models.json", "requirements.txt") for p in sorted(ROOT.glob(g))]

def words(t): return re.findall(r"\w+", t.lower())

def scan(texts, corpus=None, terms=()):
    """texts: {ten: noi dung}. Bai viet bi lo = trung 8 tu lien tiep voi mot bai trong corpus, tru cau co trong de."""
    grams, ids = set(), set()
    for r in map(json.loads, filter(str.strip, Path(corpus).read_text("utf-8").splitlines())) if corpus else ():
        w, q = words(clean(r["essay_text"])), words(r["prompt_text"]); own = {tuple(q[i:i + 8]) for i in range(len(q) - 7)}; grams |= {tuple(w[i:i + 8]) for i in range(len(w) - 7)} - own; ids |= {r["essay_id"], r.get("student_id_anon", r["essay_id"])}
    out = {"raw_essay_files_leaked": [], "derived_score_tables_leaked": [], "anonymity_leaks": []}
    for n, t in texts.items():
        w = words(t)
        if any(tuple(w[i:i + 8]) in grams for i in range(len(w) - 7)): out["raw_essay_files_leaked"].append(n)
        head = t.splitlines()[0] if t.strip() else ""
        if n.endswith((".csv", ".jsonl")) or ("," in head and re.search(r"human_(TR|raw_mean|rounded_band)", head) and not n.endswith(".py")) or sum(bool(re.search(rf"\b{re.escape(i)}\b", t)) for i in ids) >= 3: out["derived_score_tables_leaked"].append(n)
        out["anonymity_leaks"] += [f"{n}: {k}" for k, p in PATTERNS.items() if re.search(p, t)] + [f"{n}: tu cam" for x in terms if x and re.search(rf"\b{re.escape(x)}\b", t, re.I)]
    return out

def pack(dest, corpus=None, terms=()):
    texts = {p.relative_to(ROOT).as_posix(): p.read_text("utf-8") for p in public_files()} | {"README_ANONYMOUS.md": README}; found = scan(texts, corpus, terms)
    if not any(found.values()):
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for n, t in sorted(texts.items()): z.writestr(zipfile.ZipInfo(n, (2020, 1, 1, 0, 0, 0)), t)
    return len(texts), found
