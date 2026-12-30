"""Ban the luan OWL 2 va do thi bang chung RDF/PROV-O (dac ta 1.4, 3.2).
21 lop dat ten = 14 loi + 4 lop con danh gia + 3 lop prov. Dac ta neu ten 11 lop loi; 3 lop con lai (RubricKnowledgeUnit, DescriptorViolation, EvidenceAuditCard) do ban viet lai dat."""
import hashlib
from rdflib import OWL, RDF, RDFS, XSD, Graph, Literal, Namespace
from . import CRIT
from .data import count_paragraphs
O = Namespace("https://example.org/eap-onto#"); P = Namespace("http://www.w3.org/ns/prov#")
CORE = ["EssaySubmission", "ExamPrompt", "PromptPart", "BodyParagraph", "EvidenceSpan", "SupportingClaim", "CentralTopicNode", "CohesiveTie", "LexicalSpan", "GrammaticalSpan", "CriterionAssessment", "RubricKnowledgeUnit", "DescriptorViolation", "EvidenceAuditCard"]
SPAN = CORE[5:10]
FLAG = {"stance_clear": ("TR", "stanceClear"), "unextended_single_claim": ("TR", "isUnextendedSingleClaim"), "mechanical_linker_flag": ("CC", "mechanicalLinkerFlag"), "dense_error_flag": ("LR", "denseLexicalErrorFlag"),
        "narrow_lexis_flag": ("LR", "narrowRepetitiveLexisFlag"), "frequent_grammar_error_flag": ("GRA", "frequentGrammarErrorFlag"), "faulty_punctuation_flag": ("GRA", "faultyPunctuationFlag")}

def _g():
    g = Graph(); g.bind("onto", O); g.bind("prov", P); return g

def ontology():
    g = _g(); g.add((O[""], RDF.type, OWL.Ontology)); names = [O[c] for c in CORE] + [O[f"{c}Assessment"] for c in CRIT] + [P.Entity, P.Activity, P.Agent]
    for c in names: g.add((c, RDF.type, OWL.Class)); g.add((c, RDFS.label, Literal(str(c).split("#")[1])))
    for c in SPAN: g.add((O[c], RDFS.subClassOf, O.EvidenceSpan))
    for c in CRIT: g.add((O[f"{c}Assessment"], RDFS.subClassOf, O.CriterionAssessment))
    for c in ("EssaySubmission", "EvidenceSpan", "CriterionAssessment", "EvidenceAuditCard"): g.add((O[c], RDFS.subClassOf, P.Entity))
    for p, a, b in (("respondsTo", "EssaySubmission", "ExamPrompt"), ("hasPart", "ExamPrompt", "PromptPart"), ("hasParagraph", "EssaySubmission", "BodyParagraph"), ("inParagraph", "EvidenceSpan", "BodyParagraph"), ("addressesPart", "EvidenceSpan", "PromptPart"), ("supports", "EvidenceSpan", "CriterionAssessment"), ("violates", "DescriptorViolation", "RubricKnowledgeUnit")):
        g.add((O[p], RDF.type, OWL.ObjectProperty)); g.add((O[p], RDFS.domain, O[a])); g.add((O[p], RDFS.range, O[b]))
    for p, t in [("wordCount", XSD.integer), ("provisionalBand", XSD.integer), ("paragraphCount", XSD.integer), ("verifiedSpanCount", XSD.integer), ("startChar", XSD.integer), ("endChar", XSD.integer), ("exactMatch", XSD.boolean), ("allPartsCovered", XSD.boolean), ("quoteSha256", XSD.string)] + [(n, XSD.boolean) for _, n in FLAG.values()]:
        g.add((O[p], RDF.type, OWL.DatatypeProperty)); g.add((O[p], RDFS.range, t))
    return g

def essay_graph(essay, spans=(), model="", with_paragraphs=False):
    """Bai, de, ve de, span va nguon goc. KHONG chua van ban bai viet: moi trich dan chi con vi tri va ma bam."""
    g = _g(); e, q = O.essay, O.prompt; g.add((e, RDF.type, O.EssaySubmission)); g.add((e, RDF.type, P.Entity)); g.add((e, O.wordCount, Literal(essay.word_count))); g.add((e, O.respondsTo, q)); g.add((q, RDF.type, O.ExamPrompt))
    for i, _ in essay.parts: g.add((O[f"part_{i}"], RDF.type, O.PromptPart)); g.add((q, O.hasPart, O[f"part_{i}"]))
    if with_paragraphs and essay.paragraphs_ok:
        for i in range(count_paragraphs(essay.text)): g.add((O[f"para_{i + 1}"], RDF.type, O.BodyParagraph)); g.add((e, O.hasParagraph, O[f"para_{i + 1}"]))
    for i, s in enumerate(spans):
        n = O[s.get("span_id") or f"span{i}"]; at = s.get("start_char", -1); g.add((n, RDF.type, O.EvidenceSpan)); g.add((n, O.exactMatch, Literal(at >= 0)))
        if s.get("category") in SPAN: g.add((n, RDF.type, O[s["category"]]))
        if s["prompt_part_id"]: g.add((n, O.addressesPart, O["part_" + "".join(c if c.isalnum() else "_" for c in s["prompt_part_id"])]))
        g.add((n, O.supports, O[s["criterion"]])); g.add((n, O.startChar, Literal(at))); g.add((n, O.endChar, Literal(at + len(s["quote"])))); g.add((n, O.quoteSha256, Literal(hashlib.sha256(s["quote"].encode()).hexdigest())))
        a = O["act_" + s.get("origin", "stage1_extractor")]; g.add((a, RDF.type, P.Activity)); g.add((n, P.wasGeneratedBy, a)); g.add((n, P.wasDerivedFrom, e)); g.add((n, RDF.type, P.Entity))
        if model: ag = O["agent_" + "".join(c if c.isalnum() else "_" for c in model)]; g.add((ag, RDF.type, P.Agent)); g.add((n, P.wasAttributedTo, ag))
    return g

def add_assessments(g, facts, scores):
    for c in CRIT:
        n = O[c]; g.add((n, RDF.type, O[f"{c}Assessment"])); g.add((n, RDF.type, O.CriterionAssessment)); g.add((n, O.provisionalBand, Literal(int(scores[c])))); g.add((n, P.wasDerivedFrom, O.essay))
        for k, v in facts["props"][c].items(): g.add((n, O[k], Literal(v)))
    return g
