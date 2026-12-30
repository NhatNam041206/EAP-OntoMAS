"""SHACL Core qua pyshacl (inference='none'). 3 shape STAGE_1, 12 shape STAGE_3 (chi kich hoat khi diem tam >= 7)."""
import json, unicodedata
from pathlib import Path
from pyshacl import validate
from rdflib import RDF, BNode, Graph, Namespace
from . import CRIT, graph
O = graph.O; SH = Namespace("http://www.w3.org/ns/shacl#"); ROOT = Path(__file__).resolve().parent.parent
KUS = {k["ku_id"]: k for k in json.loads((ROOT / "rules/eap_rubric_kus.json").read_text("utf-8"))}
SHAPES = Graph().parse(ROOT / "rules/eap_shacl_shapes.ttl"); S1, S3 = Graph(), Graph()

def _split():
    def closure(node, g):
        for t in SHAPES.triples((node, None, None)):
            if t not in g:
                g.add(t)
                if isinstance(t[2], BNode): closure(t[2], g)
    for s in SHAPES.subjects(RDF.type, SH.NodeShape): closure(s, S3 if "KU_" in s else S1)
_split()

def _run(g, shapes):
    """Tra ve {(nut vi pham, shape)}. Shape thuoc tinh vo danh duoc truy nguoc ve shape co ten."""
    _, rep, _ = validate(g, shacl_graph=shapes, inference="none"); out = set()
    for r in rep.subjects(RDF.type, SH.ValidationResult):
        s = rep.value(r, SH.sourceShape); name = s if not isinstance(s, BNode) else next(iter(shapes.subjects(SH.property, s)), s)
        out.add((str(rep.value(r, SH.focusNode)).split("#")[-1], str(name).split("#")[-1]))
    return out

def check_quotes(essay, spans):
    """Tra ve (dung, sai). Dung = khop nguyen van sau NFC va tro toi ve de hop le."""
    for s in spans:
        s["quote"] = unicodedata.normalize("NFC", s["quote"]); at = essay.text.find(s["quote"]) if s["quote"].strip() else -1; s.update(start_char=at, end_char=at + len(s["quote"]), verified=at >= 0); s.pop("span_id", None)
    bad = {f for f, _ in _run(graph.essay_graph(essay, spans), S1)}
    return [s for i, s in enumerate(spans) if f"span{i}" not in bad], [dict(s, verified=False) for i, s in enumerate(spans) if f"span{i}" in bad]

def facts(essay, stage1, spans):
    covered = {p: any(s["criterion"] == "TR" and s["prompt_part_id"] == p for s in spans) for p, _ in essay.parts}; props = {c: {"verifiedSpanCount": sum(s["criterion"] == c for s in spans)} for c in CRIT}
    for k, (c, name) in graph.FLAG.items(): props[c][name] = bool(stage1[k])
    props["TR"] |= {"allPartsCovered": all(covered.values()), "wordCount": essay.word_count}; props["CC"]["paragraphCount"] = essay.paragraph_count if essay.paragraphs_ok else 99  # 99 = du lieu da mat ngat doan, KU-CC-01 bi bo qua
    return {"covered": covered, "props": props, "paragraph_rule_active": essay.paragraphs_ok}

def audit(f, scores):
    """Tra ve {tieu chi: [ma KU vi pham]}."""
    res = _run(graph.add_assessments(graph._g(), f, scores), S3); return {c: sorted(s.replace("_", "-") for n, s in res if n == c) for c in CRIT}
