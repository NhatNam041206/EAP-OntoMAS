"""Gui token va chi phi cua tung luot goi sang Langfuse. Chi bat khi .env co LANGFUSE_PUBLIC_KEY va LANGFUSE_SECRET_KEY.
KHONG gui prompt, bai viet, cau tra loi hay ma bai. Loi o day khong bao gio lam dung pipeline va khong doi ket qua."""
import hashlib, os, sys, threading

_lf = None; _off = False; _lock = threading.Lock()

def _client():
    with _lock: return _open()  # nhieu luong cung goi: chi mo mot ket noi

def _open():
    global _lf, _off
    if _off or _lf: return _lf
    if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")): _off = True; return None
    try:
        from langfuse import Langfuse
        _lf = Langfuse()
    except Exception as x: _off = True; print(f"Langfuse khong bat duoc, pipeline van chay: {type(x).__name__}: {x}", file=sys.stderr)
    return _lf

def usage_details(raw, tin, tout):
    """Moi token chi nam trong mot nhom, theo yeu cau cua Langfuse. tin, tout la so pipeline da ghi (tout da gom token suy luan)."""
    raw = raw or {}; d = raw.get("prompt_tokens_details") or {}
    if "cache_read_input_tokens" in raw or "cache_creation_input_tokens" in raw:  # Anthropic: input_tokens da khong gom cache
        rd, wr = raw.get("cache_read_input_tokens") or 0, raw.get("cache_creation_input_tokens") or 0; inp = tin
    else: rd, wr = d.get("cached_tokens") or 0, d.get("cache_write_tokens") or 0; inp = tin - rd - wr
    u = {"input": inp, "output": tout}
    if rd: u["input_cache_read"] = rd
    if wr: u["input_cache_creation"] = wr
    return u

def send(r, provider_url, prefix=""):
    lf = _client()
    if not lf: return
    try:
        raw = r.get("usage_raw") or {}; cost = None
        if "deepinfra" in (provider_url or ""):  # Langfuse khong co gia DeepInfra: lay so DeepInfra bao, khong co thi lay so pipeline tinh
            e = raw.get("estimated_cost"); cost = {"total": float(e if e is not None else r["usd"])}
        tid = lf.create_trace_id(seed="|".join(map(str, (prefix, r["model"], r["pass_id"], hashlib.sha256(r["essay_id"].encode()).hexdigest()))))
        g = lf.start_observation(trace_context={"trace_id": tid}, name=r["role"], as_type="generation", model=r["model"], usage_details=usage_details(raw, r["tokens_in"], r["tokens_out"]), cost_details=cost,
            level="DEFAULT" if r["ok"] else "WARNING", metadata={"pass_id": r["pass_id"], "ok": r["ok"], "stop": r["stop"], "ms": round(r["ms"]), "usd_pipeline": r["usd"]})
        g.end()
    except Exception as x: print(f"Langfuse: bo qua mot luot ({type(x).__name__})", file=sys.stderr)

def flush():
    if _lf:
        try: _lf.flush()
        except Exception as x: print(f"Langfuse: chua gui het ({type(x).__name__})", file=sys.stderr)
