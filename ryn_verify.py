"""فحص كود Python قبل تسليمه: صياغة دائماً، وتشغيل فعلي بالتطبيقين فقط للكود الآمن، مع إصلاح تلقائي."""
import ast
import os
import re

import ryn_runner

ROUNDS = {"low": 1, "medium": 2, "high": 3}
SAFE = {"math", "random", "re", "json", "datetime", "collections", "itertools", "functools", "heapq",
        "bisect", "string", "statistics", "decimal", "fractions", "dataclasses", "typing", "enum"}
BAD_NAMES = {"open", "exec", "eval", "compile", "__import__", "getattr", "setattr", "delattr", "globals",
             "locals", "vars", "input", "breakpoint", "__builtins__", "os", "sys", "builtins",
             "modules", "subprocess"}
_BLOCK = re.compile(r"```(?:python|py)[ \t]*\n(.*?)```", re.S | re.I)


def can_run(code: str) -> bool:
    """فلتر محافظ: أي ملفات أو شبكة أو نظام = ما منشغّلو (مو صندوق عزل كامل)."""
    for n in ast.walk(ast.parse(code)):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or "?"]
            if any(m.split(".")[0] not in SAFE for m in mods) or any(a.name in BAD_NAMES for a in n.names):
                return False
        elif isinstance(n, ast.Name) and n.id in BAD_NAMES:
            return False
        elif isinstance(n, ast.Attribute) and (n.attr.startswith("__") and n.attr != "__init__" or n.attr in BAD_NAMES):
            return False
    return True


def check(code: str):
    """(الحالة، الخطأ): ran / syntax_only / fail."""
    try:
        compile(code, "<ryn>", "exec")
    except SyntaxError as e:
        return "fail", "SyntaxError line %s: %s" % (e.lineno, e.msg)
    if os.environ.get("RYN_APP_MODE") != "1" or not can_run(code):
        return "syntax_only", ""      # على سيرفر الموقع ما منشغّل كود أبداً
    r = ryn_runner.run_python(code, timeout=10)
    return ("ran", "") if r["ok"] else ("fail", r["error"])


def apply(rc, bot, contents, answer: str, note: str, progress=None):
    try:
        m = max(_BLOCK.finditer(answer), key=lambda x: len(x.group(1)), default=None)
        if m is None:
            return answer, note
        code = m.group(1)
        state, err = check(code)
        T = bot.types
        for _ in range(ROUNDS.get(rc.level(), 2)):
            if state != "fail":
                break
            if progress:
                progress("🛠️ شغّلت الكود وطلع خطأ، عم صلّحو...")
            ask = ("The python block failed. Return ONLY the full corrected file in one ```python block.\n"
                   "Error:\n%s\nCode:\n```python\n%s```" % (err[-2000:], code))
            fixed = rc.ask(list(contents) + [T.Content(role="user", parts=[T.Part(text=ask)])])[0]
            n = _BLOCK.search(fixed)
            if not n:
                break
            code = n.group(1)
            state, err = check(code)
        if code != m.group(1):
            answer = answer[:m.start(1)] + code + answer[m.end(1):]
        msg = {"ran": "✅ شغّلت كود Python وما طلع خطأ.",
               "syntax_only": "ℹ️ فحصت صياغة Python بس، ما شغّلتو.",
               "fail": "⚠️ كود Python لسا فيه خطأ: " + (err.strip().splitlines() or [""])[-1][:200]}[state]
        return answer.rstrip() + "\n\n" + msg + "\n", note
    except Exception:  # noqa: BLE001
        return answer, note       # الفحص ما بيضيّع الجواب
