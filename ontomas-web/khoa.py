"""Dien, kiem tra, xoa API key. Key chi duoc ghi vao tep .env cua pipeline va chi duoc gui toi dung dich vu cua no.
Khong ham nao tra gia tri key ra ngoai, ke ca trong thong bao loi."""
import http.client, json, os, re, threading, urllib.error, urllib.request
import core as C, jobs as J, registry as R

ENV, L = C.PIPE / ".env", threading.RLock()
PAGE = {"deepinfra": "https://deepinfra.com/dash/api_keys", "openai": "https://platform.openai.com/api-keys", "google": "https://aistudio.google.com/apikey", "anthropic": "https://console.anthropic.com/settings/keys"}

def services():
    """{ten bien: dich vu} cua DeepInfra va cua cac model da khai bao. Dia chi lay tu may chu, khong bao gio lay tu trang web gui len."""
    h = R.HOSTS["deepinfra"]; out = {h["key"]: {"id": "deepinfra", "name": h["name"], "provider": h["provider"], "url": h["base_url"], "models": []}}
    for k, c in R.read().items():
        i = R.host_of(c); s = out.setdefault(c["key"], {"id": i, "name": R.HOSTS[i]["name"] if i != "other" else re.sub(r"^https?://([^/:]+).*", r"\1", c["base_url"] or ""), "provider": c["provider"], "url": c["base_url"], "models": []}); s["models"].append(C.nice(k, c["model"]))
    return out
def lines(): return ENV.read_bytes().decode("utf-8-sig", "surrogateescape").splitlines(keepends=True) if ENV.exists() else []
def of(l): return l.split("=", 1)[0].strip() if "=" in l and not l.lstrip().startswith("#") else None
def stored(env):
    for l in lines():  # giong load_env: dong dau tien co gia tri duoc dung
        if of(l) == env and (v := l.split("=", 1)[1].strip().strip('"')): return v
    return None
def where(env): return "os" if (os.environ.get(env) or "").strip() else "file" if stored(env) else ""
def view(_=None): return {"keys": [{"env": e, "service": s["id"], "name": s["name"], "models": s["models"], "state": where(e), "page": PAGE.get(s["id"], "")} for e, s in services().items()], "file": str(ENV)}

def known(d):
    env = d.get("env"); s = services().get(env) if isinstance(env, str) else None
    if not s: raise ValueError("Không có dịch vụ này")
    return env, s
def editable(env):
    if where(env) == "os": raise ValueError(f"{env} đang lấy từ biến môi trường của Windows, nên tệp .env không có tác dụng. Hãy sửa hoặc xóa biến đó trong Windows rồi mở lại web app." if os.name == "nt" else f"{env} đang lấy từ biến môi trường của máy, nên tệp .env không có tác dụng.")
    if any(j["status"] == "running" for j in J.listing()): raise ValueError("Đang có lượt chạy. Đợi xong rồi hãy đổi key.")
def clean(env, v):
    if not isinstance(v, str) or not v.strip(): raise ValueError("Bạn chưa dán key")
    v = v.strip()
    if v.startswith(env): raise ValueError("Chỉ dán phần key nằm sau dấu =")
    if len(v) > 500: raise ValueError("Key quá dài. Hãy chép lại đúng một key.")
    if not re.fullmatch(r"[!-~]+", v) or re.search(r"[\"'`\\]", v): raise ValueError("Key không được có khoảng trắng, xuống dòng, dấu nháy hay chữ có dấu. Hãy chép lại.")
    if len(v) < 8: raise ValueError("Key quá ngắn. Hãy chép lại cả key.")
    return v
def write(env, v):
    """Chi doi dong cua env, giu nguyen moi dong khac va chu thich. Khong de lai ban sao nao chua key."""
    src = ENV.read_bytes() if ENV.exists() else b""; bom = src[:3] if src.startswith(b"\xef\xbb\xbf") else b""; eol = "\r\n" if b"\r\n" in src or (not src and os.name == "nt") else "\n"; out, done = [], False
    for l in lines():
        if of(l) != env: out.append(l); continue
        if not done: out.append(f"{env}={v}{eol}"); done = True  # dong trung ten phia sau bi bo, neu khong key cu van con trong tep
    if not done:
        if out and not out[-1].endswith(("\n", "\r")): out[-1] += eol
        out.append(f"{env}={v}{eol}")
    t = ENV.with_name(".env.tam")
    try:
        fd = os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f: f.write(bom + "".join(out).encode("utf-8", "surrogateescape")); f.flush(); os.fsync(f.fileno())
        if ENV.exists() and os.name != "nt": os.chmod(t, ENV.stat().st_mode & 0o777)
        os.replace(t, ENV)
    finally:
        if t.exists(): t.unlink()

class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None  # khong mang key theo sang dia chi khac
def ask(s, v):
    """Ma tra loi cua dich vu, None neu khong ket noi duoc. Chi xem ma, khong doc noi dung."""
    u = "https://api.anthropic.com/v1/models" if s["provider"] == "anthropic" else s["url"].rstrip("/") + "/models"
    h = {"User-Agent": "OntoMAS"} | ({} if not v else {"x-api-key": v, "anthropic-version": "2023-06-01"} if s["provider"] == "anthropic" else {"Authorization": "Bearer " + v})
    try:
        with urllib.request.build_opener(Stay).open(urllib.request.Request(u, headers=h), timeout=12) as r: return r.status
    except urllib.error.HTTPError as x: x.close(); return x.code
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError): return None
def probe(s, v):
    """yes: dich vu nhan key. no: tu choi. unknown: chua biet."""
    c = ask(s, v)
    if c in (401, 403) or (c == 400 and s["id"] == "google"): return "no"
    if c == 200 and (s["id"] != "other" or ask(s, "") in (401, 403)): return "yes"  # dich vu la co the tra loi 200 ca khi khong co key
    return "unknown"

def save(d):
    env, s = known(d); editable(env); v = clean(env, d.get("value")); r = probe(s, v)
    if r == "no": raise ValueError(f"{s['name']} không nhận key này nên chưa lưu. Kiểm tra lại xem đã chép đủ chưa.")
    with L: editable(env); write(env, v)
    return {"check": r} | view()
def delete(d):
    env, _ = known(d)
    with L:
        editable(env)
        if stored(env): write(env, "")
    return view()
def test(d):
    env, s = known(d); v = (os.environ.get(env) or "").strip() or stored(env)
    if not v: raise ValueError("Chưa có key để kiểm tra")
    return {"check": probe(s, v)}
