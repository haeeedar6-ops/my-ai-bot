"""ryn_local.py — تشغيل النماذج المحلية (GGUF) لـ Ryn code.

الفكرة: نموذج واحد محمّل بالذاكرة بكل مرة (الرام محدودة). التشغيل عبر llama-server (من llama.cpp)
ويحكي HTTP محلي بصيغة OpenAI. نفس الطريقة على ويندوز وأندرويد: بس الملف التنفيذي بيختلف.
المسارات:  RYN_LLAMA_SERVER (مسار الملف التنفيذي)، RYN_MODELS_DIR (مجلد النماذج)، RYN_MODELS_JSON (سجل النماذج).
"""
import fnmatch
import json
import logging
import os
import shutil
import ctypes
import socket
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional

import requests

log = logging.getLogger("ryn.local")

HERE = os.path.dirname(os.path.abspath(__file__))


def registry_path() -> str:
    return os.environ.get("RYN_MODELS_JSON") or os.path.join(HERE, "ryn_models.json")


def load_registry(path: Optional[str] = None) -> Dict[str, Any]:
    p = path or registry_path()
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("local"), list):
            return d
    except Exception:
        log.warning("ryn_local: ما قدرت أقرأ سجل النماذج %s", p)
    return {"models_dir": "models", "local": []}


def save_registry(reg: Dict[str, Any], path: Optional[str] = None) -> None:
    p = path or registry_path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def data_dir() -> str:
    return os.environ.get("RYN_DATA_DIR") or os.path.join(os.path.expanduser("~"), ".ryn-code")


def is_android() -> bool:
    return bool(os.environ.get("ANDROID_ROOT") and os.environ.get("ANDROID_DATA")) or os.path.isdir("/storage/emulated/0")


def default_models_dir() -> str:
    """مكان ثابت على الجهاز (مو داخل المشروع): ويندوز C:\\Users\\اسمك\\RynModels، أندرويد /storage/emulated/0/RynModels."""
    if is_android() and os.path.isdir("/storage/emulated/0"):
        return "/storage/emulated/0/RynModels"
    return os.path.join(os.path.expanduser("~"), "RynModels")


def _user_models_dir() -> str:
    try:
        with open(os.path.join(data_dir(), "ryn_code_settings.json"), "r", encoding="utf-8") as f:
            return str(json.load(f).get("models_dir") or "").strip()
    except Exception:
        return ""


def models_dir(reg: Dict[str, Any]) -> str:
    """الأولوية: متغير RYN_MODELS_DIR، ثم المسار يلي حطيتو بالعدادات، ثم المسجّل بالسجل، ثم المكان الافتراضي على الجهاز."""
    d = os.environ.get("RYN_MODELS_DIR") or _user_models_dir() or str(reg.get("models_dir") or "").strip()
    if d:
        return d if os.path.isabs(d) else os.path.join(os.path.dirname(registry_path()), d)
    d = default_models_dir()
    try:
        if not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "README.txt"), "w", encoding="utf-8") as f:
                f.write("حط ملفات النماذج (.gguf) هون، وملف llama-server بنفس المجلد. Ryn code بيكتشفها لحالو.\n")
    except OSError:
        pass
    return d


def check_models_dir(path: str) -> str:
    """بيتأكد إنو المسار مطلق وبينفع نكتب فيه، وبيرجّعو. بيرمي ValueError إذا لأ."""
    p = os.path.expanduser(str(path or "").strip())
    if not p or not os.path.isabs(p):
        raise ValueError("اكتب المسار كامل (مثال: C:\\Users\\اسمك\\RynModels أو /storage/emulated/0/RynModels)")
    try:
        os.makedirs(p, exist_ok=True)
    except OSError:
        raise ValueError("ما قدرت أفتح هالمجلد، تأكد من المسار والصلاحيات")
    return p


def find_file(reg: Dict[str, Any], pattern: str) -> str:
    """بيرجّع مسار ملف الـ GGUF أو '' إذا مو موجود. الاسم بيقبل أنماط (*)."""
    d = models_dir(reg)
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return ""
    low = pattern.lower()
    for n in names:
        if n.lower().endswith(".gguf") and fnmatch.fnmatch(n.lower(), low):
            return os.path.join(d, n)
    return ""


LEVEL_KEYS = ("low", "medium", "high")


def levels() -> Dict[str, str]:
    """مستويات التفكير → id النموذج المحلي (من ryn_models.json)."""
    raw = load_registry().get("levels")
    raw = raw if isinstance(raw, dict) else {}
    return {k: str(raw.get(k) or "") for k in LEVEL_KEYS}


def clean_entry(e: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        mid = "".join(ch for ch in str(e.get("id", "")).strip() if ch.isalnum() or ch in "_-")[:40]
        file = str(e.get("file", "")).strip()
        if not mid or not file or "/" in file or "\\" in file or ".." in file:
            return None
        role = "code" if str(e.get("role", "chat")) == "code" else "chat"
        return {"id": mid, "label": str(e.get("label") or mid)[:60], "file": file, "role": role,
                "ctx": max(512, min(32768, int(e.get("ctx") or 4096))),
                "tier": max(1, min(3, int(e.get("tier") or 3)))}
    except (TypeError, ValueError):
        return None


def _slug(name: str) -> str:
    base = name[:-5] if name.lower().endswith(".gguf") else name
    return "".join(ch if ch.isalnum() else "_" for ch in base.lower()).strip("_")[:36] or "model"


def _auto_entry(fname: str, full: str) -> Dict[str, Any]:
    """نموذج مكتشف تلقائياً من المجلد: الدور والمستوى بيتخمّنوا من الاسم والحجم."""
    low = fname.lower()
    role = "code" if ("coder" in low or "code" in low) else "chat"
    try:
        gb = os.path.getsize(full) / 1024 ** 3
    except OSError:
        gb = 0.0
    tier = 2 if gb >= 3.5 else 3
    ctx = 4096 if gb >= 3.5 else 8192 if role == "code" else 4096
    return {"id": "auto_" + _slug(fname), "label": fname[:-5] if low.endswith(".gguf") else fname,
            "file": fname, "role": role, "ctx": ctx, "tier": tier, "path": full, "auto": True}


def local_models() -> List[Dict[str, Any]]:
    """كل النماذج: يلي بالسجل (مع الإعدادات) + أي ملف .gguf بمجلد models بينكتشف لحالو."""
    reg = load_registry()
    out: List[Dict[str, Any]] = []
    used = set()
    for raw in reg.get("local", []):
        e = clean_entry(raw)
        if e:
            e["path"] = find_file(reg, e["file"])
            if e["path"]:
                used.add(os.path.basename(e["path"]).lower())
            out.append(e)
    d = models_dir(reg)
    try:
        names = sorted(os.listdir(d))
    except OSError:
        names = []
    ids = {m["id"] for m in out}
    for n in names:
        if n.lower().endswith(".gguf") and n.lower() not in used:
            e = _auto_entry(n, os.path.join(d, n))
            if e["id"] not in ids:
                ids.add(e["id"])
                out.append(e)
    return out


def add_model(entry: Dict[str, Any]) -> Dict[str, Any]:
    e = clean_entry(entry)
    if not e:
        raise ValueError("بيانات النموذج ناقصة أو غلط")
    reg = load_registry()
    reg["local"] = [m for m in reg.get("local", []) if m.get("id") != e["id"]] + [e]
    save_registry(reg)
    return e


def remove_model(mid: str) -> None:
    reg = load_registry()
    reg["local"] = [m for m in reg.get("local", []) if m.get("id") != mid]
    save_registry(reg)


def server_binary() -> str:
    p = os.environ.get("RYN_LLAMA_SERVER", "")
    if p and os.path.isfile(p):
        return p
    dirs = [os.path.join(HERE, "bin"), models_dir(load_registry()), os.path.join(data_dir(), "bin"), HERE]
    for n in ("llama-server", "llama-server.exe"):
        for base in dirs:
            f = os.path.join(base, n)
            if os.path.isfile(f):
                return f
        f = shutil.which(n)
        if f:
            return f
    return ""


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port



# ---------- أفكار AirLLM بصيغة GGUF ----------
# (1) الطبقات بتنقرا من القرص عند الحاجة (mmap) فالنموذج الأكبر من الرام بيشتغل بس أبطأ.
# (2) تسخين الملف بالخلفية (prefetch) لتقليل زمن أول رد.  (3) تفريغ النموذج وقت الخمول.
# (4) قياس السرعة (profiling) ومعرفة وضع التشغيل قبل التحميل.

def mem_info() -> Dict[str, int]:
    """الرام الكلية والمتاحة بالبايت (لينكس/أندرويد من /proc/meminfo، وويندوز من kernel32)."""
    try:
        if os.name == "nt":
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MS()
            ms.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))   # type: ignore[attr-defined]
            return {"total": int(ms.ullTotalPhys), "avail": int(ms.ullAvailPhys)}
        vals: Dict[str, int] = {}
        with open("/proc/meminfo", "r") as f:
            for line in f:
                k, _, v = line.partition(":")
                if k in ("MemTotal", "MemAvailable"):
                    vals[k] = int(v.split()[0]) * 1024
        return {"total": vals.get("MemTotal", 0), "avail": vals.get("MemAvailable", 0)}
    except Exception:
        return {"total": 0, "avail": 0}


def plan_load(model: Dict[str, Any], mem: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    """وضع التشغيل المتوقع: ram (كله بالرام) أو stream (بيتقرا من القرص حسب الحاجة، أبطأ)."""
    mem = mem or mem_info()
    path = model.get("path") or ""
    size = os.path.getsize(path) if path and os.path.isfile(path) else 0
    ctx = int(model.get("ctx") or 4096)
    kv = ctx * 160 * 1024            # تقدير متحفّظ لذاكرة السياق (KV cache) بحجم 7B تقريباً
    need = int(size * 1.08) + kv
    avail = int(mem.get("avail") or 0)
    if not size or not avail:
        return {"mode": "unknown", "size": size, "need": need, "avail": avail, "ctx": ctx}
    if need <= avail * 0.85:
        return {"mode": "ram", "size": size, "need": need, "avail": avail, "ctx": ctx}
    # ما بتكفي: بنصغّر السياق ليخفّ الحمل، والباقي بيتقرا من القرص (mmap)
    ctx2 = max(1024, min(ctx, 2048))
    return {"mode": "stream", "size": size, "need": need, "avail": avail, "ctx": ctx2}


def prewarm(path: str, budget_bytes: int, chunk: int = 8 * 1024 * 1024) -> threading.Thread:
    """بيقرا الملف بالتسلسل بالخلفية ليدخل بكاش النظام (قبل ما يطلب المستخدم). بيوقف عند الميزانية."""
    def run():
        done = 0
        try:
            with open(path, "rb", buffering=0) as f:
                while done < budget_bytes:
                    b = f.read(min(chunk, budget_bytes - done))
                    if not b:
                        break
                    done += len(b)
        except OSError:
            pass
    t = threading.Thread(target=run, name="ryn-prewarm", daemon=True)
    t.start()
    return t


# لكل نموذج طبعو: SmolLM سريع، Qwen سريع بالبرمجة، DeepSeek بياخد وقتو. (حروف التاريخ تقريبية)
PROFILES = {
    "smollm2_17b": {"ctx": 2048, "max_tokens": 320, "history_chars": 1500, "timeout": 240, "temperature": 0.4,
                    "system": "You are Ryn. Answer directly and very briefly, in the user's language."},
    "qwen_coder_15b": {"ctx": 4096, "max_tokens": 900, "history_chars": 3500, "timeout": 600, "temperature": 0.2,
                       "system": "You are Ryn, a coding assistant. When asked for code, reply with complete working code. "
                                 "Otherwise reply naturally in one or two sentences."},
    "deepseek_coder_67b": {"ctx": 4096, "max_tokens": 2048, "history_chars": 5000, "timeout": 2400, "temperature": 0.1,
                           "system": "You are Ryn, an expert programmer. Plan carefully, handle edge cases, "
                                     "and give complete, correct, working code with a short explanation."},
}


def profile(model: Dict[str, Any]) -> Dict[str, Any]:
    base = {"ctx": int(model.get("ctx") or 4096), "max_tokens": 1024, "history_chars": 4000, "timeout": 600,
            "temperature": 0.2, "system": "You are Ryn, a helpful assistant. Be concise."}
    base.update(PROFILES.get(model.get("id", ""), {}))
    return base


def trim_messages(messages: List[Dict[str, str]], limit: int) -> List[Dict[str, str]]:
    """آخر رسالة دايماً بتضل كاملة، والأقدم بتنضاف طالما في مجال."""
    kept: List[Dict[str, str]] = []
    used = 0
    for m in reversed(messages):
        used += len(m["content"])
        if kept and used > limit:
            break
        kept.append(m)
    return kept[::-1]


def default_threads() -> int:
    """النوى السريعة بس: النوى البطيئة بالجوال بتبطّئ التوليد."""
    n = os.cpu_count() or 4
    if os.name == "nt":
        return max(2, n // 2)
    freqs = []
    for i in range(n):
        try:
            with open("/sys/devices/system/cpu/cpu%d/cpufreq/cpuinfo_max_freq" % i, encoding="ascii") as f:
                freqs.append(int(f.read()))
        except (OSError, ValueError):
            pass
    if freqs:
        return max(2, sum(1 for f in freqs if f >= 0.8 * max(freqs)))
    return max(2, n - 1)


class LocalRuntime:
    """نموذج واحد محمّل بكل مرة؛ بيتبدّل لما يتغيّر الطلب."""

    def __init__(self):
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen] = None
        self._port = 0
        self._loaded = ""
        self._last_used = 0.0
        self._busy = 0
        self._plan: Dict[str, Any] = {}
        self.stats: Dict[str, Dict[str, Any]] = {}     # لكل نموذج: load_s, tps, mode
        self._reaper: Optional[threading.Thread] = None

    def _idle_limit(self) -> float:
        try:
            return float(os.environ.get("RYN_LOCAL_IDLE_SECONDS", "300"))
        except ValueError:
            return 300.0

    def _reap_loop(self) -> None:
        while True:
            time.sleep(15)
            with self._lock:
                if not self._alive():
                    self._reaper = None
                    return
                lim = self._idle_limit()
                if lim > 0 and not self._busy and time.time() - self._last_used > lim:
                    log.info("ryn_local: تفريغ %s بسبب الخمول", self._loaded)
                    self.stop()
                    self._reaper = None
                    return

    @property
    def loaded(self) -> str:
        return self._loaded if self._alive() else ""

    def _alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        with self._lock:
            if self._proc is not None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=8)
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
            self._proc, self._loaded, self._port = None, "", 0

    def ensure(self, model: Dict[str, Any], wait: float = 240.0) -> int:
        with self._lock:
            if self._alive() and self._loaded == model["id"]:
                return self._port
            self.stop()
            exe = server_binary()
            if not exe:
                raise RuntimeError("llama-server مو موجود (RYN_LLAMA_SERVER)")
            if not model.get("path"):
                raise RuntimeError("ملف النموذج مو موجود: " + model["file"])
            port = _free_port()
            threads = int(os.environ.get("RYN_LOCAL_THREADS") or default_threads())
            plan = plan_load(dict(model, ctx=profile(model)["ctx"]))
            self._plan = plan
            if plan["mode"] == "stream":
                log.warning("ryn_local: %s أكبر من الرام المتاحة؛ تشغيل بوضع التدفّق من القرص (بطيء)", model["id"])
            t_start = time.time()
            cmd = [exe, "-m", model["path"], "-c", str(plan.get("ctx") or profile(model)["ctx"]), "--host", "127.0.0.1",
                   "--port", str(port), "-t", str(threads), "-np", "1"]
            # رسائل llama-server بتنحفظ بمجلد النماذج لنعرف سبب أي فشل
            try:
                out: Any = open(os.path.join(models_dir(load_registry()), "llama-log.txt"), "wb")
            except OSError:
                out = subprocess.DEVNULL
            kw: Dict[str, Any] = {"stdout": out, "stderr": subprocess.STDOUT}
            if os.name == "nt":
                kw["creationflags"] = 0x08000000   # بدون نافذة كونسول
            try:
                self._proc = subprocess.Popen(cmd, **kw)
            except OSError as e:
                if out is not subprocess.DEVNULL:
                    out.write(("launch failed: %s" % e).encode("utf-8"))
                raise
            finally:
                if out is not subprocess.DEVNULL:
                    out.close()
            self._port, self._loaded = port, model["id"]
            t0 = time.time()
            while time.time() - t0 < wait:
                if not self._alive():
                    self._loaded = ""
                    raise RuntimeError("llama-server وقف أثناء التحميل (غالباً الرام ما بتكفي)")
                try:
                    if requests.get("http://127.0.0.1:%d/health" % port, timeout=2).status_code == 200:
                        st = self.stats.setdefault(model["id"], {})
                        st["load_s"] = round(time.time() - t_start, 1)
                        st["mode"] = plan["mode"]
                        self._last_used = time.time()
                        if self._reaper is None:
                            self._reaper = threading.Thread(target=self._reap_loop, name="ryn-reaper", daemon=True)
                            self._reaper.start()
                        return port
                except requests.RequestException:
                    pass
                time.sleep(1.0)
            self.stop()
            raise RuntimeError("انتهى وقت تحميل النموذج")

    def chat(self, model: Dict[str, Any], messages: List[Dict[str, str]], max_tokens: int = 0) -> str:
        """messages بدون رسالة النظام؛ تعليمات كل نموذج من PROFILES."""
        pr = profile(model)
        with self._lock:
            self._busy += 1
        try:
            port = self.ensure(model, wait=float(pr["timeout"]))
            ctx = int(self._plan.get("ctx") or pr["ctx"])
            limit = max_tokens or min(pr["max_tokens"], ctx // 2)
            body = [{"role": "system", "content": pr["system"]}] + trim_messages(messages, pr["history_chars"])
            r = requests.post("http://127.0.0.1:%d/v1/chat/completions" % port, timeout=pr["timeout"],
                              json={"messages": body, "max_tokens": limit, "temperature": pr["temperature"]})
        finally:
            with self._lock:
                self._busy -= 1
                self._last_used = time.time()
        if r.status_code != 200:
            raise RuntimeError("النموذج المحلي رجّع %s" % r.status_code)
        data = r.json()
        self._last_used = time.time()
        try:
            tps = float((data.get("timings") or {}).get("predicted_per_second") or 0)
            if tps > 0:
                self.stats.setdefault(model["id"], {})["tps"] = round(tps, 2)
        except (TypeError, ValueError):
            pass
        return (data["choices"][0]["message"]["content"] or "").strip()


RUNTIME = LocalRuntime()
