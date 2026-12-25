"""ryn_code.py — وضع Ryn code (نماذج محلية على الجهاز + Gemini للبحث).

النماذج المحلية (GGUF) مسجّلة بملف ryn_models.json وبتشتغل عبر ryn_local.py بدون إنترنت.
Gemini بيتدخّل تلقائياً بحالتين: (1) الطلب بدو إنترنت (بحث/رابط/يوتيوب/ملف/صورة/كبير)، (2) النموذج المحلي فشل.
الاختيار من الزر العائم: تلقائي أو نموذج محدّد. المفاتيح بتنحط من "عدادات" وبتنخزّن بملف ryn_code_settings.json.
"""
import json
import logging
import os
import re

import requests
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import ryn_local

log = logging.getLogger("ryn.code")

# Gemini المجاني فقط (للبحث وللحالات يلي المحلي ما بيكفي). (المفتاح، الاسم، المرجع، الحد اليومي التقديري، المستوى)
GEMINI_MODELS: Tuple[Tuple[str, str, str, int, int], ...] = (
    ("gemini_38_flash", "Gemini 3.8 Flash", "gemini-3.8-flash", 100, 2),
    ("gemini_4_hydrogen", "Gemini 4 Hydrogen", "gemini-4-hydrogen", 100, 1),
)
# نماذج برمجة قوية بمفاتيح مجانية: (المعرّف، الاسم، المزوّد، النموذج، اسم المفتاح، الرابط، المستوى، أقصى حجم بالحروف)
_NV = "https://integrate.api.nvidia.com/v1"
_OR = "https://openrouter.ai/api/v1"
_MI = "https://api.mistral.ai/v1"
CLOUD_MODELS = (
    ("nv_kimi", "Kimi K3.1 Pro", "NVIDIA", "moonshotai/kimi-k3.1-pro", "NVIDIA_API_KEY", _NV, 1, 300_000),
    ("nv_glm", "GLM 5.3 Flash", "NVIDIA", "z-ai/glm-5.3-flash", "NVIDIA_API_KEY", _NV, 1, 300_000),
    ("nv_deepseek", "DeepSeek V4.1 Flash", "NVIDIA", "deepseek-ai/deepseek-v4.1-flash", "NVIDIA_API_KEY", _NV, 1, 300_000),
    ("nv_minimax", "MiniMax M3.1 Flash", "NVIDIA", "minimaxai/minimax-m3.1-flash", "NVIDIA_API_KEY", _NV, 2, 200_000),
    ("or_glm", "GLM 5.3 (OpenRouter)", "OpenRouter", "?glm-5.3", "OPENROUTER_API_KEY", _OR, 1, 300_000),
    ("or_nemotron", "Nemotron 3 Ultra 550B", "OpenRouter", "nvidia/nemotron-3-ultra-550b-a55b:free", "OPENROUTER_API_KEY", _OR, 1, 300_000),
    ("sn_deepseek", "DeepSeek V3.1", "SambaNova", "DeepSeek-V3.1", "SAMBANOVA_API_KEY", "https://api.sambanova.ai/v1", 1, 100_000),
    ("mi_medium", "Mistral Medium 3.5", "Mistral", "mistral-medium-3-5", "MISTRAL_API_KEY", _MI, 1, 300_000),
    ("mi_codestral", "Codestral 2508", "Mistral", "codestral-2508", "MISTRAL_API_KEY", _MI, 2, 300_000),
    ("groq_qwen", "Qwen 3.8 27B", "Groq", "qwen/qwen3.8-27b", "GROQ_API_KEY", "https://api.groq.com/openai/v1", 2, 20_000),
    ("co_plus", "Command A+", "Cohere", "command-a-plus-05-2026", "COHERE_API_KEY", "https://api.cohere.com/compatibility/v1", 2, 200_000),
    ("zai_glm", "GLM 4.7 Flash", "Z AI", "glm-4.7-flash", "ZAI_API_KEY", "https://api.z.ai/api/paas/v4", 2, 100_000),
    ("groq_oss", "GPT-OSS 120B", "Groq", "openai/gpt-oss-120b", "GROQ_API_KEY", "https://api.groq.com/openai/v1", 2, 20_000),
    ("or_free", "OpenRouter المجاني", "OpenRouter", "openrouter/free", "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1", 2, 100_000),
)
_CLOUD = {m[0]: m for m in CLOUD_MODELS}
# ترتيب نماذج البرمجة حسب مستوى التفكير
LEVEL_ORDER = {
    "low": ("groq_oss", "groq_qwen", "mi_codestral", "zai_glm", "nv_glm", "sn_deepseek", "or_free", "mi_medium",
            "nv_deepseek", "nv_minimax", "co_plus", "or_glm", "or_nemotron", "nv_kimi"),
    "medium": ("sn_deepseek", "mi_medium", "nv_deepseek", "or_glm", "groq_oss", "nv_glm", "mi_codestral", "groq_qwen",
               "or_nemotron", "nv_minimax", "co_plus", "nv_kimi", "zai_glm", "or_free"),
    "high": ("nv_kimi", "or_glm", "or_nemotron", "nv_deepseek", "sn_deepseek", "mi_medium", "nv_glm", "groq_oss",
             "co_plus", "nv_minimax", "mi_codestral", "groq_qwen", "zai_glm", "or_free"),
}


def keys_for(name: str) -> List[str]:
    """كل المفاتيح يلي اسمها NAME أو NAME_2 أو NAME_أي_شي (بدون تكرار)."""
    out: List[str] = []
    for k in sorted(os.environ, key=lambda x: (x != name, x)):
        v = os.environ.get(k, "").strip()
        if (k == name or k.startswith(name + "_")) and v and v not in out:
            out.append(v)
    return out


PAID_ONLY = {"gemini_4_carbon", "gemini_4_argon", "gemini_4_neon"}

# مستويات التفكير بـ Ryn code (بدل اختيار النموذج): المفتاح، الاسم
LEVELS: Tuple[Tuple[str, str], ...] = (("low", "منخفض"), ("medium", "متوسط"), ("high", "قوي"))
DEFAULT_LEVEL = "medium"

DEFAULT_CAPACITY_CHARS = 100_000
GEMINI_CAPACITY_CHARS = 2_000_000
BASE_SYSTEM_CHARS = 4_000

STATE_LABELS = {
    "ok": "شغّال", "limit": "خلص الحد", "cooldown": "مضغوط مؤقتاً", "auth": "المفتاح مرفوض",
    "missing": "غير متاح حالياً", "error": "تعطّل مؤقتاً", "nofile": "ملف النموذج مو موجود",
    "nobin": "llama-server مو موجود",
}

_LIMIT_DAY_HINTS = ("per day", "perday", "daily", "requests per day", "quota", "resource_exhausted", "exhausted")

# كلمات بتدل إنو الطلب بدو إنترنت (بحث/أخبار/روابط) → Gemini
_WEB_HINTS = re.compile(
    r"(https?://|www\.|youtube\.com|youtu\.be|ابحث|بحث عن|دور على|على الانترنت|على الإنترنت|من الانترنت|من الإنترنت|"
    r"آخر إصدار|اخر اصدار|آخر نسخة|اخر نسخة|أخبار|اخبار|سعر|الطقس|اليوم|حالياً|حاليا|"
    r"\bsearch\b|\bgoogle\b|\blatest\b|\bnews\b|\bcurrent\b|\bnewest\b|\bdocs for\b)", re.I)
_CODE_HINTS = re.compile(
    r"(```|def |class |function|import |#include|SELECT |=>|\bbug\b|error|exception|traceback|كود|برمج|سكربت|"
    r"دالة|ثغرة|اختبار|تصليح|صلّح|صلح|اكتب لي|html|css|python|javascript|java\b|kotlin|c\+\+)", re.I)


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _next_midnight(now: float) -> float:
    t = time.gmtime(now)
    return now + (86400 - (t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec))


def classify_error(e: BaseException) -> Tuple[str, bool]:
    """(نوع الفشل، هل الحد يومي). الأنواع: limit / auth / missing / error."""
    code = getattr(e, "code", None)
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = None
    msg = str(e).lower()
    if code in (401, 403) or "api key not valid" in msg or "invalid api key" in msg:
        return "auth", False
    if code == 429 or "429" in msg or "rate limit" in msg or "resource_exhausted" in msg or "quota" in msg:
        daily = any(h in msg for h in _LIMIT_DAY_HINTS) and not any(h in msg for h in ("per minute", "perminute"))
        return "limit", daily
    if code == 404 or "not found" in msg or "no endpoints" in msg or "does not exist" in msg or "not_found" in msg:
        return "missing", False
    return "error", False


def last_user_text(contents) -> str:
    try:
        for ct in reversed(list(contents)):
            if getattr(ct, "role", "user") == "user":
                t = " ".join(getattr(p, "text", "") or "" for p in ct.parts).strip()
                if t:
                    return t
    except Exception:
        pass
    return ""


def wants_web(text: str) -> bool:
    return bool(_WEB_HINTS.search(text or ""))


def looks_like_code(text: str) -> bool:
    return bool(_CODE_HINTS.search(text or ""))


class RynCode:
    """الحالة (الاختيار + عدّادات Gemini + الحظر) محفوظة بملفين بمجلد البيانات."""

    def __init__(self, bot, storage_path: Optional[str] = None, clock=time.time, settings_path: Optional[str] = None):
        self.b = bot
        self._clock = clock
        base = os.environ.get("RYN_DATA_DIR") or os.path.join(os.path.expanduser("~"), ".ryn-code")
        try:
            os.makedirs(base, exist_ok=True)
        except OSError:
            pass
        self.path = storage_path or os.path.join(base, "ryn_code_state.json")
        self.settings_path = settings_path or os.path.join(base, "ryn_code_settings.json")
        self._lock = threading.RLock()
        self._state: Dict[str, Any] = {"day": _today(), "last": "", "last_ts": 0.0, "models": {}}
        self._settings: Dict[str, Any] = {"mode": "auto", "selected": "", "gemini_api_key": ""}
        self._gclient = None
        self._gclient_key = ""
        self.last_key = ""
        self._load()
        self._ensure_level()

    # ---------- التخزين ----------
    def _load(self) -> None:
        for path, target in ((self.path, self._state), (self.settings_path, self._settings)):
            try:
                if os.path.isfile(path):
                    with open(path, "r", encoding="utf-8") as f:
                        d = json.load(f)
                    if isinstance(d, dict):
                        target.update(d)
            except Exception:
                log.warning("ryn_code: ما قدرت أقرأ %s، بدأت من الصفر", path)
        if not isinstance(self._state.get("models"), dict):
            self._state["models"] = {}
        self._roll_day()

    def _write(self, path: str, data: Dict[str, Any]) -> None:
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, path)
        except Exception:
            pass

    def _save(self) -> None:
        self._write(self.path, self._state)

    def _roll_day(self) -> None:
        today = _today()
        if self._state.get("day") != today:
            self._state = {"day": today, "last": self._state.get("last", ""),
                           "last_ts": self._state.get("last_ts", 0.0), "models": {}}
            self._save()

    def _m(self, key: str) -> Dict[str, Any]:
        return self._state["models"].setdefault(key, {"used": 0, "tokens": 0, "until": 0.0, "reason": "", "fail": 0})

    # ---------- مستوى التفكير ----------
    def level(self) -> str:
        lv = str(self._settings.get("level") or DEFAULT_LEVEL)
        return lv if lv in dict(LEVELS) else DEFAULT_LEVEL

    def _ensure_level(self) -> None:
        """أول تشغيل: المستوى المتوسط، والنموذج المحلي يلي بيقابلو."""
        with self._lock:
            lv = self.level()
            mid = ryn_local.levels().get(lv, "")
            if mid and self._cand(mid) and (self._settings.get("selected") != mid or self._settings.get("mode") != "manual"):
                self._settings.update({"level": lv, "selected": mid, "mode": "manual"})
                self._write(self.settings_path, self._settings)

    def set_level(self, level: str) -> bool:
        if level not in dict(LEVELS):
            return False
        with self._lock:
            self._settings["level"] = level
            self._write(self.settings_path, self._settings)
        self._ensure_level()
        return True

    # ---------- الإعدادات (عدادات) ----------
    def get_settings(self) -> Dict[str, Any]:
        k = self._gemini_key()
        masked = ("…" + k[-4:]) if len(k) > 8 else ("•" * len(k))
        return {"mode": self._settings.get("mode", "auto"), "selected": self._settings.get("selected", ""),
                "gemini_key_set": bool(k), "gemini_key_masked": masked,
                "gemini_key_source": "settings" if self._settings.get("gemini_api_key") else ("env" if k else ""),
                "models_dir": ryn_local.models_dir(ryn_local.load_registry()),
                "llama_server": ryn_local.server_binary()}

    def update_settings(self, mode: Optional[str] = None, selected: Optional[str] = None,
                        gemini_api_key: Optional[str] = None, models_dir: Optional[str] = None) -> None:
        with self._lock:
            if models_dir is not None:
                self._settings["models_dir"] = ryn_local.check_models_dir(models_dir) if str(models_dir).strip() else ""
            if mode in ("auto", "manual"):
                self._settings["mode"] = mode
            if selected is not None:
                ids = {c[0] for c in self._candidates()}
                self._settings["selected"] = selected if selected in ids else ""
                if self._settings["selected"] and mode != "auto":
                    try:
                        self.prewarm(self._settings["selected"])
                    except Exception:
                        pass
            if gemini_api_key is not None:
                self._settings["gemini_api_key"] = str(gemini_api_key).strip()[:200]
                self._gclient, self._gclient_key = None, ""
                self._apply_key_to_bot(self._settings["gemini_api_key"])
            self._write(self.settings_path, self._settings)

    def _apply_key_to_bot(self, key: str) -> None:
        """بالتطبيق (RYN_APP_MODE) المفتاح بيجي من العدادات، فبنركّبو على عميل Gemini الرئيسي كمان بدون إعادة تشغيل."""
        if os.environ.get("RYN_APP_MODE") != "1" or not key:
            return
        try:
            from google import genai
            os.environ["GEMINI_API_KEY"] = key
            self.b.GEMINI_API_KEY = key
            self.b.client = genai.Client(api_key=key)
        except Exception:
            log.warning("ryn_code: ما قدرت أركّب مفتاح Gemini على العميل الرئيسي")

    def _gemini_key(self) -> str:
        k = str(self._settings.get("gemini_api_key") or "").strip()
        if k:
            return k
        for n in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            v = os.environ.get(n, "").strip()
            if v:
                return v
        return ""

    def _client(self):
        """عميل Gemini: بمفتاح العدادات إذا موجود، وإلا عميل bot.py."""
        key = str(self._settings.get("gemini_api_key") or "").strip()
        if key:
            if self._gclient is None or self._gclient_key != key:
                from google import genai
                self._gclient, self._gclient_key = genai.Client(api_key=key), key
            return self._gclient
        return getattr(self.b, "client", None)

    # ---------- المرشّحين ----------
    def _candidates(self) -> List[tuple]:
        """(المفتاح، الاسم، المزوّد، النوع، المرجع/الملف، الحد، المستوى، الدور). المحلي أول وبعدو Gemini."""
        out: List[tuple] = []
        for m in (ryn_local.local_models() if os.environ.get("RYN_LOCAL") == "1" else []):
            out.append((m["id"], m["label"], "محلي", "local", m["file"], 0, m["tier"], m["role"]))
        for key, label, ref, lim, tier in GEMINI_MODELS:
            out.append((key, label, "Google Gemini", "gemini", ref, lim, tier, "any"))
        for key, label, prov, ref, _env, _url, tier, _cap in CLOUD_MODELS:
            out.append((key, label, prov, "cloud", ref, 0, tier, "code"))
        return out

    def _cand(self, key: str) -> Optional[tuple]:
        for c in self._candidates():
            if c[0] == key:
                return c
        return None

    def _local_info(self, key: str) -> Optional[Dict[str, Any]]:
        for m in ryn_local.local_models():
            if m["id"] == key:
                return m
        return None

    def local_problem(self, c) -> str:
        if c[3] != "local":
            return ""
        info = self._local_info(c[0])
        if not info or not info.get("path"):
            return "nofile"
        if not ryn_local.server_binary():
            return "nobin"
        return ""

    def has_key(self, c) -> bool:
        if c[3] == "local":
            return not self.local_problem(c)
        if c[3] == "cloud":
            return bool(keys_for(_CLOUD[c[0]][4]))
        try:
            if c[0] in PAID_ONLY and os.environ.get("RYN_CODE_GEMINI_PAID", "0") != "1":
                return False
            return self._client() is not None
        except Exception:
            return False

    def limit_of(self, c) -> int:
        if c[3] in ("local", "cloud"):
            return 0
        try:
            return max(1, int(os.environ.get("RYN_CODE_LIMIT_" + c[0].upper(), c[5])))
        except ValueError:
            return c[5]

    def capacity_of(self, c) -> int:
        raw = os.environ.get("RYN_CODE_CAPACITY_" + c[0].upper())
        if raw:
            try:
                return max(1000, int(raw))
            except ValueError:
                pass
        if c[3] == "gemini":
            return GEMINI_CAPACITY_CHARS
        if c[3] == "cloud":
            return _CLOUD[c[0]][7]
        info = self._local_info(c[0])
        return max(1000, int((info or {}).get("ctx", 4096)) * 3 - 1500)   # تقدير: ~3 حروف/توكن مع هامش للرد

    def _blocked(self, c, now: float) -> str:
        m = self._m(c[0])
        if m.get("until", 0) > now:
            return m.get("reason") or "error"
        lim = self.limit_of(c)
        if lim and m.get("used", 0) >= lim:
            return "limit"
        return ""

    def chain(self, text_only: bool = True) -> List[tuple]:
        return [c for c in self._candidates() if (text_only or c[3] == "gemini") and self.has_key(c)]

    def usable_chain(self, text_only: bool = True, max_tier: int = 3, exclude=(), need_chars: int = 0) -> List[tuple]:
        with self._lock:
            self._roll_day()
            now = self._clock()
            return [c for c in self.chain(text_only)
                    if c[6] <= max_tier and c[0] not in exclude and not self._blocked(c, now)
                    and (not need_chars or self.capacity_of(c) >= need_chars)]

    # ---------- الاستدعاء ----------
    @staticmethod
    def _to_messages(contents, system: str) -> List[Dict[str, str]]:
        msgs = [{"role": "system", "content": system}]
        for ct in contents:
            text = " ".join(getattr(p, "text", "") or "" for p in ct.parts).strip()
            if text:
                msgs.append({"role": "assistant" if getattr(ct, "role", "user") == "model" else "user", "content": text})
        return msgs

    def _system(self, system_extra: str, local: bool) -> str:
        base = getattr(self.b, "CODE_SYSTEM_PROMPT", "") or ""
        if not base:
            try:
                base = self.b.get_system_prompt()
            except Exception:
                base = ""
        return base + ((("\n\n" + system_extra) if system_extra else ""))

    def _call_local(self, c, contents, system_extra: str) -> str:
        info = self._local_info(c[0])
        if not info:
            raise RuntimeError("النموذج مو بالسجل")
        # بدون تعليمات الموقع الطويلة: كانت تاخد دقايق قراءة على الجوال
        return ryn_local.RUNTIME.chat(info, self._to_messages(contents, "")[1:],
                                      max_tokens=int(os.environ.get("RYN_LOCAL_MAX_TOKENS", "0")))

    def _call_gemini(self, model: str, contents, system_extra: str = "", search: bool = False) -> str:
        from google.genai import types
        client = self._client()
        if client is None:
            raise RuntimeError("ما في مفتاح Gemini")
        system = self._system(system_extra, False)
        cfg_kw: Dict[str, Any] = {"system_instruction": system}
        if search:
            cfg_kw["tools"] = [types.Tool(google_search=types.GoogleSearch())]
        resp = client.models.generate_content(model=model, contents=contents,
                                              config=types.GenerateContentConfig(**cfg_kw))
        txt = getattr(resp, "text", None)
        if txt:
            return txt
        raise self.b.ProviderError(502, model + ": رد فاضي")

    def _call_cloud(self, c, contents, system_extra: str) -> str:
        _, label, _, model, env, url, _, _ = _CLOUD[c[0]]
        body = {"model": model, "temperature": 0.2, "max_tokens": 8192 if env != "GROQ_API_KEY" else 4096,
                "messages": self._to_messages(contents, self._system(system_extra, False))}
        if model.startswith("?"):      # المعرّف الدقيق من كتالوج OpenRouter المجاني
            found = [m for m in self.b.free_chat_models() if model[1:] in m and "flash" not in m]
            if not found:
                raise self.b.ProviderError(404, label + ": not found")
            body["model"] = found[0]
        error = self.b.ProviderError(401, label + ": ما في مفتاح")
        for key in keys_for(env):          # إذا مفتاح خلص أو انرفض بنجرّب يلي بعدو
            r = requests.post(url + "/chat/completions", json=body, timeout=240,
                              headers={"Authorization": "Bearer " + key})
            if r.status_code == 200:
                text = r.json()["choices"][0]["message"].get("content") or ""
                return re.sub(r"(?s)<think>.*?</think>", "", text).strip()
            error = self.b.ProviderError(r.status_code, "%s: %s" % (label, r.text[:200]))
            if r.status_code not in (401, 403, 429):
                break
        raise error

    def _call(self, c, contents, system_extra: str = "", search: bool = False) -> str:
        if c[3] == "cloud":
            return self._call_cloud(c, contents, system_extra)
        if c[3] == "local":
            return self._call_local(c, contents, system_extra)
        return self._call_gemini(c[4], contents, system_extra, search)

    # ---------- تسجيل النتائج ----------
    def _mark_success(self, c, tokens: int) -> None:
        with self._lock:
            self._roll_day()
            m = self._m(c[0])
            m["used"] = int(m.get("used", 0)) + 1
            m["tokens"] = int(m.get("tokens", 0)) + max(0, int(tokens))
            m["until"], m["reason"], m["fail"] = 0.0, "", 0
            self._state["last"], self._state["last_ts"] = c[0], self._clock()
            self._save()

    def _mark_failure(self, c, e: BaseException) -> str:
        kind, daily = classify_error(e)
        now = self._clock()
        with self._lock:
            self._roll_day()
            m = self._m(c[0])
            m["fail"] = int(m.get("fail", 0)) + 1
            if c[3] == "local":
                m["until"], m["reason"] = now + min(300, 30 * m["fail"]), "error"
            elif kind == "limit":
                if daily:
                    m["until"], m["reason"] = _next_midnight(now), "limit"
                    m["used"] = max(int(m.get("used", 0)), self.limit_of(c))
                else:
                    m["until"], m["reason"] = now + 90, "cooldown"
            elif kind == "auth" and c[3] == "cloud":
                m["until"], m["reason"] = now + 600, "auth"
            elif kind == "auth":
                for g in GEMINI_MODELS:
                    o = self._m(g[0])
                    o["until"], o["reason"] = now + 3600, "auth"
            elif kind == "missing":
                m["until"], m["reason"] = now + 1800, "missing"
            else:
                m["until"], m["reason"] = now + min(900, 120 * m["fail"]), "error"
            self._save()
        return m["reason"] if m.get("until", 0) > now else ("limit" if kind == "limit" else m["reason"])

    # ---------- اختيار الترتيب ----------
    def _plan_base(self, usable: List[tuple], text: str, text_only: bool, need_chars: int) -> Tuple[List[tuple], bool]:
        """بيرجّع (الترتيب النهائي، هل الطلب بدو بحث). المحلي أول، Gemini للحاجة أو كاحتياط."""
        local = [c for c in usable if c[3] == "local"]
        gem = [c for c in usable if c[3] == "gemini"]
        web = wants_web(text)
        sel = self._settings.get("selected", "")
        manual = self._settings.get("mode") == "manual" and sel
        sel_c = next((c for c in usable if c[0] == sel), None) if manual else None
        if manual and sel_c is not None and sel_c[3] == "local":
            local = [sel_c] + [c for c in local if c is not sel_c]
        elif manual and sel_c is not None and sel_c[3] == "gemini":
            gem = [sel_c] + [c for c in gem if c is not sel_c]
            return gem + local, web
        else:
            want = "code" if looks_like_code(text) else "chat"
            local.sort(key=lambda c: (0 if c[7] == want else 1, c[6]))
        # النماذج المحلية الصغيرة عربيها ضعيف: الكلام العادي بالعربي لـ Gemini، والمحلي للكود أو بلا إنترنت
        arabic_talk = bool(re.search("[\u0600-\u06FF]", text)) and not looks_like_code(text)
        if web or not text_only or arabic_talk:
            return gem + local, web   # بحث/ملفات/صور: Gemini أول، والمحلي احتياط
        return local + gem, web

    def plan(self, usable: List[tuple], text: str, text_only: bool, need_chars: int) -> Tuple[List[tuple], bool]:
        """طلبات البرمجة: النماذج القوية أول. غيرها: Gemini/المحلي أول والقوية احتياط."""
        rank = LEVEL_ORDER[self.level()]
        cloud = sorted((c for c in usable if c[3] == "cloud"), key=lambda c: rank.index(c[0]))
        order, web = self._plan_base([c for c in usable if c[3] != "cloud"], text, text_only, need_chars)
        if looks_like_code(text) and not web and text_only:
            return cloud + order, web
        return order + cloud, web

    def local_first(self, text: str, text_only: bool = True) -> bool:
        """هل أول نموذج رح ينجرّب محلي؟ (ساعتها جواب واحد بدون مراجعات)"""
        order, _ = self.plan(self.usable_chain(text_only), text, text_only, 0)
        return bool(order) and order[0][3] == "local"

    # ---------- التشغيل ----------
    def ask(self, contents, deep: bool = True, progress=None, text_only: bool = True,
            system_extra: str = "", max_tier: int = 3, exclude=()) -> Tuple[str, str]:
        """بيجرّب بالترتيب لحد ما واحد يجاوب. بيرجّع (الجواب، اسم الموديل يلي جاوب)."""
        started = self._clock()
        try:
            budget = float(os.environ.get("RYN_CODE_MAX_SECONDS", "300"))
        except ValueError:
            budget = 300.0
        prompt_len = 0
        try:
            for ct in contents:
                prompt_len += sum(len(getattr(p, "text", "") or "") for p in ct.parts)
        except Exception:
            pass
        text = last_user_text(contents)
        need_chars = prompt_len + len(system_extra) + BASE_SYSTEM_CHARS
        every = self.usable_chain(text_only, max_tier, exclude)
        usable = self.usable_chain(text_only, max_tier, exclude, need_chars)
        if not usable and every:
            biggest = max(self.capacity_of(c) for c in every)
            raise self.b.ProviderError(413, "Ryn code ← الإدخال كبير (%d حرف)؛ أكبر نموذج متاح بيتحمّل %d حرف" % (need_chars, biggest))
        order, web = self.plan(usable, text, text_only, need_chars)
        tried: List[str] = []
        for c in order:
            if self._clock() - started > budget:
                break
            with self._lock:
                if self._blocked(c, self._clock()):
                    continue
            if progress:
                try:
                    progress(("🌐 " if (web and c[3] == "gemini") else "🧠 ") + "Ryn code · " + c[1])
                except Exception:
                    pass
            try:
                ans = self._call(c, contents, system_extra, search=(web and c[3] == "gemini"))
            except Exception as e:  # noqa: BLE001
                reason = self._mark_failure(c, e)
                tried.append("%s (%s)" % (c[1], STATE_LABELS.get(reason, reason)))
                log.warning("Ryn code: %s فشل [%s]: %s", c[1], reason, str(e)[:160])
                continue
            if ans and str(ans).strip():
                self._mark_success(c, (prompt_len + len(system_extra) + BASE_SYSTEM_CHARS + len(ans)) // 3)
                self.last_key = c[0]
                note = "Ryn code · " + c[1]
                if c[3] == "gemini" and order and c is not order[0]:
                    note += " (تحوّل تلقائي)"
                if tried:
                    note += " (بعد ما تخطّيت: " + "، ".join(tried[:3]) + ")"
                if web and c[3] == "local" and any("Gemini" in t for t in tried):
                    note += " — جاوبت بدون بحث لأنو ما في إنترنت"
                return ans, note
            self._mark_failure(c, RuntimeError("رد فاضي"))
            tried.append(c[1] + " (رد فاضي)")
        if not order:
            raise self.b.ProviderError(503, "Ryn code ← ما في نموذج متاح: حط مفتاح NVIDIA أو Groq أو Gemini")
        raise self.b.ProviderError(503, "Ryn code ← ما في موديل متاح هلق: " + ("، ".join(tried[:6]) or "كلهم انحظروا"))

    def _run_mode(self, c) -> str:
        """ram / stream / unknown: كيف رح يشتغل النموذج على هالجهاز."""
        info = self._local_info(c[0])
        if not info or not info.get("path"):
            return ""
        return ryn_local.plan_load(info)["mode"]

    def prewarm(self, key: str) -> bool:
        """تسخين ملف النموذج بالخلفية (لما المستخدم يختاره من الزر) لتقليل زمن أول رد."""
        info = self._local_info(key)
        if not info or not info.get("path") or ryn_local.RUNTIME.loaded == key:
            return False
        budget = int(ryn_local.mem_info().get("avail", 0) * 0.5)
        if budget <= 0:
            return False
        ryn_local.prewarm(info["path"], budget)
        return True

    # ---------- الحالة للزر العائم ----------
    def status(self) -> Dict[str, Any]:
        with self._lock:
            self._roll_day()
            now = self._clock()
            models = []
            active = None
            sel = self._settings.get("selected", "")
            manual = self._settings.get("mode") == "manual" and sel
            cands = self._candidates()
            for rank, c in enumerate(cands, 1):
                m = self._m(c[0])
                prob = self.local_problem(c)
                why = prob or ("" if self.has_key(c) else "missing") or self._blocked(c, now)
                state = why or "ok"
                if state == "ok" and active is None and (not manual or c[0] == sel):
                    active = c[0]
                lim = self.limit_of(c)
                used = int(m.get("used", 0))
                resets = 0
                if why in ("limit", "cooldown", "error", "auth", "missing") and m.get("until", 0) > now:
                    resets = int(m["until"] - now)
                elif why == "limit":
                    resets = int(_next_midnight(now) - now)
                models.append({
                    "key": c[0], "label": c[1], "provider": c[2], "kind": c[3], "role": c[7], "rank": rank,
                    "tier": c[6], "state": state, "state_label": STATE_LABELS.get(state, state),
                    "used": used, "limit": lim, "tokens": int(m.get("tokens", 0)),
                    "shared": "", "pct": (min(100.0, round(used * 100.0 / lim, 1)) if lim else 0.0),
                    "capacity_chars": self.capacity_of(c), "resets_in": resets,
                    "selected": c[0] == sel,
                    "loaded": bool(c[3] == "local" and ryn_local.RUNTIME.loaded == c[0]),
                    "speed": (ryn_local.RUNTIME.stats.get(c[0], {}).get("tps") or 0) if c[3] == "local" else 0,
                    "load_s": (ryn_local.RUNTIME.stats.get(c[0], {}).get("load_s") or 0) if c[3] == "local" else 0,
                    "run_mode": self._run_mode(c) if c[3] == "local" else "",
                })
            last = self._cand(self._state.get("last", ""))
            alive = [m for m in models if m["state"] == "ok"]
            return {
                "day": self._state["day"], "active": active,
                "active_label": next((m["label"] for m in models if m["key"] == active), ""),
                "last": last[1] if last else "",
                "all_exhausted": bool(models) and not alive,
                "mode": "manual" if manual else "auto", "selected": sel,
                "level": self.level(),
                "levels": [{"key": k, "label": lab, "model": ryn_local.levels().get(k, "")} for k, lab in LEVELS],
                "models_dir": ryn_local.models_dir(ryn_local.load_registry()),
                "models": models,
                "missing_keys": sum(1 for c in cands if not self.has_key(c)),
                "note": "الحدود الحقيقية عند كل خدمة.",
            }


# ---------- مهارات Ryn code (تخصيص) ----------
# بتتفعّل من نافذة "تخصيص"، وبتنضاف لطلب Ryn code بس (مو لباقي النماذج).
# (المعرّف، الإيموجي، الاسم، الوصف للمستخدم، التعليمة اللي بتروح للنموذج)
SKILLS: Tuple[Tuple[str, str, str, str, str], ...] = (
    ("review", "🔍", "مراجعة الكود", "يفحص الأخطاء والحالات الحدّية والأمان قبل ما يجاوب",
     "Before answering, review the code for bugs, edge cases and security problems. List real findings with severity, then give the corrected code."),
    ("tests", "🧪", "كتابة اختبارات", "يكتب اختبارات للكود اللي بيطلّعو",
     "For any code you write, also write unit tests (pytest for Python, jest for JavaScript, etc.) covering normal cases and edge cases."),
    ("explain", "📖", "شرح مبسّط", "شرح قصير بعد الكود بالعربي البسيط",
     "After the code, explain in short simple Arabic what it does and why, step by step. Keep the explanation brief."),
    ("secure", "🛡️", "أمان أولاً", "يتجنب الثغرات ويتحقق من المدخلات",
     "Write secure code: validate and sanitize inputs, avoid injection and XSS, never hardcode secrets, use safe defaults, and mention any remaining risk."),
    ("perf", "⚡", "تحسين الأداء", "يهتم بالسرعة والتعقيد ويذكر المقايضات",
     "Optimize for performance and time/space complexity. Mention the complexity and any trade-offs briefly."),
    ("full", "📦", "كود كامل", "ملفات كاملة جاهزة للتشغيل بدون اختصار",
     "Always output complete runnable files: all imports, no placeholders, no ellipsis, no 'rest of the code here'. Add short run instructions."),
    ("plan", "🗺️", "خطة أولاً", "للمهام الكبيرة بيعطي خطة قصيرة قبل التنفيذ",
     "For any non-trivial task, first give a short numbered plan, then implement it."),
    ("minimal", "✂️", "تعديل بأقل تغيير", "بالتصحيح بيغيّر المطلوب بس ولا يعيد كتابة الباقي",
     "When fixing or editing existing code, change only what is necessary, show exactly what changed, and do not rewrite or reformat unrelated parts."),
)
_SKILLS_BY_ID = {sk[0]: sk for sk in SKILLS}


def skills_catalog() -> List[Dict[str, str]]:
    return [{"id": sk[0], "emoji": sk[1], "label": sk[2], "desc": sk[3]} for sk in SKILLS]


CUSTOM_MAX_COUNT = 5          # أقصى عدد مهارات مخصّصة نشطة بالطلب
CUSTOM_MAX_CHARS = 8000       # أقصى طول لنص مهارة وحدة
CUSTOM_MAX_TOTAL = 16000      # أقصى مجموع نصوص المهارات المخصّصة بالطلب


def clean_custom_skills(custom) -> List[Tuple[str, str]]:
    """بيتحقق من المهارات المخصّصة اللي كتبها/رفعها المستخدم: نصوص بس، بحدود طول وعدد."""
    out: List[Tuple[str, str]] = []
    total = 0
    if not isinstance(custom, (list, tuple)):
        return out
    for it in custom:
        if not isinstance(it, dict):
            continue
        name, text = it.get("name"), it.get("text")
        if not isinstance(name, str) or not isinstance(text, str):
            continue
        name = " ".join(name.split())[:60]
        text = text.replace("\x00", "").strip()[:CUSTOM_MAX_CHARS]
        if not name or not text:
            continue
        if total + len(text) > CUSTOM_MAX_TOTAL:
            break
        total += len(text)
        out.append((name, text))
        if len(out) >= CUSTOM_MAX_COUNT:
            break
    return out


def build_skills_prompt(ids, custom=None) -> str:
    """بيرجّع نص المهارات المفعّلة: الجاهزة (من القائمة المسموحة) + المخصّصة (بحدود). فاضي إذا ما في ولا وحدة."""
    picked: List[str] = []
    if isinstance(ids, (list, tuple)):
        for i in ids:
            if isinstance(i, str) and i in _SKILLS_BY_ID and i not in picked:
                picked.append(i)
    mine = clean_custom_skills(custom)
    if not picked and not mine:
        return ""
    lines = ["[مهارات Ryn code المفعّلة لهالطلب. التزم فيها كلها، وجاوب بلغة المستخدم:"]
    for i in picked[:8]:
        lines.append("- %s: %s" % (_SKILLS_BY_ID[i][2], _SKILLS_BY_ID[i][4]))
    for name, text in mine:
        lines.append("- مهارة المستخدم «%s»:\n<<<\n%s\n>>>" % (name, text))
    lines.append("]\n")
    return "\n".join(lines)


_SINGLETON: Dict[str, RynCode] = {}


def get_ryn_code(bot) -> RynCode:
    if "o" not in _SINGLETON:
        _SINGLETON["o"] = RynCode(bot)
    return _SINGLETON["o"]
