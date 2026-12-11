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

# ترتيب السلسلة = الأقوى أولاً. (المفتاح، الاسم، المزوّد، النوع، المرجع، الحد اليومي التقديري، المجموعة المشتركة)
# kind: gemini | groq | or | freeapi:<slug> | codestral
# "المجموعة المشتركة": نماذج بتتقاسم حد واحد عند المزوّد (مثلاً كل نماذج OpenRouter المجانية = 50 طلب باليوم،
# وكل نماذج Cloudflare = 10,000 Neurons باليوم)، فبتنحسب سوا وبتنحظر سوا لما يخلص الحد.
# المزودين الجدد (SambaNova وCloudflare وCohere) مأخودين من قائمة awesome-free-llm-apis (تحقق 18 تشرين الأول 2026).
# الترتيب مبني على حجم النموذج وتخصصه، مو على اختبار أداء. بدّلو من هون إذا بتحب.
CANDIDATES: Tuple[Tuple[str, str, str, str, str, int, str], ...] = (
    ("gemini_4_carbon", "Gemini 4 Carbon", "Google Gemini", "gemini", "gemini-4-carbon", 100, ""),
    ("gemini_4_argon", "Gemini 4 Argon", "Google Gemini", "gemini", "gemini-4-argon", 100, ""),
    ("gemini_4_neon", "Gemini 4 Neon", "Google Gemini", "gemini", "gemini-4-neon", 100, ""),
    ("gemini_4_hydrogen", "Gemini 4 Hydrogen", "Google Gemini", "gemini", "gemini-4-hydrogen", 100, ""),
    ("gptoss_120b", "GPT-OSS 120B", "Groq", "groq", "openai/gpt-oss-120b", 100, ""),
    ("nemotron_ultra_550b_or", "Nemotron 3 Ultra 550B", "OpenRouter", "or",
     "nvidia/nemotron-3-ultra-550b-a55b:free", 50, "openrouter"),
    ("nemotron_ultra_550b_nv", "Nemotron 3 Ultra 550B", "NVIDIA NIM", "freeapi:nvidia",
     "nvidia/nemotron-3-ultra-550b-a55b", 100, ""),
    ("sn_deepseek_v31", "DeepSeek V3.1", "SambaNova", "freeapi:sambanova", "DeepSeek-V3.1", 60, ""),
    ("mistral_large", "Mistral Large", "Mistral", "freeapi:mistral", "mistral-large-2512", 100, ""),
    ("cohere_command_a_plus", "Command A+", "Cohere", "freeapi:cohere", "command-a-plus-05-2026", 30, ""),
    ("codestral", "Codestral", "Mistral Code", "codestral", "", 100, ""),
    ("cf_gptoss_120b", "GPT-OSS 120B", "Cloudflare", "freeapi:cf", "@cf/openai/gpt-oss-120b", 60, "cloudflare"),
    ("sn_gptoss_120b", "GPT-OSS 120B", "SambaNova", "freeapi:sambanova", "gpt-oss-120b", 60, ""),
    ("gemini_38_flash", "Gemini 3.8 Flash", "Google Gemini", "gemini", "gemini-3.8-flash", 100, ""),
    ("deepseek_v41_flash", "DeepSeek V4.1 Flash", "NVIDIA NIM", "freeapi:nvidia",
     "deepseek-ai/deepseek-v4.1-flash", 100, ""),
    ("qwen_38_27b_groq", "Qwen 3.8 27B", "Groq", "groq", "qwen/qwen3.8-27b", 100, ""),
    ("mistral_medium", "Mistral Medium 3.5", "Mistral", "freeapi:mistral", "mistral-medium-3-5", 100, ""),
    ("nemotron_ultra_253b", "Nemotron Ultra 253B", "NVIDIA NIM", "freeapi:nvidia",
     "nvidia/llama-3.1-nemotron-ultra-253b-v1", 100, ""),
    ("nemotron_super_120b", "Nemotron 3 Super 120B", "NVIDIA NIM", "freeapi:nvidia",
     "nvidia/nemotron-3-super-120b-a12b", 100, ""),
    ("sn_llama33_70b", "Llama 3.3 70B", "SambaNova", "freeapi:sambanova", "Meta-Llama-3.3-70B-Instruct", 60, ""),
    ("cf_llama33_70b", "Llama 3.3 70B", "Cloudflare", "freeapi:cf",
     "@cf/meta/llama-3.3-70b-instruct-fp8-fast", 60, "cloudflare"),
    ("cohere_command_a", "Command A", "Cohere", "freeapi:cohere", "command-a-03-2025", 30, ""),
    ("qwen_38_27b_or", "Qwen 3.8 27B", "OpenRouter", "or", "qwen/qwen3.8-27b:free", 50, "openrouter"),
    ("particle_1", "Particle-1 (كود)", "OpenRouter", "or", "particle-ai/particle-1:free", 50, "openrouter"),
    ("glm_47_flash", "GLM 4.7 Flash", "Z AI", "freeapi:zai", "glm-4.7-flash", 100, ""),
    ("cf_glm_flash", "GLM 4.7 Flash", "Cloudflare", "freeapi:cf", "@cf/zai-org/glm-4.7-flash", 60, "cloudflare"),
    ("gptoss_20b", "GPT-OSS 20B", "Groq", "groq", "openai/gpt-oss-20b", 100, ""),
    ("gemma_4_31b", "Gemma 4 31B", "NVIDIA NIM", "freeapi:nvidia", "google/gemma-4-31b-it", 100, ""),
    ("gemma_4_26b_or", "Gemma 4 26B", "OpenRouter", "or", "google/gemma-4-26b-a4b-it:free", 50, "openrouter"),
    ("mistral_small", "Mistral Small", "Mistral", "freeapi:mistral", "mistral-small-2603", 100, ""),
    ("or_auto_free", "OpenRouter Auto (مجاني)", "OpenRouter", "or", "openrouter/free", 50, "openrouter"),
)

# مستوى جودة كل نموذج (حكم مني حسب الحجم والتخصص، مو اختبار أداء): 1 = كبير/قوي، 2 = كويس، 3 = صغير.
# طلبات التصليح والفحص الأمني بتنحصر بالمستوى 1 و2 (RYN_CODE_MAX_TIER_CRITICAL) لأنو النماذج الصغيرة بتعطي كود مزوّر.
TIERS = {
    "gemini_4_carbon": 1, "gemini_4_argon": 1, "gemini_4_neon": 1, "gptoss_120b": 1, "nemotron_ultra_550b_or": 1,
    "nemotron_ultra_550b_nv": 1, "sn_deepseek_v31": 1, "mistral_large": 1, "cohere_command_a_plus": 1,
    "cf_gptoss_120b": 1, "sn_gptoss_120b": 1, "nemotron_ultra_253b": 1,
    "gemini_4_hydrogen": 1, "codestral": 2, "gemini_38_flash": 2, "deepseek_v41_flash": 2, "qwen_38_27b_groq": 2,
    "mistral_medium": 2, "nemotron_super_120b": 2, "sn_llama33_70b": 2, "cf_llama33_70b": 2, "cohere_command_a": 2,
    "qwen_38_27b_or": 2,
}


def tier_of(key: str) -> int:
    return TIERS.get(key, 3)


# نماذج Gemini 4 Carbon/Argon/Neon مو متاحة بالطبقة المجانية (حسب توثيق Google، كانون الأول 2026): مدفوعة فقط.
# مخفية افتراضياً لتوفير الطلبات، وبتنفعّل لو مفتاحك مدفوع: RYN_CODE_GEMINI_PAID=1
PAID_ONLY = {"gemini_4_carbon", "gemini_4_argon", "gemini_4_neon"}

# أقصى حجم إدخال (بالحروف) بيتحمّلو كل نموذج هون. Gemini: نافذة 1,048,576 توكن (حسب Google). Groq: سقف التطبيق نفسو
# (max_chars بـ bot.py). الباقي افتراضي متحفّظ لأنو ما تحققت منو؛ عدّلو بـ RYN_CODE_CAPACITY_<KEY>.
DEFAULT_CAPACITY_CHARS = 100_000
GEMINI_CAPACITY_CHARS = 2_000_000
BASE_SYSTEM_CHARS = 4_000

# سقف التوكنات اليومي (TPD) المعروف: Groq GPT-OSS 120B و SambaNova (200K لكل نموذج) حسب قائمة awesome-free-llm-apis.
TOKEN_LIMITS = {"gptoss_120b": 200_000, "sn_deepseek_v31": 200_000, "sn_gptoss_120b": 200_000, "sn_llama33_70b": 200_000}

# حدود المجموعات المشتركة (تقديرية، بتتعدّل بـ RYN_CODE_LIMIT_POOL_<NAME>)
POOL_LIMITS = {"openrouter": 50, "cloudflare": 60}
POOL_LABELS = {"openrouter": "OpenRouter", "cloudflare": "Cloudflare"}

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
        self.last_key = ""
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
    @staticmethod
    def _pool(c) -> str:
        return c[6] if len(c) > 6 else ""

    def _ukey(self, c) -> str:
        """مفتاح عدّاد الاستخدام: للمجموعة المشتركة إذا في، وإلا للنموذج نفسو."""
        p = self._pool(c)
        return ("pool:" + p) if p else c[0]

    def limit_of(self, c) -> int:
        p = self._pool(c)
        if p:
            name, default = "RYN_CODE_LIMIT_POOL_" + p.upper(), POOL_LIMITS.get(p, c[5])
        else:
            name, default = "RYN_CODE_LIMIT_" + c[0].upper(), c[5]
        try:
            return max(1, int(os.environ.get(name, default)))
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
                if c[0] in PAID_ONLY and os.environ.get("RYN_CODE_GEMINI_PAID", "0") != "1":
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

    def capacity_of(self, c) -> int:
        """أقصى حجم إدخال (حروف) بنرسلو لهالنموذج بدون ما ينقطع أو يترفض."""
        raw = os.environ.get("RYN_CODE_CAPACITY_" + c[0].upper())
        if raw:
            try:
                return max(1000, int(raw))
            except ValueError:
                pass
        if c[3] == "gemini":
            return GEMINI_CAPACITY_CHARS
        if c[3] == "groq":
            return int(getattr(self.b, "GROQ_BACKEND", {}).get("max_chars") or 24000)
        return DEFAULT_CAPACITY_CHARS

    def token_limit_of(self, c) -> int:
        try:
            return int(os.environ.get("RYN_CODE_TPD_" + c[0].upper(), TOKEN_LIMITS.get(c[0], 0)))
        except ValueError:
            return TOKEN_LIMITS.get(c[0], 0)

    def _blocked(self, c, now: float) -> str:
        """سبب الحظر الحالي ('' إذا ما في)."""
        m = self._m(c[0])
        if m.get("until", 0) > now:
            return m.get("reason") or "error"
        u = self._m(self._ukey(c))
        if u.get("until", 0) > now:
            return u.get("reason") or "limit"
        if u.get("used", 0) >= self.limit_of(c):
            return "limit"
        tl = self.token_limit_of(c)
        if tl and u.get("tokens", 0) >= tl:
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

    def usable_chain(self, text_only: bool = True, max_tier: int = 3, exclude=(), need_chars: int = 0) -> List[tuple]:
        with self._lock:
            self._roll_day()
            now = self._clock()
            return [c for c in self.chain(text_only)
                    if tier_of(c[0]) <= max_tier and c[0] not in exclude and not self._blocked(c, now)
                    and (not need_chars or self.capacity_of(c) >= need_chars)]

    # ---------- الاستدعاء ----------
    def _call_gemini(self, model: str, contents, deep: bool, system_extra: str = "") -> str:
        b = self.b
        system = b.get_system_prompt() + (("\n\n" + system_extra) if system_extra else "")
        last: Optional[BaseException] = None
        for thinking in (True, False):
            try:
                resp = b.client.models.generate_content(
                    model=model, contents=contents,
                    config=b.make_config(deep, system, thinking, False, model=model))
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

    def _backend_for(self, c, system_extra: str = "") -> Dict[str, Any]:
        b = self.b
        kind = c[3]
        suffix = ("\n\n" + system_extra) if system_extra else ""
        if kind == "groq":
            be = dict(b.GROQ_BACKEND)
            be["system"] = (be.get("system") or b.CODE_SYSTEM_PROMPT) + suffix
            return be
        if kind == "or":
            return {**b.OR_BACKEND, "prov": "custom", "match": (), "system": b.CODE_SYSTEM_PROMPT + suffix}
        if kind == "codestral":
            return {"name": "Codestral", "base": "https://codestral.mistral.ai/v1",
                    "key_env": "CODESTRAL_API_KEY", "timeout_fast": 60, "timeout_deep": 120,
                    "system": b.CODE_SYSTEM_PROMPT + suffix}
        slug = kind.split(":", 1)[1]
        be = dict(b.free_api_backend(slug))
        be["system"] = b.CODE_SYSTEM_PROMPT + suffix
        be["max_tokens"] = 6000
        return be

    def _call(self, c, contents, deep: bool, system_extra: str = "") -> str:
        if c[3] == "gemini":
            return self._call_gemini(c[4], contents, deep, system_extra)
        model = c[4] or os.environ.get("CODESTRAL_MODEL", "codestral-latest")
        return self.b._call_backend(self._backend_for(c, system_extra), contents, deep, False, models=[model])

    # ---------- تسجيل النتائج ----------
    def _mark_success(self, c, tokens: int) -> None:
        with self._lock:
            self._roll_day()
            u = self._m(self._ukey(c))
            u["used"] = int(u.get("used", 0)) + 1
            u["tokens"] = int(u.get("tokens", 0)) + max(0, int(tokens))
            m = self._m(c[0])
            if m is not u:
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
            if kind == "limit":
                if daily:
                    u = self._m(self._ukey(c))   # الحد اليومي بينحظر على مستوى المجموعة المشتركة إذا في
                    u["until"], u["reason"] = _next_midnight(now), "limit"
                    u["used"] = max(int(u.get("used", 0)), self.limit_of(c))
                    m["reason"] = "limit"
                else:
                    m["until"], m["reason"] = now + 90, "cooldown"
            elif kind == "auth":
                # المفتاح مرفوض: كل نماذج نفس المزوّد بتتأثر، فبنحظرها سوا ما نضيّع محاولة على كل واحد
                for other in CANDIDATES:
                    if other[2] == c[2]:
                        o = self._m(other[0])
                        o["until"], o["reason"] = now + 3600, "auth"
            elif kind == "missing":
                m["until"], m["reason"] = now + 1800, "missing"
            else:
                m["until"], m["reason"] = now + min(900, 120 * m["fail"]), "error"
            self._save()
        return m["reason"] if m.get("until", 0) > now else ("limit" if kind == "limit" else m["reason"])

    # ---------- التشغيل ----------
    def ask(self, contents, deep: bool = True, progress=None, text_only: bool = True,
            system_extra: str = "", max_tier: int = 3, exclude=()) -> Tuple[str, str]:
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
        need_chars = prompt_len + len(system_extra) + BASE_SYSTEM_CHARS
        fits = self.usable_chain(text_only, max_tier, exclude, need_chars)
        if not fits and self.usable_chain(text_only, max_tier, exclude):
            biggest = max(self.capacity_of(c) for c in self.usable_chain(text_only, max_tier, exclude))
            raise self.b.ProviderError(413, "Ryn code ← الإدخال كبير (%d حرف)؛ أكبر نموذج متاح بيتحمّل %d حرف" % (need_chars, biggest))
        for c in fits:
            if self._clock() - started > budget:
                break
            with self._lock:   # ممكن يكون انحظر من فشل قبل شوي (مفتاح مرفوض أو حد مشترك)
                if self._blocked(c, self._clock()):
                    continue
            if progress:
                try:
                    progress("🧠 Ryn code · " + c[1])
                except Exception:
                    pass
            try:
                ans = self._call(c, contents, deep, system_extra)
            except Exception as e:  # noqa: BLE001
                reason = self._mark_failure(c, e)
                tried.append("%s (%s)" % (c[1], STATE_LABELS.get(reason, reason)))
                log.warning("Ryn code: %s فشل [%s]: %s", c[1], reason, str(e)[:160])
                continue
            if ans and str(ans).strip():
                self._mark_success(c, (prompt_len + len(system_extra) + BASE_SYSTEM_CHARS + len(ans)) // 3)
                self.last_key = c[0]
                note = "Ryn code · " + c[1]
                if tried:
                    note += " (بعد ما تخطّيت: " + "، ".join(tried[:3]) + ")"
                return ans, note
            self._mark_failure(c, RuntimeError("رد فاضي"))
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
                u = self._m(self._ukey(c))
                lim = self.limit_of(c)
                used = int(u.get("used", 0))
                why = self._blocked(c, now)
                state = why or "ok"
                if state == "ok" and active is None:
                    active = c[0]
                resets = 0
                until = max(float(m.get("until", 0)), float(u.get("until", 0)))
                if why and until > now:
                    resets = int(until - now)
                elif why == "limit":
                    resets = int(_next_midnight(now) - now)
                models.append({
                    "key": c[0], "label": c[1], "provider": c[2], "rank": rank, "tier": tier_of(c[0]),
                    "state": state, "state_label": STATE_LABELS.get(state, state),
                    "used": used, "limit": lim, "tokens": int(u.get("tokens", 0)),
                    "shared": POOL_LABELS.get(self._pool(c), ""),
                    "pct": min(100.0, round(max(used * 100.0 / lim,
                                                (int(u.get("tokens", 0)) * 100.0 / self.token_limit_of(c)) if self.token_limit_of(c) else 0), 1)),
                    "capacity_chars": self.capacity_of(c),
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
