"""Cau hinh cham bai: model, thong so, prompt va tran chi, co ten rieng. Ban goc luon con; sua thi thanh cau hinh moi.
Doi thong so se tao ban sao cua model, sua cau se tao ban prompt moi, nen cau hinh da khoa khong bi dung toi."""
import json, os, secrets, threading, time
import core as C, registry as R

F, L, CAP = C.STATE / "cau_hinh.json", threading.RLock(), .1
def read(): return json.loads(F.read_text("utf-8")) if F.exists() else []
def write(x): t = F.with_suffix(".tmp"); t.write_text(json.dumps(x, ensure_ascii=False, indent=1), "utf-8"); os.replace(t, F)
def default_prompt():
    c, V = C.locked_config(), [v["name"] for v in C.versions() if not v.get("error")]; return next((v for v in ((c or ("",))[0], "b3", "b2") if v in V), V[0])
def view(ms=None):
    """Moi model dang dung mot cau hinh goc, roi den cac cau hinh nguoi dung da luu ma model va prompt con ton tai."""
    ms = {m["key"]: m for m in (ms or R.view()[0]) if m["shown"]}; p = default_prompt(); V = {v["name"] for v in C.versions() if not v.get("error")}; mine = [c for c in read() if c["key"] in ms and c["prompt"] in V]; has = {c["key"] for c in mine}
    return [{"id": "goc:" + k, "name": f"{m['name']}, prompt {p}", "key": k, "prompt": p, "cap": CAP, "base": True} for k, m in ms.items() if m["locked"] or k not in has] + [c | {"base": False} for c in mine]
def save(d):
    s = lambda k: str(d.get(k) or "").strip(); name, key, ver = s("name")[:60], d.get("key"), d.get("prompt"); ch = d.get("changes") or {}
    if not name: raise ValueError("Bạn chưa đặt tên cho cấu hình")
    try: cap = float(str(d.get("cap") or CAP).replace(",", "."))
    except ValueError: raise ValueError("Trần chi phải là số, ví dụ 0,10") from None
    if not .01 <= cap <= 5: raise ValueError("Trần chi cho một bài phải từ 0,01 đến 5 USD")
    with L:
        A = read()
        if any(c["name"].casefold() == name.casefold() for c in view()): raise ValueError("Đã có cấu hình mang tên này")
        local = {m["key"] for m in R.view()[0] if m["local"]}
        if key not in local: R.clone(key, d.get("level") or "", d.get("max_tokens"), dry=True)  # kiem tra truoc, de khong luu prompt roi moi bao loi
        elif d.get("level") or d.get("max_tokens"): raise ValueError("Model trên máy đặt thông số trong Ollama, không đặt ở đây")
        if ch: ver = C.prompt_save({"base": ver, "changes": ch, "note": name})["name"]
        else: C.prompt_view(ver)
        if key not in local: key = R.clone(key, d.get("level") or "", d.get("max_tokens"))
        c = {"id": "rieng:" + secrets.token_hex(4), "name": name, "key": key, "prompt": ver, "cap": round(cap, 2), "t": time.time()}; write(A + [c]); return c
def delete(d):
    with L:
        A = read(); B = [c for c in A if c["id"] != d.get("id")]
        if len(A) == len(B): raise ValueError("Không có cấu hình này")
        write(B); return {"ok": True}
