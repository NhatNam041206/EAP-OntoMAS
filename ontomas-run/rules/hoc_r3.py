"""Hoc trong so R3 tu ELLIPSE. Dung: python rules/hoc_r3.py <ELLIPSE_Final_github_train.csv> <tep luu so loi.csv>. Can LanguageTool, mat khoang 7 phut."""
import hashlib, json, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ontomas import langcheck as C
raw = Path(sys.argv[1]).read_bytes(); d = pd.read_csv(sys.argv[1]); T = {str(i): t for i, t in d.full_text.items()}
N = C.cached(T, sys.argv[2]); X = np.array([C.features(t, *N[i]) for i, t in T.items()]); out = {"source": "ELLIPSE Corpus (Crossley et al.), train split, CC BY 4.0", "source_sha256": hashlib.sha256(raw).hexdigest(), "n_essays": len(d), "languagetool": C.LT, "features": list(C.FEATS), "ridge_lambda": 5.0}
k = np.random.default_rng(20261229).integers(0, 5, len(d))
for c in ("Vocabulary", "Grammar"):
    y = d[c].to_numpy(float); p = np.zeros(len(y))
    for j in range(5): p[k == j] = C.predict(C.ridge(X[k != j], y[k != j]), X[k == j])
    out[c] = {**C.ridge(X, y), "cv5_pearson": round(float(np.corrcoef(p, y)[0, 1]), 4), "cv5_mae": round(float(np.abs(p - y).mean()), 4), "mae_always_mean": round(float(np.abs(y - y.mean()).mean()), 4)}
    print(c, dict(zip(C.FEATS, np.round(out[c]["coef"], 3))), out[c]["cv5_pearson"], out[c]["cv5_mae"], out[c]["mae_always_mean"])
C.WEIGHTS.write_text(json.dumps(out, indent=1), "utf-8")
