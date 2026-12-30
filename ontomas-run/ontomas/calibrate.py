"""Lop bo sung cua ban trien khai: hoc do lech tu dev, tru vao raw_mean cua band tong. Diem goc luon la ket qua chinh, log goc khong bi sua."""
import math
import numpy as np
from scipy.stats import t as student_t
from . import CRIT, stats
from .data import ielts_round

def learn(dev):
    """dev = DataFrame mot he, mot model, pass1. Chi tru khi khoang tin cay 95% khong chua 0; lam tron ve buoc 0.25 vi raw_mean di theo buoc do."""
    e = (dev.raw_mean - dev.human_raw_mean).to_numpy(float); m, half = e.mean(), student_t.ppf(.975, len(e) - 1) * e.std(ddof=1) / math.sqrt(len(e))
    step = math.copysign(math.floor(abs(m) / .25 + .5) * .25, m) if abs(m) > half else 0.0
    return {"n_dev": len(e), "bias": round(float(m), 4), "ci_95": [round(float(m - half), 4), round(float(m + half), 4)], "offset": step + 0.0, "trait_bias": {c: round(float((dev[c] - dev[f"human_{c}"]).mean()), 4) for c in CRIT}}

def apply(raw_mean, offset): return ielts_round(min(9.0, max(0.0, raw_mean - offset)))

def compare(test, offset, B=2000):
    h, a, g = test.human_rounded_band.to_numpy(float), test.rounded_band.to_numpy(float), test.student_id_anon.to_numpy(); b = np.array([apply(x, offset) for x in test.raw_mean]); X = np.column_stack([a, b])
    out = {"offset": offset, "n": len(h)}
    for k, f in (("qwk", stats.qwk), ("mae", lambda p, q: np.abs(p - q).mean()), ("bias", lambda p, q: (q - p).mean())):
        out[k] = {"truoc": round(f(h, a), 4), "sau": round(f(h, b), 4), "chenh_ci_95": [round(v, 4) for v in stats.boot_ci(h, X, g, lambda p, q: f(p, q[:, 1]) - f(p, q[:, 0]), B)] if offset else [0.0, 0.0]}
    return out
