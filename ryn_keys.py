"""ryn_keys.py — مفاتيح الخدمات الإضافية لتطبيقي ويندوز وأندرويد.

بالموقع (Render) المفاتيح بتجي من Environment Variables. بالتطبيق ما في Render، فبنحفظها
بملف ryn_keys.json جوا مجلد بيانات التطبيق (على جهازك بس)، وبنركّبها بالبيئة وقت التشغيل.
"""
import json
import os
import re
from typing import Dict, List

# (اسم المتغير، الاسم المعروض). مفتاح Gemini الرئيسي له خانتو الخاصة بالعدادات.
KEY_FIELDS = (
    ("GROQ_API_KEY", "Groq"),
    ("NVIDIA_API_KEY", "NVIDIA"),
    ("OPENROUTER_API_KEY", "OpenRouter"),
    ("CODESTRAL_API_KEY", "Codestral"),
    ("MISTRAL_API_KEY", "Mistral"),
    ("SAMBANOVA_API_KEY", "SambaNova"),
    ("COHERE_API_KEY", "Cohere"),
    ("ZAI_API_KEY", "Z AI"),
    ("HF_TOKEN", "Hugging Face"),
    ("TOGETHER_API_KEY", "Together AI"),
    ("REPLICATE_API_TOKEN", "Replicate"),
    ("CLOUDFLARE_API_TOKEN", "Cloudflare API token"),
    ("CLOUDFLARE_ACCOUNT_ID", "Cloudflare Account ID"),
    ("AZURE_SPEECH_KEY", "Azure Speech"),
    ("OPENAI_API_KEY", "OpenAI"),
    ("OLLAMA_API_KEY", "Ollama"),
)
_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
# أسماء بتغيّر سلوك النظام أو الأمان: ممنوعة
_DENY_PREFIX = ("PYTHON", "LD_", "RYN_", "WEB_", "FLASK", "ANDROID", "PATH", "HOME", "TMP", "TEMP",
                "SHELL", "COMSPEC", "SYSTEM", "WINDIR", "HTTP_", "HTTPS_", "ALL_PROXY", "NO_PROXY", "SSL_", "REQUESTS_")


def allowed(name: str) -> bool:
    return bool(_NAME.match(name)) and not name.startswith(_DENY_PREFIX)


def _path() -> str:
    base = os.environ.get("RYN_DATA_DIR") or os.path.join(os.path.expanduser("~"), ".ryn-code")
    return os.path.join(base, "ryn_keys.json")


def _read() -> Dict[str, str]:
    try:
        with open(_path(), "r", encoding="utf-8") as f:
            d = json.load(f)
        return {k: str(v) for k, v in d.items() if allowed(k) and str(v).strip()}
    except Exception:
        return {}


def _write(d: Dict[str, str]) -> None:
    p = _path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, p)


def clean(value: str) -> str:
    v = str(value or "").replace("\r", "").replace("\n", "").strip().strip('"').strip("'").strip()
    return v[:400]


def apply() -> int:
    """بيركّب المفاتيح المحفوظة بالبيئة (بيستدعيه التشغيل قبل ما نستورد bot.py)."""
    saved = _read()
    for k, v in saved.items():
        os.environ[k] = v
    return len(saved)


def set_key(name: str, value: str) -> bool:
    """بيحفظ (أو بيمسح إذا القيمة فاضية) مفتاح بأي اسم مسموح، وبيركّبو فوراً."""
    name = str(name or "").strip().upper()
    if not allowed(name):
        return False
    saved = _read()
    v = clean(value)
    if v:
        saved[name] = v
        os.environ[name] = v
    else:
        saved.pop(name, None)
        os.environ.pop(name, None)
    _write(saved)
    return True


def status() -> List[Dict[str, object]]:
    """حالة كل مفتاح للعرض بدون القيمة الكاملة أبداً."""
    saved = _read()
    out = []
    known = {k for k, _ in KEY_FIELDS}
    for k, label in KEY_FIELDS + tuple((k, k) for k in sorted(saved) if k not in known):
        v = saved.get(k) or os.environ.get(k, "").strip()
        masked = ("…" + v[-4:]) if len(v) > 8 else ("•" * len(v))
        out.append({"env": k, "label": label, "set": bool(v), "masked": masked if v else "",
                    "source": "app" if k in saved else ("env" if v else "")})
    return out
