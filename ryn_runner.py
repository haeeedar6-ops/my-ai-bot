"""ترمنال بايثون لتطبيقي Ryn: تشغيل كود بمهلة، وطلب كتابته أو تصليحه من Ryn code."""
import contextlib
import io
import re
import sys
import threading
import time
import traceback

# استيراد المكتبات المرفقة حتى يضمّها PyInstaller
for _name in ("requests", "bs4", "yaml", "rich", "PIL", "flask"):
    try:
        __import__(_name)
    except ImportError:
        pass

_lock = threading.Lock()


class _Timeout(BaseException):
    pass


def _no_input(*_a, **_k):
    raise RuntimeError("input() مو مدعومة بالترمنال: حط القيم بمتغيرات")


def run_python(code: str, timeout: float = 20.0) -> dict:
    with _lock:
        out = io.StringIO()
        end = time.monotonic() + timeout

        def trace(frame, event, arg):
            if time.monotonic() > end:
                raise _Timeout()
            return trace

        error = ""
        old = sys.gettrace()
        try:
            compiled = compile(code, "<ryn>", "exec")
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                sys.settrace(trace)
                try:
                    exec(compiled, {"__name__": "__main__", "input": _no_input})
                finally:
                    sys.settrace(old)
        except _Timeout:
            error = "انتهت المهلة (%d ثانية): غالباً في حلقة ما بتخلص" % timeout
        except SystemExit:
            pass
        except BaseException:  # noqa: BLE001
            error = traceback.format_exc(limit=8)
        return {"ok": not error, "output": out.getvalue()[-20000:], "error": error}


def write_or_fix(rc, bot, ask: str, code: str, error: str):
    prompt = ["اكتب كود python كامل بملف واحد ضمن ```python. بدون input(). للواجهات اكتب HTML كامل ضمن ```html."]
    if ask:
        prompt.append("الطلب: " + ask)
    if code:
        prompt.append("الكود الحالي:\n```\n%s\n```" % code)
    if error:
        prompt.append("صلّح هالخطأ وأعطيني الملف كامل:\n" + error[-3000:])
    types = bot.types
    answer, note = rc.ask([types.Content(role="user", parts=[types.Part(text="\n".join(prompt))])])
    blocks = re.findall(r"```[\w+-]*\n(.*?)```", answer, re.S)
    if not blocks:
        raise RuntimeError("النموذج ما رجّع كود: " + answer[:200])
    return max(blocks, key=len), note


PAGE = """<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>ترمنال Ryn</title>
<style>body{margin:0;padding:12px;background:#000;color:#eee;font-family:sans-serif}
textarea,pre,input,iframe{width:100%;box-sizing:border-box;background:#111;color:#eee;border:1px solid #333;border-radius:10px;padding:10px}
textarea,pre{direction:ltr;text-align:left;font-family:monospace}pre{white-space:pre-wrap;min-height:60px}
iframe{background:#fff;height:60vh}button,a{display:inline-block;margin:6px 0;padding:10px 14px;border:0;border-radius:10px;background:#2b3f8f;color:#fff;text-decoration:none}</style>
<a href="/">⬅️ رجوع</a><input id="ask" dir="auto" placeholder="شو بدك اكتب؟"><button id="write">✍️ اكتب</button>
<textarea id="code" rows="14" placeholder="الكود هون"></textarea>
<button id="run">▶️ شغّل</button> <button id="auto">🛠️ شغّل وصلّح</button> <button id="view">👁️ معاينة HTML</button>
<pre id="out"></pre><iframe id="frame" sandbox="allow-scripts" hidden></iframe>
<script>
const $=i=>document.getElementById(i),out=$('out');
async function post(u,b){const r=await fetch(u,{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'astra'},body:JSON.stringify(b)});const d=await r.json();if(!r.ok)throw new Error(d.error||r.status);return d}
async function run(){const d=await post('/api/terminal/run',{code:$('code').value});out.textContent=d.output+(d.error?'\\n'+d.error:'')||'✅ خلص بدون مخرجات';return d}
async function gen(error){out.textContent='⏳ Ryn عم يكتب...';const d=await post('/api/terminal/fix',{ask:$('ask').value,code:$('code').value,error:error||''});$('code').value=d.code;out.textContent=d.note}
function busy(f){return async()=>{document.querySelectorAll('button').forEach(x=>x.disabled=true);try{await f()}catch(e){out.textContent='❌ '+e.message}document.querySelectorAll('button').forEach(x=>x.disabled=false)}}
$('write').onclick=busy(()=>gen());
$('run').onclick=busy(run);
$('auto').onclick=busy(async()=>{for(let i=0;i<4;i++){const d=await run();if(d.ok){out.textContent='✅ اشتغل\\n'+d.output;return}if(i<3)await gen(d.error)}out.textContent+='\\n❌ ضل في خطأ بعد 3 محاولات'});
$('view').onclick=()=>{$('frame').hidden=false;$('frame').srcdoc=$('code').value};
</script></html>"""
