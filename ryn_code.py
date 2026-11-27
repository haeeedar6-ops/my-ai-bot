"""ryn_code.py — وضع Ryn code (بديل Ryn mix).

الفكرة: سلسلة من النماذج المجانية المتوفّر لها مفتاح، مرتّبة من الأقوى للأضعف.
كل طلب بيروح للأقوى المتاح. إذا خلص حدّو أو انضغط أو تعطّل، بيتحوّل تلقائياً للي بعدو،
وبيتعلّم عليه (خلص الحد / مضغوط مؤقتاً / مفتاح مرفوض) وما بيرجع يجرّبو لحد ما يتعافى.

ملاحظة عن "الحد": عدّاد الاستخدام محلّي (تقدير من Ryn نفسو) وحدودو الافتراضية تقديرية،
أما الحد الحقيقي فعند المزوّد. لما المزوّد يرجّع 429 بنعتمد عليه فوراً مهما كان العدّاد.
عدّل الحدود من متغيرات البيئة: RYN_CODE_LIMIT_<KEY> (مثال: RYN_CODE_LIMIT_GEMINI_4_CARBON=60).
"""
import json
import logging
import os
import re
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger("ryn.code")

# ترتيب السلسلة = الأقوى أولاً. (المفتاح، الاسم، المزوّد، النوع، المرجع، الحد اليومي التقديري)
# kind: gemini | groq | or | freeapi | codestral
# الترتيب مبني على حجم النموذج وتخصصه، مو على اختبار أداء. بدّلو من هون إذا بتحب.
CANDIDATES: Tuple[Tuple[str, str, str, str, str, int], ...] = (
    ("gemini_4_carbon", "Gemini 4 Carbon", "Google Gemini", "gemini", "gemini-4-carbon", 100),
    ("gemini_4_argon", "Gemini 4 Argon", "Google Gemini", "gemini", "gemini-4-argon", 100),
    ("gemini_4_neon", "Gemini 4 Neon", "Google Gemini", "gemini", "gemini-4-neon", 100),
    ("gptoss_120b", "GPT-OSS 120B", "Groq", "groq", "openai/gpt-oss-120b", 100),
    ("nemotron_ultra_550b_or", "Nemotron 3 Ultra 550B", "OpenRouter", "or",
     "nvidia/nemotron-3-ultra-550b-a55b:free", 50),
    ("nemotron_ultra_550b_nv", "Nemotron 3 Ultra 550B", "NVIDIA NIM", "freeapi:nvidia",
     "nvidia/nemotron-3-ultra-550b-a55b", 100),
    ("mistral_large", "Mistral Large", "Mistral", "freeapi:mistral", "mistral-large-2512", 100),
    ("codestral", "Codestral", "Mistral Code", "codestral", "", 100),
    ("gemini_4_hydrogen", "Gemini 4 Hydrogen", "Google Gemini", "gemini", "gemini-4-hydrogen", 100),
    ("gemini_38_flash", "Gemini 3.8 Flash", "Google Gemini", "gemini", "gemini-3.8-flash", 100),
    ("deepseek_v41_flash", "DeepSeek V4.1 Flash", "NVIDIA NIM", "freeapi:nvidia",
     "deepseek-ai/deepseek-v4.1-flash", 100),
    ("qwen_38_27b_groq", "Qwen 3.8 27B", "Groq", "groq", "qwen/qwen3.8-27b", 100),
    ("mistral_medium", "Mistral Medium 3.5", "Mistral", "freeapi:mistral", "mistral-medium-3-5", 100),
    ("nemotron_ultra_253b", "Nemotron Ultra 253B", "NVIDIA NIM", "freeapi:nvidia",
     "nvidia/llama-3.1-nemotron-ultra-253b-v1", 100),
    ("nemotron_super_120b", "Nemotron 3 Super 120B", "NVIDIA NIM", "freeapi:nvidia",
     "nvidia/nemotron-3-super-120b-a12b", 100),
    ("qwen_38_27b_or", "Qwen 3.8 27B", "OpenRouter", "or", "qwen/qwen3.8-27b:free", 50),
    ("particle_1", "Particle-1 (كود)", "OpenRouter", "or", "particle-ai/particle-1:free", 50),
    ("glm_47_flash", "GLM 4.7 Flash", "Z AI", "freeapi:zai", "glm-4.7-flash", 100),
    ("gptoss_20b", "GPT-OSS 20B", "Groq", "groq", "openai/gpt-oss-20b", 100),
    ("gemma_4_31b", "Gemma 4 31B", "NVIDIA NIM", "freeapi:nvidia", "google/gemma-4-31b-it", 100),
    ("gemma_4_26b_or", "Gemma 4 26B", "OpenRouter", "or", "google/gemma-4-26b-a4b-it:free", 50),
    ("mistral_small", "Mistral Small", "Mistral", "freeapi:mistral", "mistral-small-2603", 100),
    ("or_auto_free", "OpenRouter Auto (مجاني)", "OpenRouter", "or", "openrouter/free", 50),
)

STATE_LABELS = {
    "ok": "شغّال",
    "limit": "خلص الحد",
    "cooldown": "مضغوط مؤقتاً",
    "auth": "المفتاح مرفوض",
    "missing": "غير متاح حالياً",
    "error": "تعطّل مؤقتاً",
}

_LIMIT_DAY_HINTS = ("per day", "perday", "daily", "requests per day", "quota", "resource_exhausted", "exhausted")
_LIMIT_MIN_HINTS = ("per minute", "perminute", "per second", "tokens per minute", "try again in", "retry")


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


class RynCode:
    """سلسلة Ryn code. الحالة (العدّادات والحظر) مشتركة لكل المستخدمين لأن المفاتيح مفتاح المالك."""

    def __init__(self, bot, storage_path: Optional[str] = None, clock=time.time):
        self.b = bot
        self._clock = clock
        base = os.environ.get("RYN_DATA_DIR", tempfile.gettempdir())
        self.path = storage_path or os.path.join(base, "ryn_code_state.json")
        self._lock = threading.RLock()
        self._state: Dict[str, Any] = {"day": _today(), "last": "", "last_ts": 0.0, "models": {}}
        self._cands = {c[0]: c for c in CANDIDATES}
        self._load()

    # ---------- التخزين ----------
    def _load(self) -> None:
        try:
            if os.path.isfile(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict) and isinstance(d.get("models"), dict):
                    self._state.update(d)
        except Exception:
            log.warning("ryn_code: ما قدرت أقرأ ملف الحالة، بدأت من الصفر")
        self._roll_day()

    def _save(self) -> None:
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._state, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def _roll_day(self) -> None:
        """بيوم جديد بتتصفّر العدّادات وحظر الحد اليومي."""
        today = _today()
        if self._state.get("day") != today:
            self._state = {"day": today, "last": self._state.get("last", ""),
                           "last_ts": self._state.get("last_ts", 0.0), "models": {}}
            self._save()

    def _m(self, key: str) -> Dict[str, Any]:
        return self._state["models"].setdefault(key, {"used": 0, "tokens": 0, "until": 0.0, "reason": "", "fail": 0})

    # ---------- التوفّر والحدود ----------
    def limit_of(self, key: str) -> int:
        default = self._cands[key][5]
        try:
            return max(1, int(os.environ.get("RYN_CODE_LIMIT_" + key.upper(), default)))
        except ValueError:
            return default

    def has_key(self, c) -> bool:
        """هل في مفتاح للمزوّد (والموديل موجود بكتالوجو الحي إذا عرفنا نجيبو)."""
        b = self.b
        kind, ref = c[3], c[4]
        try:
            if kind == "gemini":
                if getattr(b, "client", None) is None:
                    return False
                try:
                    live = set(b.discover_gemini_models() or [])
                except Exception:
                    live = set()
                return not live or ref in live
            if kind == "groq":
                if not b._groq_ready():
                    return False
                try:
                    ids = b.groq_catalog() or []
                except Exception:
                    ids = []
                return not ids or ref in ids
            if kind == "or":
                return bool(b._or_key())
            if kind == "codestral":
                return bool(b._env_key("CODESTRAL_API_KEY"))
            if kind.startswith("freeapi:"):
                slug = kind.split(":", 1)[1]
                return slug in getattr(b, "FREE_API_PROVIDERS", {}) and bool(b.free_api_ready(slug))
        except Exception:
            return False
        return False

    def _blocked(self, key: str, now: float) -> str:
        """سبب الحظر الحالي ('' إذا ما في)."""
        m = self._m(key)
        if m.get("until", 0) > now:
            return m.get("reason") or "error"
        if m.get("used", 0) >= self.limit_of(key):
            return "limit"
        return ""

    def chain(self, text_only: bool = True) -> List[tuple]:
        """النماذج المتوفّر لها مفتاح بترتيب القوة. بدون نص صافي (صور/ملفات) بس Gemini."""
        out = []
        for c in CANDIDATES:
            if not text_only and c[3] != "gemini":
                continue
            if self.has_key(c):
                out.append(c)
        return out

    def usable_chain(self, text_only: bool = True) -> List[tuple]:
        with self._lock:
            self._roll_day()
            now = self._clock()
            return [c for c in self.chain(text_only) if not self._blocked(c[0], now)]

    # ---------- الاستدعاء ----------
    def _call_gemini(self, model: str, contents, deep: bool) -> str:
        b = self.b
        last: Optional[BaseException] = None
        for thinking in (True, False):
            try:
                resp = b.client.models.generate_content(
                    model=model, contents=contents,
                    config=b.make_config(deep, b.get_system_prompt(), thinking, False, model=model))
                txt = getattr(resp, "text", None)
                if txt:
                    return txt
                raise b.ProviderError(502, model + ": رد فاضي")
            except Exception as e:  # noqa: BLE001
                last = e
                if getattr(e, "code", None) == 400 and thinking:
                    continue
                raise
        raise last or RuntimeError("Gemini فشل")

    def _backend_for(self, c) -> Dict[str, Any]:
        b = self.b
        kind = c[3]
        if kind == "groq":
            return dict(b.GROQ_BACKEND)
        if kind == "or":
            return {**b.OR_BACKEND, "prov": "custom", "match": (), "system": b.CODE_SYSTEM_PROMPT}
        if kind == "codestral":
            return {"name": "Codestral", "base": "https://codestral.mistral.ai/v1",
                    "key_env": "CODESTRAL_API_KEY", "timeout_fast": 60, "timeout_deep": 120,
                    "system": b.CODE_SYSTEM_PROMPT}
        slug = kind.split(":", 1)[1]
        be = dict(b.free_api_backend(slug))
        be["system"] = b.CODE_SYSTEM_PROMPT
        be["max_tokens"] = 6000
        return be

    def _call(self, c, contents, deep: bool) -> str:
        if c[3] == "gemini":
            return self._call_gemini(c[4], contents, deep)
        model = c[4] or os.environ.get("CODESTRAL_MODEL", "codestral-latest")
        return self.b._call_backend(self._backend_for(c), contents, deep, False, models=[model])

    # ---------- تسجيل النتائج ----------
    def _mark_success(self, key: str, tokens: int) -> None:
        with self._lock:
            self._roll_day()
            m = self._m(key)
            m["used"] = int(m.get("used", 0)) + 1
            m["tokens"] = int(m.get("tokens", 0)) + max(0, int(tokens))
            m["until"], m["reason"], m["fail"] = 0.0, "", 0
            self._state["last"], self._state["last_ts"] = key, self._clock()
            self._save()

    def _mark_failure(self, key: str, e: BaseException) -> str:
        kind, daily = classify_error(e)
        now = self._clock()
        with self._lock:
            self._roll_day()
            m = self._m(key)
            m["fail"] = int(m.get("fail", 0)) + 1
            if kind == "limit":
                if daily:
                    m["until"], m["reason"] = _next_midnight(now), "limit"
                    m["used"] = max(int(m.get("used", 0)), self.limit_of(key))
                else:
                    m["until"], m["reason"] = now + 90, "cooldown"
            elif kind == "auth":
                m["until"], m["reason"] = now + 3600, "auth"
            elif kind == "missing":
                m["until"], m["reason"] = now + 1800, "missing"
            else:
                m["until"], m["reason"] = now + min(900, 120 * m["fail"]), "error"
            self._save()
        return m["reason"]

    # ---------- التشغيل ----------
    def ask(self, contents, deep: bool = True, progress=None, text_only: bool = True) -> Tuple[str, str]:
        """بيجرّب النماذج بالترتيب لحد ما واحد يجاوب. بيرجّع (الجواب، اسم الموديل يلي جاوب)."""
        started = self._clock()
        try:
            budget = float(os.environ.get("RYN_CODE_MAX_SECONDS", "170"))
        except ValueError:
            budget = 170.0
        prompt_len = 0
        try:
            for ct in contents:
                prompt_len += sum(len(getattr(p, "text", "") or "") for p in ct.parts)
        except Exception:
            pass
        tried: List[str] = []
        for c in self.usable_chain(text_only):
            if self._clock() - started > budget:
                break
            if progress:
                try:
                    progress("🧠 Ryn code · " + c[1])
                except Exception:
                    pass
            try:
                ans = self._call(c, contents, deep)
            except Exception as e:  # noqa: BLE001
                reason = self._mark_failure(c[0], e)
                tried.append("%s (%s)" % (c[1], STATE_LABELS.get(reason, reason)))
                log.warning("Ryn code: %s فشل [%s]: %s", c[1], reason, str(e)[:160])
                continue
            if ans and str(ans).strip():
                self._mark_success(c[0], (prompt_len + len(ans)) // 3)
                note = "Ryn code · " + c[1]
                if tried:
                    note += " (بعد ما تخطّيت: " + "، ".join(tried[:3]) + ")"
                return ans, note
            self._mark_failure(c[0], RuntimeError("رد فاضي"))
            tried.append(c[1] + " (رد فاضي)")
        detail = "، ".join(tried[:6]) or "كل النماذج خلص حدّها أو ما في مفاتيح"
        raise self.b.ProviderError(503, "Ryn code ← ما في موديل متاح هلق: " + detail)

    # ---------- الحالة للزر العائم ----------
    def status(self) -> Dict[str, Any]:
        with self._lock:
            self._roll_day()
            now = self._clock()
            models = []
            active = None
            for rank, c in enumerate(self.chain(True), 1):
                m = self._m(c[0])
                lim = self.limit_of(c[0])
                used = int(m.get("used", 0))
                why = self._blocked(c[0], now)
                state = why or "ok"
                if state == "ok" and active is None:
                    active = c[0]
                resets = 0
                if why and m.get("until", 0) > now:
                    resets = int(m["until"] - now)
                elif why == "limit":
                    resets = int(_next_midnight(now) - now)
                models.append({
                    "key": c[0], "label": c[1], "provider": c[2], "rank": rank,
                    "state": state, "state_label": STATE_LABELS.get(state, state),
                    "used": used, "limit": lim, "tokens": int(m.get("tokens", 0)),
                    "pct": min(100.0, round(used * 100.0 / lim, 1)),
                    "resets_in": resets,
                })
            last = self._cands.get(self._state.get("last", ""))
            return {
                "day": self._state["day"],
                "active": active,
                "active_label": self._cands[active][1] if active else "",
                "last": last[1] if last else "",
                "all_exhausted": bool(models) and active is None,
                "models": models,
                "missing_keys": sum(1 for c in CANDIDATES if not self.has_key(c)),
                "note": "الاستخدام تقديري من عدّاد Ryn؛ الحد الحقيقي عند المزوّد.",
            }


_SINGLETON: Dict[str, RynCode] = {}


def get_ryn_code(bot) -> RynCode:
    if "o" not in _SINGLETON:
        _SINGLETON["o"] = RynCode(bot)
    return _SINGLETON["o"]
