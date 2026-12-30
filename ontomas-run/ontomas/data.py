import hashlib, json, math, re, unicodedata
from dataclasses import dataclass
from pathlib import Path
from . import CRIT

def ielts_round(mean):  # .25 -> .5, .75 -> +1.0
    return math.floor(mean * 2 + 0.5 + 1e-9) / 2

@dataclass(frozen=True)
class Essay:  # thu duy nhat duoc dua vao prompt: khong co diem nguoi cham
    essay_id: str; prompt_text: str; parts: tuple; text: str; word_count: int; paragraph_count: int; paragraphs_ok: bool

def clean(t):  # NFC + thong nhat dau xuong dong, khong sua chinh ta
    return unicodedata.normalize("NFC", t).replace("\r\n", "\n").replace("\r", "\n")

def count_paragraphs(t):  # dac ta: doan van cach nhau bang \n\n
    return len([p for p in re.split(r"\n[ \t]*\n", t) if p.strip()])

def load(path):
    raw = Path(path).read_bytes()
    recs = [json.loads(l) for l in raw.decode("utf-8").splitlines() if l.strip()]
    if len({r["essay_id"] for r in recs}) != len(recs): raise SystemExit("Trung essay_id trong corpus")
    ok = any(count_paragraphs(clean(r["essay_text"])) > 1 for r in recs)  # v1 mat het ngat doan -> khong dung so doan
    essays, meta = [], {}
    for r in recs:
        t = clean(r["essay_text"])
        essays.append(Essay(r["essay_id"], r["prompt_text"], tuple((p["part_id"], p["description"]) for p in r["prompt_parts"]),
                            t, len(t.split()), count_paragraphs(t), ok))
        h = {c: r["human_scores"][c] for c in CRIT} if r.get("human_scores") else None
        meta[r["essay_id"]] = {"student_id_anon": r.get("student_id_anon", r["essay_id"]), "split": r.get("split", "probe"), "prompt_id": r.get("prompt_id", ""), "human": h}
    return essays, meta, hashlib.sha256(raw).hexdigest()
