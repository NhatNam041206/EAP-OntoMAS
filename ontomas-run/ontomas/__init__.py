"""Ban viet lai EAP-OntoMAS theo dac ta. KHONG phai ma nguon goc; xem README."""
CRIT = ("TR", "CC", "LR", "GRA")
SYSTEMS = {"M3": "M3_EAP_OntoMAS", "M2": "M2_OntoMAS_NoReview", "M1": "M1_PlainJSON_MAS", "M0": "M0_SelfConsistency",
           "M0-1": "M0_1_SingleLLM", "P1_AutoSCORE": "P1_AutoSCORE", "P2_MATE": "P2_MATE"}
PASSES = {"pass1_t0": 0.0, "pass2_t03": 0.3, "pass3_t03": 0.3, "pass4_t03": 0.3, "pass5_order_anchor": 0.0, "pass6_paraphrase": 0.0}
