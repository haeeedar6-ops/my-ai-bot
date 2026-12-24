"""بينسخ كود Ryn (بايثون + ملفات البيانات) لمجلد assets بمشروع أندرويد.
التشغيل (من جذر المشروع):  python ryn-app-android/sync_python.py
"""
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEST = os.environ.get("RYN_SYNC_DEST") or os.path.join(HERE, "app", "src", "main", "assets", "ryn")

SKIP_DIRS = {"tests", "ryn-app-windows", "ryn-app-android", ".github", ".git", "__pycache__", "dist", "build", "node_modules"}
SKIP_FILES = {"_worker.js", "server.js", "ryn_agent.py"}
KEEP_EXT = {".py", ".js", ".html", ".json", ".md", ".txt"}


def main() -> int:
    if os.path.isdir(DEST):
        shutil.rmtree(DEST)
    n = 0
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        rel = os.path.relpath(dirpath, ROOT)
        for f in files:
            if f in SKIP_FILES or os.path.splitext(f)[1].lower() not in KEEP_EXT:
                continue
            if rel == "." and f in ("README.md", "RELEASE_NOTES_ROADMAP.md", "RYN_ULTRA_ENHANCEMENTS.md", "requirements.txt"):
                continue
            out = os.path.join(DEST, "" if rel == "." else rel)
            os.makedirs(out, exist_ok=True)
            shutil.copyfile(os.path.join(dirpath, f), os.path.join(out, f))
            n += 1
    # بديل google-genai لأندرويد بس (اتصال مباشر بـ Gemini عبر requests)
    shutil.copytree(os.path.join(HERE, "shim", "google"), os.path.join(DEST, "google"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    print("نسخت %d ملف إلى %s" % (n, DEST))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
