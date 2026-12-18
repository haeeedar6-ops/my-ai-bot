"""local_models.py — تشغيل ملفات GGUF بدون إنترنت عن طريق llama-server (من llama.cpp).

- حط ملفات .gguf بمجلد models/ (أو غيّرو بـ RYN_MODELS_DIR).
- حط llama-server بمجلد llama/ (أو غيّرو بـ RYN_LLAMA_SERVER).
- نموذج واحد بس بالرام بنفس الوقت: لما يتغيّر المطلوب بينطفي القديم وبيشتغل الجديد.
"""
import atexit
import glob
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
from typing import Dict, List, Optional

ROOT = os.path.dirname(os.path.abspath(__file__))
LABELS = {"qwen": "Qwen2.5 Coder 1.5B", "deepseek": "DeepSeek Coder 6.7B", "smollm": "SmolLM2 1.7B"}
_lock = threading.RLock()
_proc: Optional[subprocess.Popen] = None
_loaded = ""
# بدون بروكسي: الاتصال محلي بس
_http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def models_dir() -> str:
    return os.environ.get("RYN_MODELS_DIR") or os.path.join(ROOT, "models")


def server_exe() -> str:
    env = os.environ.get("RYN_LLAMA_SERVER")
    if env:
        return env if os.path.isfile(env) else ""
    for name in ("llama-server.exe", "llama-server"):
        p = os.path.join(ROOT, "llama", name)
        if os.path.isfile(p):
            return p
    return shutil.which("llama-server") or ""


def scan() -> Dict[str, str]:
    """{المعرّف: مسار الملف}. الملفات المعروفة بتاخد معرّف ثابت، والباقي باسم الملف."""
    out: Dict[str, str] = {}
    for path in sorted(glob.glob(os.path.join(models_dir(), "*.gguf"))):
        stem = os.path.splitext(os.path.basename(path))[0]
        role = next((r for r in LABELS if r in stem.lower()), stem.lower())
        out[role if role not in out else stem.lower()] = path
    return out


def available() -> bool:
    return bool(server_exe() and scan())


def context_size() -> int:
    try:
        return max(1024, int(os.environ.get("RYN_LOCAL_CTX", "4096")))
    except ValueError:
        return 4096


def _port() -> int:
    return int(os.environ.get("RYN_LOCAL_PORT", "8081"))


def stop() -> None:
    global _proc, _loaded
    with _lock:
        if _proc and _proc.poll() is None:
            _proc.terminate()
            try:
                _proc.wait(10)
            except subprocess.TimeoutExpired:
                _proc.kill()
        _proc, _loaded = None, ""


atexit.register(stop)


def _ensure(path: str) -> None:
    global _proc, _loaded
    if _loaded == path and _proc and _proc.poll() is None:
        return
    stop()
    exe = server_exe()
    if not exe:
        raise RuntimeError("llama-server مو موجود بمجلد llama")
    logfile = os.path.join(tempfile.gettempdir(), "ryn_llama.log")
    cmd = [exe, "-m", path, "--host", "127.0.0.1", "--port", str(_port()), "-c", str(context_size())]
    if os.environ.get("RYN_LOW_MEM", "1") == "1":
        # توفير ذاكرة (فكرة AirLLM): الملف بيضل على القرص (mmap هو الافتراضي) وبينقرا وقت الحاجة
        cmd += ["--no-repack",        # ما نعمل نسخة تانية من الأوزان بالرام
                "--no-warmup",        # ما نقرا النموذج كلو عند التشغيل
                "--cache-ram", "0",   # بدون كاش إضافي (الافتراضي 8 جيجا)
                "-b", "256", "-ub", "128"]
    with open(logfile, "wb") as f:
        _proc = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT)
    end = time.time() + 600
    while time.time() < end:
        if _proc.poll() is not None:
            raise RuntimeError("llama-server وقف (غالباً الرام ما بتكفي). التفاصيل: " + logfile)
        try:
            with _http.open("http://127.0.0.1:%d/health" % _port(), timeout=3) as r:
                if r.status == 200:
                    _loaded = path
                    return
        except OSError:
            time.sleep(1)
    stop()
    raise RuntimeError("النموذج طوّل كتير بالتحميل")


def chat(role: str, messages: List[dict], max_tokens: int = 1024) -> str:
    path = scan().get(role)
    if not path:
        raise RuntimeError("ملف النموذج مو موجود: " + role)
    with _lock:   # طلب واحد كل مرة
        _ensure(path)
        body = json.dumps({"messages": messages, "max_tokens": max_tokens, "temperature": 0.2}).encode("utf-8")
        req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % _port(), data=body,
                                     headers={"Content-Type": "application/json"})
        with _http.open(req, timeout=900) as r:
            data = json.load(r)
    return (data["choices"][0]["message"].get("content") or "").strip()
