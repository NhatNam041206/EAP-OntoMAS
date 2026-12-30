"""7 he theo bang trong dac ta. Prompt la ban tu soan (dac ta khong co prompt goc)."""
import statistics
from . import CRIT, PASSES, prompts, rules
from .data import ielts_round

from .prompts import FLAGS
CATS = ["SupportingClaim", "CentralTopicNode", "CohesiveTie", "LexicalSpan", "GrammaticalSpan"]
INT = {"type": "integer"}; STR = {"type": "string"}; BOOL = {"type": "boolean"}
def obj(**p): return {"type": "object", "properties": p, "required": list(p), "additionalProperties": False}
def arr(x): return {"type": "array", "items": x}
SPAN = obj(criterion={"type": "string", "enum": list(CRIT)}, category={"type": "string", "enum": CATS}, quote=STR, prompt_part_id=STR)
REC = obj(quote=STR, prompt_part_id=STR)
SCORES = obj(**{c: INT for c in CRIT}); QUOTES = arr(obj(criterion={"type": "string", "enum": list(CRIT)}, quote=STR))
ANCHOR = "Reference anchor: a Band 7 response addresses the task fully, is logically organised, and shows good but imperfect control of vocabulary and grammar."

def band_ok(*vals):
    return None if all(type(v) is int and 0 <= v <= 9 for v in vals) else "diem ngoai thang 0-9"
def scores_ok(d): return band_ok(*[d[c] for c in CRIT])


class Runner:
    def __init__(self, client, essay, pass_id, version="b1", changes=None):
        self.book = prompts.Book(version, changes); self.task = self.book.task
        self.c, self.e, self.p, self.t, self.used = client, essay, pass_id, PASSES[pass_id], []
        self.order = CRIT[::-1] if pass_id == "pass5_order_anchor" else CRIT
        self.para = pass_id == "pass6_paraphrase"
        note = "" if essay.paragraphs_ok else "\nNote: paragraph breaks were lost when this essay was stored. Do not penalise missing paragraphing."
        self.doc = f"Prompt: {essay.prompt_text}\nPrompt parts:\n" + "\n".join(f"{i}: {d}" for i, d in essay.parts) + f"\nWord count: {essay.word_count}{note}\n<essay>\n{essay.text}\n</essay>"
        if pass_id == "pass5_order_anchor": self.doc += "\n" + ANCHOR

    def ask(self, role, task, schema_name, schema, check, temp=None, extra=""):
        d, r = self.c.call(essay=self.e, pass_id=self.p, role=role, system=self.book.system(task, role, self.para), user=self.doc + extra, schema_name=schema_name, schema=schema,
                           temperature=self.t if temp is None else temp, check=check)
        self.used.append(r); return d

    def row(self, scores, spans=(), bad=(), **kw):
        mean = sum(scores[c] for c in CRIT) / 4
        return {**{c: scores[c] for c in CRIT}, "raw_mean": mean, "rounded_band": ielts_round(mean), "predicted_trait_spread": max(scores.values()) - min(scores.values()),
                "verified_quote_count": len(spans), "unverified_quote_count": len(bad), "has_unverified_quote": bool(bad), "initial_unverified_quote_count": len(bad), "recovered_span_count": 0, "spans": list(spans), "bad_spans": list(bad),
                **{f"stage3_shift_{c}": 0 for c in CRIT}, "agent_calls": len(self.used), "tokens_in": sum(r["tokens_in"] for r in self.used), "tokens_out": sum(r["tokens_out"] for r in self.used),
                "tokens_used": sum(r["tokens_in"] + r["tokens_out"] for r in self.used), "latency_ms": round(sum(r["ms"] for r in self.used), 1), **kw}

    def simple_quotes(self, qs):
        good, bad = rules.check_quotes(self.e, [dict(q, prompt_part_id="", category="") for q in qs]); return dict(spans=good, bad=bad)

    # --- M2 / M3
    @staticmethod
    def fresh(old, new):  # cung mot trich dan khong duoc dem hai lan (anh huong KU-*-02, KU-*-03 va evidence_sparsity)
        key = lambda s: (s["criterion"], s["start_char"], s["end_char"], s["prompt_part_id"] if s["criterion"] == "TR" else ""); seen, out = {key(s) for s in old}, []
        for s in new:
            if key(s) not in seen: seen.add(key(s)); out.append(s)
        return out

    def evidence(self):
        d = self.ask("stage1_extractor", self.task("s1"),
                     "stage1", obj(spans=arr(SPAN), **{f: BOOL for f in FLAGS}), lambda d: None if all(type(d[f]) is bool for f in FLAGS) and type(d["spans"]) is list else "co khong hop le")
        good, bad = rules.check_quotes(self.e, d["spans"]); good = self.fresh([], good); repaired, first_bad = bool(bad), len(bad)
        bad = [s for s in bad if s["quote"].strip()]  # trich dan rong thi khong co gi de sua. DeepSeek bi goi sua mot trich dan rong da lap mot cau 183 lan den het gioi han do dai
        if bad:
            lines = "\n".join(f"- [{s['criterion']}] part='{s['prompt_part_id']}' quote: {s['quote']}" for s in bad)
            fix = self.ask("stage1_quote_repair", self.task("s1_fix"),
                           "stage1_repair", obj(spans=arr(SPAN)), lambda d: None if type(d["spans"]) is list else "spans", extra=f"\nInvalid spans:\n{lines}")
            g2, bad = rules.check_quotes(self.e, fix["spans"]); good += self.fresh(good, [dict(s, origin="stage1_quote_repair") for s in g2])
        for i, s in enumerate(good): s["span_id"] = f"sp_{i:02d}"
        return d, good, bad, repaired, first_bad

    def ontomas(self, review):
        s1, spans, bad, repaired, first_bad = self.evidence(); prov, recovered = {}, 0
        frozen = list(spans)
        for c in self.order:
            ev = "\n".join(f"- {s['span_id']} {s['prompt_part_id']} \"{s['quote']}\"" for s in frozen if s["criterion"] == c) or "(none)"
            d = self.ask(f"stage2_scorer_{c}", self.task("s2", [c]),
                         "trait_score", obj(provisional_score=INT, recovered_quotes=arr(REC)), lambda d: band_ok(d["provisional_score"]), extra=f"\nVerified evidence for {c}:\n{ev}")
            prov[c] = d["provisional_score"]
            g, _ = rules.check_quotes(self.e, [dict(q, criterion=c, category="") for q in d["recovered_quotes"]])
            g = self.fresh(spans, g)
            for i, s in enumerate(g): spans.append(dict(s, span_id=f"sp_rec_{c}_{i}", origin=f"stage2_scorer_{c}"))
            recovered += len(g)
        f = rules.facts(self.e, s1, spans); flags = rules.audit(f, prov); final = dict(prov)
        if review:
            for c in self.order:
                if flags[c]:
                    ev = "\n".join(f"- {s['span_id']} \"{s['quote']}\"" for s in spans if s["criterion"] == c) or "(none)"
                    why = "\n".join(f"- {k}: {rules.KUS[k]['text']}" for k in flags[c])
                    final[c] = self.ask(f"stage3_reviewer_{c}", self.task("s3", [c]),
                                        "trait_review", obj(final_score=INT), lambda d: band_ok(d["final_score"]), extra=f"\nProvisional {c} band: {prov[c]}\nRules not met:\n{why}\nEvidence for {c}:\n{ev}")["final_score"]
        post = rules.audit(f, final)
        return self.row(final, spans, bad, recovered_span_count=recovered, quote_repair_used=repaired, initial_unverified_quote_count=first_bad, **{f"stage3_shift_{c}": final[c] - prov[c] for c in CRIT}, 
                        total_shacl_flags=sum(map(len, flags.values())), unresolved_flag_count=sum(map(len, post.values())), triggered_ku_ids=";".join(k for c in CRIT for k in flags[c]),
                        omitted_prompt_part_pred=not all(f["covered"].values()), has_descriptor_contradiction=any(post.values()), facts=f, flags=flags)

    # --- doi chung
    def whole(self, role, temp=None):
        return self.ask(role, self.task("whole", self.order), "whole_essay",
                        obj(**{c: INT for c in self.order}, evidence=QUOTES), scores_ok, temp)
    def m01(self):
        d = self.whole("m0_1_zeroshot"); return self.row({c: d[c] for c in CRIT}, **self.simple_quotes(d["evidence"]))
    def m0(self):
        ds = [self.whole(f"m0_sc_sample_{i}", self.t if i == 1 else 0.3) for i in range(1, 8)]
        return self.row({c: int(statistics.median(d[c] for d in ds)) for c in CRIT}, **self.simple_quotes(ds[0]["evidence"]))
    def m1(self):
        d = self.ask("m1_plain_json_extractor", self.task("m1_extract"), "plain_evidence", obj(evidence=QUOTES), lambda d: None if type(d["evidence"]) is list else "evidence")
        s = {}
        for c in self.order:
            ev = "\n".join(f"- {q['quote']}" for q in d["evidence"] if q["criterion"] == c) or "(none)"
            s[c] = self.ask(f"m1_plain_scorer_{c}", self.task("m1_score", [c]), "plain_score", obj(score=INT), lambda d: band_ok(d["score"]), extra=f"\nEvidence for {c}:\n{ev}")["score"]
        return self.row(s, **self.simple_quotes(d["evidence"]))
    def p1(self):
        comp = self.ask("p1_rubric_decomposer", self.task("p1_parts", self.order), "components",
                        obj(**{c: arr(STR) for c in self.order}), lambda d: None if all(type(d[c]) is list for c in CRIT) else "components")
        s, q = {}, []
        for c in self.order:
            d = self.ask(f"p1_trait_{c}", self.task("p1_trait", [c]), "component_score", obj(score=INT, quote=STR), lambda d: band_ok(d["score"]),
                         extra="\nComponents:\n" + "\n".join(f"- {x}" for x in comp[c]))
            s[c] = d["score"]; q.append({"criterion": c, "quote": d["quote"]})
        f = self.ask("p1_aggregator", self.task("p1_final"), "final_scores", SCORES, scores_ok, extra=f"\nBands: {s}")
        return self.row({c: f[c] for c in CRIT}, **self.simple_quotes(q))
    def p2(self):
        s, a, q = {}, {}, []
        for c in self.order:
            d = self.ask(f"p2_init_{c}", self.task("p2_init", [c]), "debate_init", obj(score=INT, argument=STR, quote=STR), lambda d: band_ok(d["score"]))
            s[c], a[c] = d["score"], d["argument"]; q.append({"criterion": c, "quote": d["quote"]})
        for i in (1, 2):
            d = self.ask(f"p2_peer_debate_round{i}", self.task("p2_debate", self.order), "debate_round", obj(**{c: INT for c in self.order}, summary=STR), scores_ok,
                         extra=f"\nCurrent bands: {s}\nArguments: {a}")
            s, a = {c: d[c] for c in CRIT}, d["summary"]
        f = self.ask("p2_consensus_judge", self.task("p2_final", self.order), "final_scores", SCORES, scores_ok, extra=f"\nBands after debate: {s}\nSummary: {a}")
        return self.row({c: f[c] for c in CRIT}, **self.simple_quotes(q))
    def run(self, system):
        return {"M3": lambda: self.ontomas(True), "M2": lambda: self.ontomas(False), "M1": self.m1, "M0": self.m0, "M0-1": self.m01, "P1_AutoSCORE": self.p1, "P2_MATE": self.p2}[system]()

def run_system(client, essay, pass_id, system, version="b1"): return Runner(client, essay, pass_id, version).run(system)
