"""Tim loi trong bai bang LanguageTool chay ngay tren may nay. Khong goi model, khong gui bai di dau, khong doi diem cua OntoMAS.
Dung chung phien ban va cach loc voi ontomas/langcheck.py: chi nhan loi khi ca tieng Anh My va Anh Anh deu bao."""
import glob, hashlib, importlib, importlib.util, json, os, re, shutil, subprocess, sys, threading, time
from pathlib import Path
import core as C
try: from ontomas import langcheck as K; LT, FAST, SKIP = K.LT, K.FAST, K.SKIP
except ImportError: LT, FAST, SKIP = "6.8", {"pipelineCaching": True, "maxPipelinePoolSize": 8, "pipelineExpireTimeInSeconds": 3600, "maxSpellingSuggestions": 1}, ("TYPOGRAPHY", "STYLE", "REDUNDANCY", "PLAIN_ENGLISH", "REPETITIONS_STYLE")

LIB, IDLE, FORM = "language_tool_python==4.0.0", 900, 2  # FORM: tang len khi doi cach ghi ket qua, de khong doc lai ban cu
MEM = C.STATE / "loi"; MEM.mkdir(exist_ok=True)
L, S = threading.RLock(), {"tool": None, "t": 0.0, "job": None, "err": ""}
CAT = {"PUNCTUATION": "Dấu câu", "CASING": "Viết hoa", "CONFUSED_WORDS": "Nhầm từ", "COLLOCATIONS": "Kết hợp từ", "COMPOUNDING": "Viết liền, viết rời", "PROPER_NOUNS": "Tên riêng", "SEMANTICS": "Nghĩa câu", "NONSTANDARD_PHRASES": "Cách nói", "MULTITOKEN_SPELLING": "Chính tả"}
RULE = [("Lặp từ", r"WORD_REPEAT|DT_DT"), ("Số ít, số nhiều", r"COUNTABLE|MANY_NN|_NNS$|DT_NNS|ONE_PLURAL|EVERY_EACH|MANY_FEW|MUCH_MONEY"), ("Chia động từ", r"AGR|_VBZ|DONT_NEEDS|PLURAL_VERB|SINGULAR_VERB|HOW_IS_ARE"), ("Mạo từ", r"ARTICLE|^A_(INFORMATION|FEEDBACK)$"),
        ("Giới từ", r"PREPOSITION|NO_PREP|(DEPEND|RELY)_ON$|GRADUATE_FROM|DESPITE_OF|INTEREST_IN$|INSPIRED_WITH"), ("Dạng động từ", r"I_AM_VB|MD_|_VB[GND](_|$)|_TO_VB|PAST|INFINITIVE|MODAL|MISSING_TO|ENJOY_VB|AFFORD")]
def label(cat, rule):
    if cat == "TYPOS": return "Chính tả" if re.match("MORFOLOGIK|HUNSPELL", rule) else "Nhầm từ"
    return next((n for n, r in RULE if re.search(r, rule)), CAT.get(cat, "Ngữ pháp"))

# ---------- Java, thu vien, du lieu
EXE = "java.exe" if os.name == "nt" else "java"; _jv = {}
def java_version(p):
    try: sig = (str(p), Path(p).stat().st_mtime_ns)
    except OSError: return 0
    if sig not in _jv:
        try: t = subprocess.run([str(p), "-version"], capture_output=True, text=True, errors="replace", timeout=20, **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {})); m = re.search(r'version "(?:1\.)?(\d+)', t.stderr + t.stdout); _jv[sig] = int(m[1]) if m else 0
        except (OSError, subprocess.SubprocessError): return 0
    return _jv[sig]
def java():
    """Ban Java tu 17 tro len. Vua cai xong thi PATH cua cua so dang mo chua co, nen tim ca o cac cho cai quen thuoc."""
    pf = [os.environ.get(k) for k in ("ProgramFiles", "ProgramW6432")] + [os.path.join(os.environ.get("LOCALAPPDATA") or "", "Programs")] if os.name == "nt" else []
    cand = [shutil.which("java"), *(Path(b) / "bin" / EXE for b in (C.CFG.get("java"), os.environ.get("JAVA_HOME")) if b), *glob.glob(str(C.HERE / "java" / "**" / "bin" / EXE), recursive=True), *(p for b in pf if b for v in ("Eclipse Adoptium", "Java", "Microsoft", "Zulu", "Amazon Corretto", "BellSoft") for p in sorted(glob.glob(os.path.join(b, v, "*", "bin", EXE)), reverse=True))]
    return next((str(p) for p in cand if p and java_version(p) >= 17), None)
def lib(): importlib.invalidate_caches(); return importlib.util.find_spec("language_tool_python") is not None
def data():
    from language_tool_python.download_lt import LocalLanguageTool
    try: LocalLanguageTool.from_version_name(LT).get_jar_path(); return True
    except (FileNotFoundError, OSError): return False

def status(_=None):
    """java: thieu Java 17. data: con phai tai LanguageTool. loading: dang tai. ok: dung duoc."""
    if S["job"] and S["job"].is_alive(): return {"state": "loading", "note": ""}
    j = java(); return {"state": "java" if not j else "data" if not lib() or not data() else "ok", "note": S["err"], "version": LT}

def setup(_=None):
    """Nguoi dung bam moi chay: cai thu vien Python (vai MB) va tai LanguageTool (khoang 260 MB) tu trang chinh thuc."""
    with L:
        st = status()["state"]
        if st == "java": raise ValueError("Máy này chưa có Java 17. Cài Java trước rồi bấm lại.")
        if st == "data": S.update(err="", job=threading.Thread(target=_setup, daemon=True)); S["job"].start()
    return status()
def _setup():
    try:
        if not lib():
            r = subprocess.run([sys.executable, "-m", "pip", "install", LIB], capture_output=True, text=True, errors="replace", timeout=600)
            if r.returncode or not lib(): raise RuntimeError("không cài được language_tool_python. " + (r.stderr.strip().splitlines() or [""])[-1][:200])
        on_path(); from language_tool_python.download_lt import LocalLanguageTool
        LocalLanguageTool.from_version_name(LT).download()
        if not data(): raise RuntimeError("tải xong nhưng không thấy tệp chương trình")
    except (Exception, SystemExit) as x: S["err"] = f"Chưa tải được LanguageTool: {x}"[:400]

def on_path():
    """Thu vien tim Java qua PATH, nen dat ban Java vua chon len dau."""
    j = java()
    if not j: raise ValueError("Máy này chưa có Java 17")
    d = str(Path(j).parent)
    if os.environ.get("PATH", "").split(os.pathsep)[0] != d: os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")

# ---------- may tim loi: mo khi can, tu tat khi ranh de tra lai bo nho
def tool():
    if S["tool"] is None:
        on_path(); import language_tool_python as P
        t = P.LanguageTool("en-US", language_tool_download_version=LT, config=FAST)  # khong truyen remote_server: khong bao gio dung may chu cong cong
        if t.is_remote or not re.match(r"http://(127\.0\.0\.1|localhost|\[::1\]):", t.url): t.close(); raise RuntimeError("LanguageTool không chạy trên máy này nên đã dừng, để không gửi bài ra ngoài")
        S["tool"] = t; threading.Thread(target=_idle, args=(t,), daemon=True).start()
    S["t"] = time.time(); return S["tool"]
def close():
    with L: t, S["tool"] = S["tool"], None
    if t: t.close()
def _idle(t):
    while S["tool"] is t:
        time.sleep(20)
        with L:
            if S["tool"] is t and time.time() - S["t"] > IDLE: close()

def find(text):
    """[{s, e, fix, label, msg, typo}] theo thu tu trong bai, vi tri tinh theo ky tu cua Python."""
    with L:
        t = tool(); R = {}
        for g in ("en-US", "en-GB"): t.language = g; R[g] = [m for m in t.check(text) if m.category not in SKIP]
        S["t"] = time.time()
    both = {(m.offset, m.error_length, m.category == "TYPOS") for m in R["en-GB"]}; out, end = [], 0
    for m in sorted(R["en-US"], key=lambda m: (m.offset, -m.error_length)):
        if (m.offset, m.error_length, m.category == "TYPOS") not in both or m.offset < end or not text[m.offset:m.offset + m.error_length].strip(): continue
        end = m.offset + m.error_length; out.append({"s": m.offset, "e": end, "fix": (m.replacements or [""])[0], "label": label(m.category, m.rule_id), "msg": m.message, "typo": m.category == "TYPOS"})
    return out

def check(d):
    text = d.get("text")
    if not isinstance(text, str) or not text.strip(): raise ValueError("Chưa có bài để tìm lỗi")
    if len(text) > 20000: raise ValueError("Bài dài hơn 20.000 ký tự nên không tìm lỗi")
    f = MEM / (hashlib.sha256(f"{FORM}|{LT}|{text}".encode()).hexdigest()[:24] + ".json")
    if f.exists(): return {"state": "ok", "errors": json.loads(f.read_text("utf-8"))}
    st = status()
    if st["state"] != "ok": return st
    for k in range(2):  # lan dau khoi dong tren may cham co the qua 15 giay
        try: E = find(text); break
        except (Exception, SystemExit) as x:
            close()
            if k: return {"state": "error", "note": f"LanguageTool chưa chạy được: {type(x).__name__}: {x}"[:300]}
    t = f.with_suffix(f".{threading.get_ident()}.tmp"); t.write_text(json.dumps(E, ensure_ascii=False), "utf-8"); os.replace(t, f); return {"state": "ok", "errors": E}
