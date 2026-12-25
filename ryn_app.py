"""ryn_app.py — نقطة التشغيل المشتركة لتطبيقي ويندوز وأندرويد.

بيشغّل نفس موقع Ryn كسيرفر محلي على 127.0.0.1 (بدون تسجيل دخول، ومن نفس الجهاز بس)،
والواجهة بتنفتح فوقو: pywebview على ويندوز، وWebView على أندرويد.
النماذج المحلية بتشتغل عبر llama-server (ryn_local.py)، وGemini بيتدخّل للإنترنت أو عند الفشل.

متغيرات البيئة يلي بيضبطها (الموقع العادي على Render ما بيتأثر لأنها مو مفعّلة هناك):
  RYN_APP_MODE=1  ·  RYN_DATA_DIR  ·  RYN_MODELS_JSON  ·  RYN_LLAMA_SERVER  ·  RYN_MODELS_DIR (اختياري)
"""
import importlib
import json
import logging
import os
import shutil
import sys
import threading
import time
import urllib.request
from typing import Any, Dict, Optional

log = logging.getLogger("ryn.app")

# بورت ثابت: المحادثات محفوظة بالمتصفح الداخلي حسب العنوان (localStorage)، فلو تغيّر البورت بتضيع المحادثات
DEFAULT_PORT = 47831


def resource_dir() -> str:
    """مجلد ملفات المشروع: داخل PyInstaller هو _MEIPASS، وغير هيك مجلد هالملف."""
    return getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))


def read_saved_key(data_dir: str) -> str:
    """مفتاح Gemini المحفوظ من العدادات (ryn_code_settings.json)."""
    try:
        with open(os.path.join(data_dir, "ryn_code_settings.json"), "r", encoding="utf-8") as f:
            return str(json.load(f).get("gemini_api_key") or "").strip()
    except Exception:
        return ""


def prepare_env(data_dir: str, llama_server: str = "", models_dir: str = "") -> Dict[str, str]:
    """بيجهّز البيئة قبل ما نستورد bot.py. بيرجّع القيم يلي ضبطها (للاختبار والعرض)."""
    os.makedirs(data_dir, exist_ok=True)
    # سجل النماذج لازم يكون بمكان قابل للكتابة (مو داخل مجلد التثبيت)
    registry = os.path.join(data_dir, "ryn_models.json")
    if not os.path.isfile(registry):
        src = os.path.join(resource_dir(), "ryn_models.json")
        if os.path.isfile(src):
            shutil.copyfile(src, registry)
    env = {
        "RYN_APP_MODE": "1",
        "RYN_LOCAL": "0",                # النماذج المحلية مطفية بالتطبيقين
        "RYN_DATA_DIR": data_dir,
        "RYN_MODELS_JSON": registry,
        "WEB_SECURE_COOKIE": "0",       # http محلي
    }
    if llama_server:
        env["RYN_LLAMA_SERVER"] = llama_server
    if models_dir:
        env["RYN_MODELS_DIR"] = models_dir
    os.environ.update(env)
    try:
        import ryn_keys
        ryn_keys.apply()                 # مفاتيح الخدمات الإضافية المحفوظة بالتطبيق
    except Exception:
        log.warning("ryn_app: ما قدرت أركّب المفاتيح المحفوظة")
    key = read_saved_key(data_dir)
    if key and not os.environ.get("GEMINI_API_KEY", "").strip():
        os.environ["GEMINI_API_KEY"] = key
        env["GEMINI_API_KEY"] = "(من الإعدادات)"
    return env


class ServerHandle:
    def __init__(self, srv, thread, port: int):
        self._srv, self._thread, self.port = srv, thread, port

    @property
    def url(self) -> str:
        return "http://127.0.0.1:%d/" % self.port

    def stop(self) -> None:
        try:
            self._srv.shutdown()
        except Exception:
            pass
        try:
            import ryn_local
            ryn_local.RUNTIME.stop()      # بيسكّر llama-server
        except Exception:
            pass


def wait_ready(port: int, timeout: float = 90.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/me" % port, timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def is_ryn_running(port: int) -> bool:
    """في نسخة Ryn شغّالة أصلاً على هالبورت؟ (لتجنّب تشغيل نسختين)"""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/me" % port, timeout=1.5) as r:
            return bool(json.loads(r.read()).get("app"))
    except Exception:
        return False


def start_server(port: int = 0, app_module: str = "bot") -> ServerHandle:
    """بيشغّل السيرفر المحلي بخيط خلفي. port=0 يعني أي بورت فاضي، وإذا البورت المطلوب مشغول بيجرّب أي بورت."""
    from werkzeug.serving import make_server
    mod = importlib.import_module(app_module)
    try:
        srv = make_server("127.0.0.1", port, mod.app, threaded=True)
    except OSError:
        log.warning("البورت %s مشغول، بجرّب بورت تاني", port)
        srv = make_server("127.0.0.1", 0, mod.app, threaded=True)
    th = threading.Thread(target=srv.serve_forever, name="ryn-server", daemon=True)
    th.start()
    handle = ServerHandle(srv, th, srv.server_port)
    if not wait_ready(handle.port):
        handle.stop()
        raise RuntimeError("السيرفر المحلي ما جاوب")
    log.info("Ryn app server on %s", handle.url)
    return handle


def start(data_dir: str, llama_server: str = "", models_dir: str = "", port: int = DEFAULT_PORT,
          app_module: str = "bot") -> ServerHandle:
    """اختصار: جهّز البيئة وشغّل السيرفر (بيستعملو ويندوز وأندرويد)."""
    prepare_env(data_dir, llama_server, models_dir)
    return start_server(port, app_module)
