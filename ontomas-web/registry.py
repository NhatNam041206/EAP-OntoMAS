"""Them, sua, an, xoa model. Ghi vao models.json cua pipeline de dong lenh va web dung chung mot danh sach.
Model da khoa hoac da co ket qua that thi khong doi duoc tham so: neu doi, khoa mat hieu luc va mot ten se mang ket qua cua hai cau hinh."""
import copy, json, os, re, threading
import core as C

HOSTS = {"deepinfra": {"name": "DeepInfra", "provider": "openai", "base_url": "https://api.deepinfra.com/v1/openai", "key": "DEEPINFRA_API_KEY", "max_param": "max_tokens"},
         "openai": {"name": "OpenAI", "provider": "openai", "base_url": "https://api.openai.com/v1", "key": "OPENAI_API_KEY", "max_param": "max_completion_tokens"},
         "google": {"name": "Google Gemini", "provider": "openai", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/", "key": "GEMINI_API_KEY", "max_param": "max_tokens"},
         "anthropic": {"name": "Anthropic", "provider": "anthropic", "base_url": None, "key": "ANTHROPIC_API_KEY", "max_param": "max_tokens"}}
SHOW, L = C.STATE / "hien_model.json", threading.RLock()
LEVELS = ("", "none", "minimal", "low", "medium", "high")

def read(): return json.loads(C.API_FILE.read_text("utf-8"))
def write(cfgs):
    """Giu cach trinh bay moi model mot dong. Giu ban truoc trong state de quay lai duoc."""
    (C.STATE / "models.truoc.json").write_bytes(C.API_FILE.read_bytes()); t = C.API_FILE.with_suffix(".tmp")
    t.write_bytes(("{\n" + ",\n".join(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in cfgs.items()) + "\n}\n").encode()); json.loads(t.read_text("utf-8")); os.replace(t, C.API_FILE)

def flags(): return json.loads(SHOW.read_text("utf-8")) if SHOW.exists() else {}
def show(key, on):
    f = flags() | {key: bool(on)}; t = SHOW.with_suffix(".tmp"); t.write_text(json.dumps(f, indent=1), "utf-8"); os.replace(t, SHOW)
def locked(): return set(json.loads(C.LOCK.read_text("utf-8"))["models"]) if C.LOCK.exists() else set()
def used(): return {m[3] for d, fs in C.run_dirs().items() for f in fs if (m := C.NAME.match(f.name)) and m[2] == "live" and f.stat().st_size}
def host_of(c): return next((h for h, x in HOSTS.items() if x["key"] == c["key"] and x["base_url"] == c["base_url"] and x["provider"] == c["provider"]), "other")
def level(c):
    x = c.get("extra") or {}
    return "none" if (x.get("thinking") or {}).get("type") == "disabled" else x.get("reasoning_effort", "")

def view():
    ms, ol = C.models_view(); f, lk, us, cf = flags(), locked(), used(), read()
    for m in ms:
        m |= {"shown": f.get(m["key"], m["group"] == "main"), "locked": m["key"] in lk and not m["local"], "used": m["key"] in us}
        if not m["local"]: c = cf[m["key"]]; m |= {"service": host_of(c), "base_url": c["base_url"], "level": level(c), "seed": bool(c.get("seed")), "max_tokens": c.get("max_tokens")}
    return [m for m in ms if m["shown"] or m["ready"] or not m["local"]], ol  # model Ollama chua co tren may thi khong can hien

def variant(key, model, ms):
    """Cau hinh rieng (tep model khac) cua mot model dang hien: van la luot cua model do. Tra ve ma cua model do."""
    return None if any(m["key"] == key for m in ms) else next((m["key"] for m in ms if m["shown"] and m["model"] == model), None)
def shown(): return {m["key"] for m in view()[0] if m["shown"]}

def build(d, old=None):
    s = lambda k, n=200: str(d.get(k) or "").strip()[:n]; name, model, host = s("name", 60), s("model"), d.get("service")
    if not name: raise ValueError("Bạn chưa đặt tên hiển thị")
    if not re.fullmatch(r"[A-Za-z0-9][\w./:@-]{1,150}", model): raise ValueError("Mã model chỉ gồm chữ, số và các dấu . / : @ - _, ví dụ zai-org/GLM-5.2")
    if host in HOSTS: h = HOSTS[host]
    elif host == "other":
        url, key = s("base_url", 300), s("env", 60)
        if not re.fullmatch(r"https://[\w.-]+(:\d+)?(/[\w./-]*)?|http://(127\.0\.0\.1|localhost)(:\d+)?(/[\w./-]*)?", url): raise ValueError("Địa chỉ API phải bắt đầu bằng https://")
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,40}_API_KEY", key): raise ValueError("Tên key phải viết hoa và kết thúc bằng _API_KEY, ví dụ TOGETHER_API_KEY")
        if key in {x["key"] for x in HOSTS.values()}: raise ValueError(f"{key} chỉ được gửi tới đúng nhà cung cấp của nó. Hãy đặt tên key khác cho dịch vụ này.")  # khong de key cua hang nay bay sang may chu khac
        h = {"provider": "openai", "base_url": url, "key": key, "max_param": "max_tokens"}
    else: raise ValueError("Bạn chưa chọn dịch vụ")
    price = []
    for k, w in (("price_in", "Giá token vào"), ("price_out", "Giá token ra")):
        try: v = float(str(d.get(k)).replace(",", "."))
        except ValueError: raise ValueError(f"{w} phải là số") from None
        if not 0 <= v <= 1000: raise ValueError(f"{w} phải từ 0 đến 1000 USD cho 1 triệu token")  # gia sai thi tran chi mat tac dung, nen bat buoc nhap
        price.append(v)
    lv = d.get("level") or ""
    if lv not in LEVELS: raise ValueError("Mức suy luận không hợp lệ")
    if h["provider"] == "anthropic" and lv not in ("", "none"): raise ValueError("Với Anthropic, trang này chỉ hỗ trợ tắt suy luận hoặc để mặc định")
    mt = d.get("max_tokens")
    if mt not in (None, ""):
        try: mt = int(mt)
        except (TypeError, ValueError): raise ValueError("Giới hạn token ra phải là số nguyên") from None
        if not 256 <= mt <= 65536: raise ValueError("Giới hạn token ra phải từ 256 đến 65536")
    same = old and host_of(old) == host and (host != "other" or (old["base_url"], old["key"]) == (h["base_url"], h["key"])); c = copy.deepcopy(old) if same else {"group": (old or {}).get("group", "other"), "extra": {"store": False} if host == "openai" else {}} | ({"headers": {"X-Data-Retention": "zero"}} if h["provider"] == "openai" else {})
    c |= {k: h[k] for k in ("provider", "base_url", "key", "max_param") if not (same and k == "max_param")} | {"name": name, "model": model, "price": price, "temperature": d.get("temperature") is True, "seed": d.get("seed") is True}
    if not same or level(c) != lv:
        for k in ("reasoning_effort", "thinking"): c["extra"].pop(k, None)
        if lv: c["extra"] |= {"thinking": {"type": "disabled"}} if h["provider"] == "anthropic" else {"reasoning_effort": lv}
    c.pop("max_tokens", None)
    if mt not in (None, ""): c["max_tokens"] = mt
    return c

def clone(key, lv, mt, dry=False):
    """Ban sao cua mot model voi muc suy luan hoac gioi han token khac. Da co ban giong het thi dung lai. Tra ve ma model."""
    with L:
        cfgs = read()
        if key not in cfgs: raise ValueError("Không có model này")
        o = cfgs[key]; strip = lambda x: {k: v for k, v in x.items() if k not in ("name", "price", "group")}
        c = build({"name": "x", "model": o["model"], "service": host_of(o), "base_url": o["base_url"], "env": o["key"], "price_in": o["price"][0], "price_out": o["price"][1], "level": lv, "max_tokens": mt, "temperature": bool(o.get("temperature")), "seed": bool(o.get("seed"))}, o)
        same = next((k for k, v in cfgs.items() if strip(v) == strip(c)), None)
        if same or dry: return same
        W = {"": "suy luận mặc định", "none": "tắt suy luận", "minimal": "suy luận rất thấp", "low": "suy luận thấp", "medium": "suy luận vừa", "high": "suy luận cao"}
        n = C.nice(key, o["model"]) + (", " + W[lv] if lv != level(o) else "") + (f", {c.get('max_tokens') or 'mặc định'} token" if c.get("max_tokens") != o.get("max_tokens") else ""); have = {C.nice(k, v["model"]).casefold() for k, v in cfgs.items()}; name, i = n[:56], 2
        while name.casefold() in have: name, i = f"{n[:52]} ({i})", i + 1
        return add(c | {"name": name, "group": "other"}, cfgs)

def add(c, cfgs):
    base = re.sub(r"[^a-z0-9]+", "-", c["name"].lower().encode("ascii", "ignore").decode()).strip("-")[:24].strip("-") or "model"; taken = set(cfgs) | set(C.model_sets()[1]) | used() | set(C.NICE) | {"all", "local"}; key, n = base, 2
    while key in taken: key, n = f"{base}-{n}", n + 1  # khong dung lai ma cua model da xoa, de ket qua cu khong bi gan cho model moi
    write(cfgs | {key: c}); show(key, True); return key

def save(d):
    with L:
        cfgs, key = read(), d.get("key") or ""
        if key:
            if key not in cfgs: raise ValueError("Không có model này")
            if key in locked(): raise ValueError("Model này nằm trong cấu hình đã khóa. Sửa nó sẽ làm khóa mất hiệu lực. Hãy nhân bản rồi sửa bản mới.")
            c = build(d, cfgs[key]); strip = lambda x: {k: v for k, v in x.items() if k not in ("name", "price", "group")}
            if key in used() and strip(c) != strip(cfgs[key]): raise ValueError("Model này đã có kết quả chạy thật nên chỉ đổi được tên và giá. Hãy nhân bản rồi sửa bản mới.")
        else:
            c = build(d)
        if any(k != key and C.nice(k, v["model"]).casefold() == c["name"].casefold() for k, v in cfgs.items()): raise ValueError("Đã có model mang tên này")
        if not key: return {"key": add(c, cfgs)}
        write(cfgs | {key: c}); return {"key": key}

def delete(d):
    with L:
        cfgs, key = read(), d.get("key")
        if key not in cfgs: raise ValueError("Không có model này")
        if key in locked(): raise ValueError("Model này nằm trong cấu hình đã khóa nên không xóa được. Bạn có thể ẩn nó.")
        if len(cfgs) == 1: raise ValueError("Cần giữ lại ít nhất một model")
        del cfgs[key]; write(cfgs); return {"ok": True}

def visible(d):
    with L:
        if d.get("key") not in {m["key"] for m in C.models_view()[0]}: raise ValueError("Không có model này")
        show(d["key"], d.get("on") is True); return {"ok": True}
