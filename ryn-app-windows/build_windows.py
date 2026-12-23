"""بيبني Ryn لويندوز (مجلد جاهز + zip) باستعمال PyInstaller.
التشغيل (على ويندوز):  python ryn-app-windows/build_windows.py
قبلها: حط llama-server.exe (وملفاته) بمجلد ryn-app-windows/bin  (الـ workflow بينزّلها لحاله).
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SEP = ";" if os.name == "nt" else ":"

DATA = [  # ملفات بيقراها البرنامج وقت التشغيل
    ("ryn_ultra.html", "."), ("ryn_memory.js", "."), ("ryn_models.json", "."),
    ("voice", "voice"), ("audit", "audit"), ("knowledge", "knowledge"), ("docs", "docs"),
]
HIDDEN = ["bot", "webapp", "ryn_code", "ryn_local", "ryn_app", "ryn_ultra", "ryn_engineer", "ryn_edits", "ryn_guard",
          "ryn_ai_stack", "tts_engine", "filegen", "github_intent_control", "_flask_compat"]
COLLECT = ["google.genai", "flask_sock", "edge_tts", "gtts", "webview"]


def main() -> int:
    import PyInstaller.__main__ as pyi
    args = [os.path.join(HERE, "main.py"), "--name", "Ryn", "--noconfirm", "--clean", "--windowed", "--onedir",
            "--paths", ROOT, "--distpath", os.path.join(ROOT, "dist"), "--workpath", os.path.join(ROOT, "build"),
            "--specpath", os.path.join(ROOT, "build")]
    for src, dst in DATA:
        p = os.path.join(ROOT, src)
        if os.path.exists(p):
            args += ["--add-data", p + SEP + dst]
    for h in HIDDEN:
        args += ["--hidden-import", h]
    for c in COLLECT:
        args += ["--collect-all", c]
    pyi.run(args)
    out = os.path.join(ROOT, "dist", "Ryn")
    bin_src = os.path.join(HERE, "bin")
    if os.path.isdir(bin_src):
        shutil.copytree(bin_src, os.path.join(out, "bin"), dirs_exist_ok=True)
    else:
        print("تنبيه: ما في ryn-app-windows/bin — البرنامج رح يشتغل بس النماذج المحلية بدها llama-server.exe")
    shutil.make_archive(os.path.join(ROOT, "dist", "Ryn-windows"), "zip", os.path.join(ROOT, "dist"), "Ryn")
    print("جاهز:", os.path.join(ROOT, "dist", "Ryn-windows.zip"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
