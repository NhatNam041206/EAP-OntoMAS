import hashlib, json, os, random, re, threading, time
from pathlib import Path
from . import monitor

class BudgetStop(RuntimeError): pass
class BadOutput(RuntimeError): pass
class NotCached(RuntimeError): pass

def load_env(path):
    p = Path(path)
    if p.exists():
        for l in p.read_text("utf-8-sig").splitlines():
            if "=" in l and not l.lstrip().startswith("#"):
                k, v = l.split("=", 1)
                if v.strip(): os.environ.setdefault(k.strip(), v.strip().strip('"'))

def stable_seed(*a): return int(hashlib.sha256("|".join(map(str, a)).encode()).hexdigest()[:8], 16) % 2**31

FORBIDDEN = ("human_scores", "rater_scores", "human_raw_mean", "human_rounded_band", "rater_1", "rater_2")
def guard(*texts):  # dac ta 1.3: chan neu nhan cua nguoi cham lot vao prompt
    for t in texts:
        for w in FORBIDDEN:
            if w in t: raise RuntimeError(f"Ro ri nhan nguoi cham vao prompt: {w}")

TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int}
def misfit(d, s, at="$"):
    """Kiem du lieu tra ve theo dung JSON schema da gui. Tra ve loi dau tien, hoac None. Khong kiem thi mot cau tra loi hong se nam mai trong cache."""
    t = TYPES[s["type"]]
    if not isinstance(d, t) or (t is int and isinstance(d, bool)): return f"{at}: can {s['type']}"
    if "enum" in s and d not in s["enum"]: return f"{at}: ngoai danh sach"
    if t is dict: return next((e for k, v in s["properties"].items() if (e := f"{at}: thieu {k}" if k not in d else misfit(d[k], v, f"{at}.{k}"))), None)
    if t is list: return next((e for i, v in enumerate(d) if (e := misfit(v, s["items"], f"{at}[{i}]"))), None)

def unwrap(t):
    """Vai may chu boc JSON trong khoi suy luan hoac ```json; chi bo phan boc, khong sua noi dung."""
    t = re.sub(r"^\s*<think>.*?</think>", "", t, flags=re.S).strip(); m = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", t, re.S); return m[1] if m else t

def salvage(t, fault):
    """Cau tra loi bi cat vi model khong dung (lap mot cau, hoac chi in khoang trang): bo phan tu dang viet do, dong ngoac. Chi nhan khi du moi truong bat buoc."""
    cuts, stack, inside, skip = [], [], False, False
    for i, c in enumerate(t):
        if inside:
            if skip: skip = False
            elif c == "\\": skip = True
            elif c == '"': inside = False
        elif c == '"': inside = True
        elif c in "{[": stack.append("}" if c == "{" else "]"); cuts.append((i + 1, "".join(reversed(stack))))
        elif c in "}]" and stack: stack.pop(); cuts.append((i + 1, "".join(reversed(stack))))
    for i, end in reversed(cuts):
        try: d = json.loads(t[:i] + end)
        except json.JSONDecodeError: continue
        if not fault(d): return t[:i] + end

ENDLESS = ("length", "max_tokens")
AGAIN = "\n\nWrite the JSON on one line with no extra spaces or line breaks, and stop after the closing brace."  # chi them vao lan goi lai sau khi model viet khong dung; khong noi gi ve cach cham
MONEY = re.compile(r"insufficient_quota|spend_limit|usage limits|credit balance", re.I)
class Client:
    """Goi model + cache JSONL + tran chi tieu. mode='mock' khong goi mang."""
    def __init__(self, name, cfg, out, mode="mock", max_usd=1.0, seed=20261229, replicate=0, cache_only=False):
        self.replicate, self.cache_only = replicate, cache_only
        self.name, self.cfg, self.mode, self.max_usd, self.seed = name, cfg, mode, max_usd, seed
        self.lock, self.locks, self.cache, self.bad, self.spent, self.dead, self.fails, self.order_warned = threading.Lock(), {}, {}, {}, 0.0, "", 0, False
        self.watch = self.served = None  # watch: ham soat tung luot goi cua lenh canary
        self.path = Path(out) / f"cache_{mode}_{name}.jsonl"; self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            raw = self.path.read_text("utf-8")
            if raw and not raw.endswith("\n"):  # dung giua chung: dong moi khong duoc noi vao dong bi cat
                with self.path.open("a", encoding="utf-8") as f: f.write("\n")
            for l in raw.split("\n"):
                try: r = json.loads(l)
                except json.JSONDecodeError: continue  # dong cuoi bi cat khi dung giua chung
                self.spent += r["usd"]
                if r["ok"]: self.cache[r["key"]] = r
                else: self.bad[r["key"]] = r["stop"] in ENDLESS
        if mode == "live":
            key = os.environ.get(cfg["key"])
            if not key: raise SystemExit(f"Thieu {cfg['key']} trong .env")
            if cfg["provider"] == "anthropic":
                import anthropic; self.api = anthropic.Anthropic(api_key=key, max_retries=5, timeout=180)
            else:
                import openai; self.api = openai.OpenAI(api_key=key, base_url=cfg["base_url"], max_retries=5, timeout=self.cfg.get("timeout", 180), default_headers=self.cfg.get("headers") or None)

    def call(self, *, essay, pass_id, role, system, user, schema_name, schema, temperature, check):
        guard(system, user); ran = False
        for attempt in (0, 1):
            body = {"provider": self.cfg["provider"], "base_url": self.cfg["base_url"], "model_id": self.cfg["model"], "extra": self.cfg["extra"], "essay_id": essay.essay_id,
                    "pass_id": pass_id, "role": role, "schema_name": schema_name, "json_schema": schema, "system_prompt": system, "user_prompt": user + AGAIN if ran else user,
                    "temperature": temperature if self.cfg["temperature"] else None, "call_seed": stable_seed(self.seed, self.cfg["model"], pass_id, role, attempt), "attempt": attempt}
            if self.replicate: body["replicate"] = self.replicate  # goi lai khong qua cache cu de do do lap lai
            key = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            with self.lock: kl = self.locks.setdefault(key, threading.Lock())
            if attempt == 0 and key not in self.cache and key in self.bad and (self.bad[key] or self.cache_only): ran = self.bad[key]; continue  # lan dau da biet la viet khong dung: 3/3 lan goi lai y nguyen deu lap lai loi, nen khong tra tien cho no nua
            with kl:
                r = self.cache.get(key)
                if r is None:
                    if self.cache_only: raise NotCached(role)
                    with self.lock:
                        if self.dead: raise BudgetStop(self.dead)
                        if self.mode == "live" and self.spent >= self.max_usd: raise BudgetStop(f"{self.name}: da chi {self.spent:.3f} USD, cham tran {self.max_usd}")
                    t0 = time.time()
                    text, tin, tout, stop, usage = (self._mock(essay, body) if self.mode == "mock" else self._live(body))
                    err = None
                    raw, text = len(text), unwrap(text); fault = lambda d: misfit(d, schema) or check(d)
                    try: data = json.loads(text); err = fault(data)
                    except (json.JSONDecodeError, KeyError, TypeError) as e: data, err = None, f"{type(e).__name__}: {e}"
                    kept = salvage(text, fault) if err and stop in ENDLESS else None
                    if kept: text, data, err = kept, json.loads(kept), None
                    p = self.cfg["price"]; usd = 0.0 if self.mode == "mock" else (tin * p[0] + tout * p[1]) / 1e6
                    r = {"key": key, "ok": err is None, "err": err, "essay_id": essay.essay_id, "pass_id": pass_id, "role": role, "schema_name": schema_name, "mode": self.mode, "model": self.cfg["model"], "tokens_in": tin,
                         "tokens_out": tout, "usd": usd, "ms": (time.time() - t0) * 1000, "stop": stop, "text": text, "usage_raw": usage, "model_served": self.served} | ({"cut": raw} if kept or err else {}) | ({"again": True} if ran else {})  # cut = so ky tu goc, ke ca khoang trang
                    with self.lock:
                        self.spent += usd
                        if r["ok"]: self.cache[key] = r
                        with self.path.open("a", encoding="utf-8") as f: f.write(json.dumps(r, ensure_ascii=False) + "\n")
                    if r["ok"] and list(data) != list(schema["properties"]) and not self.order_warned:  # vi du Ollama 0.40 xep khoa theo bang chu cai: co duoc dat truoc khi trich dan
                        self.order_warned = True; print(f"    CHU Y {self.name}: model tra loi khong theo thu tu truong da khai bao ({role}). Diem va co co the duoc dat truoc bang chung.")
                    if self.mode == "live": monitor.send(r, self.cfg["base_url"])
                if self.watch: self.watch(self, r, schema, body)  # gom ca luot lay tu cache, de chay lai khong bo sot
                if r["ok"]: return json.loads(r["text"]), r
                ran = r["stop"] in ENDLESS
        raise BadOutput(f"{self.name} {essay.essay_id} {role}: {r['err']} (stop={r['stop']})")

    def _live(self, b):
        try: r = self._send(b); self.fails = 0; return r
        except Exception as x:
            code = getattr(x, "status_code", None)
            with self.lock: self.fails += 1; many = self.fails >= (1 if self.watch else 5)
            # sai khoa, het tien, sai ten model, cham han muc dat tren trang nha cung cap: goi tiep cung vo ich. Ma loi khong biet truoc thi dung sau 5 lan hong lien tiep
            if code in (401, 402, 403, 404) or (code in (400, 429) and MONEY.search(str(x))) or many:
                self.dead = f"{self.name}: nha cung cap tu choi" + (f" {self.fails} lan lien tiep" if many else "") + f" (HTTP {code}). {self.hide(str(x))[:200]}"; raise BudgetStop(self.dead) from None
            raise

    def hide(self, t):  # thong bao loi co the nhac lai khoa
        k = os.environ.get(self.cfg["key"]) or ""; return re.sub(r"sk-[\w*-]+", "sk-***", t.replace(k, "***") if len(k) > 7 else t)

    def _send(self, b):
        c = self.cfg
        if c["provider"] == "anthropic":
            m = self.api.messages.create(model=c["model"], max_tokens=c.get("max_tokens", 4096), system=b["system_prompt"], messages=[{"role": "user", "content": b["user_prompt"]}],
                                         output_config={"format": {"type": "json_schema", "schema": b["json_schema"]}}, **c["extra"]); self.served = m.model
            return "".join(x.text for x in m.content if x.type == "text"), m.usage.input_tokens, m.usage.output_tokens, m.stop_reason, m.usage.model_dump(mode="json")
        kw = dict(c["extra"]); kw[c["max_param"]] = c.get("max_tokens", 4096)
        if b["temperature"] is not None: kw["temperature"] = b["temperature"]
        if c["seed"]: kw["seed"] = b["call_seed"]
        m = self.api.chat.completions.create(model=c["model"], messages=[{"role": "system", "content": b["system_prompt"]}, {"role": "user", "content": b["user_prompt"]}],
                                             response_format={"type": "json_schema", "json_schema": {"name": b["schema_name"], "strict": True, "schema": b["json_schema"]}}, **kw)
        u = m.usage; ch = m.choices[0]; self.served = m.model
        return ch.message.content or "", u.prompt_tokens, max(u.completion_tokens, (u.total_tokens or 0) - u.prompt_tokens), ch.finish_reason, u.model_dump(mode="json")

    def _mock(self, essay, b):
        base = random.Random(stable_seed(essay.essay_id)).choice([5, 6, 6, 6, 7]); r = random.Random(stable_seed(b["call_seed"], essay.essay_id))
        w = essay.text.split(" ")
        def quote():
            i = r.randrange(max(1, len(w) - 6)); q = " ".join(w[i:i + 5]); return q if r.random() > .08 else q + " zz"
        def gen(s, name=""):
            t = s["type"]
            if t == "object": return {k: gen(v, k) for k, v in s["properties"].items()}
            if t == "array": return [gen(s["items"], name) for _ in range(8 if name == "spans" else 1)]
            if t == "integer": return max(0, min(9, base + r.choice([-1, 0, 0, 1])))
            if t == "boolean": return r.random() < (.85 if name == "stance_clear" else .15)
            if name == "quote": return quote()
            if name == "prompt_part_id": return r.choice([p for p, _ in essay.parts])
            return r.choice(s["enum"]) if "enum" in s else "mock"
        out = json.dumps(gen(b["json_schema"]), ensure_ascii=False)
        return out, (len(b["system_prompt"]) + len(b["user_prompt"])) // 4, len(out) // 4, "mock", None
