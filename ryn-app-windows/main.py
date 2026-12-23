"""Ryn لويندوز: نافذة فوق السيرفر المحلي (نفس الموقع)، والنماذج المحلية عبر llama-server."""
import ctypes
import logging
import os
import sys
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = getattr(sys, "_MEIPASS", None) or os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import ryn_app  # noqa: E402

TITLE = "Ryn"


def data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "Ryn")


def app_folder() -> str:
    """مجلد البرنامج (جنب الـ exe، أو ryn-app-windows وقت التشغيل من الكود)."""
    return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else HERE


def llama_server_path() -> str:
    for name in ("llama-server.exe", "llama-server"):
        p = os.path.join(app_folder(), "bin", name)
        if os.path.isfile(p):
            return p
    return ""


def message_box(text: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(0, text, TITLE, 0x10)   # type: ignore[attr-defined]
    except Exception:
        print(text)


def fallback_window(url: str) -> None:
    """إذا pywebview/WebView2 مو متوفرين: بنفتح المتصفح، ونافذة صغيرة بتبقي البرنامج شغّال."""
    webbrowser.open(url)
    try:
        import tkinter as tk
        w = tk.Tk()
        w.title(TITLE)
        w.geometry("360x120")
        tk.Label(w, text="Ryn شغّال بالمتصفح.\nسكّر هالنافذة لإيقاف البرنامج.", font=("Segoe UI", 11), pady=24).pack()
        w.mainloop()
    except Exception:
        input("Ryn شغّال. اضغط Enter للإيقاف...")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    dd = data_dir()
    os.makedirs(dd, exist_ok=True)
    # نسخة تانية: بنفتح نافذة على الشغّالة بدل ما نشغّل سيرفر جديد
    if ryn_app.is_ryn_running(ryn_app.DEFAULT_PORT):
        handle, url = None, "http://127.0.0.1:%d/" % ryn_app.DEFAULT_PORT
    else:
        try:
            handle = ryn_app.start(dd, llama_server=llama_server_path())
        except Exception as e:  # noqa: BLE001
            message_box("تعذّر تشغيل Ryn:\n%s" % e)
            return 1
        url = handle.url
    if "--no-window" in argv:          # للاختبار
        print(url)
        if handle:
            handle.stop()
        return 0
    try:
        import webview
        webview.create_window(TITLE, url, width=1100, height=780, min_size=(420, 600))
        # private_mode=False + storage_path: عشان المحادثات والإعدادات تضل محفوظة بين المرات
        webview.start(private_mode=False, storage_path=os.path.join(dd, "webview"))
    except Exception as e:  # noqa: BLE001
        logging.warning("pywebview غير متاح (%s) — بفتح المتصفح", e)
        fallback_window(url)
    finally:
        if handle:
            handle.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
