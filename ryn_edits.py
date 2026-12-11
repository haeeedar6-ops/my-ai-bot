"""ryn_edits.py — النموذج بيحدد "شو بدو يعدّل" والمحرّك بيبني الباتش الدقيق من النص الأصلي.

المشكلة اللي حلّها: نماذج مجانية كتير بتفشل بكتابة SEARCH/REPLACE مطابق حرفياً للأصل (بتنسخ غلط، أو بتختار نص
بيتكرر بالملف، أو بتنسى علامة النهاية). هون النموذج ما بينسخ ولا حرف من الأصل. بيكتب وسوم عالية المستوى:

    <ryn_edit file="server.js" commit="وصف التعديل">
      <replace function="getJwtSecret"> ...الدالة الجديدة كاملة... </replace>
      <replace route="POST /api/auth/login"> ...المسار الجديد كامل... </replace>
      <replace lines="const app = express();" occurrence="1"> ...كود جديد... </replace>
      <insert_after function="verifyToken"> ... </insert_after>
      <insert_before lines="module.exports = app;"> ... </insert_before>
      <delete function="oldHelper"/>
    </ryn_edit>

والمحرّك:
  1) بيلاقي الهدف بالنص الأصلي (دوال/مسارات JS، دوال/كلاسات بايثون عبر ast، أو أسطر مطابقة بغض النظر عن المسافات)،
  2) بيحل الغموض (لو الهدف بيتكرر بيرجّع خطأ واضح يطلب occurrence)،
  3) بيعدّل المسافات البادئة، وبيبني SEARCH مطابق حرفياً وفريد (بيزيد أسطر سياق لو لزم)،
  4) بيتأكد بتطبيق الباتش تسلسلياً إنو بيعطي نفس الملف النهائي،
  5) بيطلّع <github_patch> + diff مقروء + الملف الكامل بعد التعديل (إذا مو طويل).
"""
from __future__ import annotations

import ast
import difflib
import re
import textwrap
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


class EditError(Exception):
    """خطأ بتعليمات التعديل. الرسالة بالإنجليزي لأنها بترجع للنموذج ليصلّحها."""


# ---------------------------------------------------------------------------
# أدوات نص
# ---------------------------------------------------------------------------
def balanced(text: str, i: int, open_ch: str = "(", close_ch: str = ")") -> Tuple[Optional[str], int]:
    """نص ما بين القوسين بدءاً من فهرس قوس الفتح (بيتجاهل النصوص والتعليقات)."""
    depth, j, n, q = 0, i, len(text), None
    while j < n:
        ch = text[j]
        if q:
            if ch == "\\":
                j += 2
                continue
            if ch == q:
                q = None
        elif ch in "'\"`":
            q = ch
        elif text.startswith("//", j):
            k = text.find("\n", j)
            j = n if k < 0 else k
            continue
        elif text.startswith("/*", j):
            k = text.find("*/", j + 2)
            j = n if k < 0 else k + 2
            continue
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[i + 1:j], j + 1
        j += 1
    return None, n


def _stmt_end(src: str, j: int) -> int:
    """نهاية جملة JS تبدأ من j (بتفهم الأقواس والنصوص و; والسطر الجديد بلا فاصلة منقوطة)."""
    depth, q, i, n = 0, None, j, len(src)
    while i < n:
        ch = src[i]
        if q:
            if ch == "\\":
                i += 2
                continue
            if ch == q:
                q = None
        elif ch in "'\"`":
            q = ch
        elif src.startswith("//", i):
            k = src.find("\n", i)
            i = n if k < 0 else k
            continue
        elif src.startswith("/*", i):
            k = src.find("*/", i + 2)
            i = n if k < 0 else k + 2
            continue
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == ";" and depth <= 0:
            return i + 1
        elif ch == "\n" and depth <= 0:
            prev = src[j:i].rstrip()
            nxt = src[i + 1:].lstrip()[:1]
            if prev and prev[-1] not in "=>,+-*/&|?:(" and nxt not in ".?:+-*/&|,":
                return i
        i += 1
    return n


def _line_start(src: str, pos: int) -> int:
    return src.rfind("\n", 0, pos) + 1


def _line_no(src: str, pos: int) -> int:
    return src.count("\n", 0, pos) + 1


def _indent_at(src: str, pos: int) -> str:
    ls = _line_start(src, pos)
    m = re.match(r"[ \t]*", src[ls:])
    return m.group(0) if m else ""


def _reindent(code: str, indent: str) -> str:
    code = textwrap.dedent(code.strip("\n"))
    return "\n".join((indent + ln) if ln.strip() else ln for ln in code.split("\n"))


def _clean_body(body: Optional[str]) -> str:
    b = (body or "").replace("\r\n", "\n")
    b = b.strip("\n")
    m = re.match(r"^\s*```[\w+#.\-]*[ \t]*\n(.*?)\n[ \t]*```\s*$", b, re.S)
    if m:
        b = m.group(1)
    return b


# ---------------------------------------------------------------------------
# تحديد الأهداف
# ---------------------------------------------------------------------------
def js_function_spans(src: str, name: str) -> List[Tuple[int, int]]:
    spans: List[Tuple[int, int]] = []
    decl = re.compile(r"(?m)^[ \t]*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*%s\s*\(" % re.escape(name))
    for m in decl.finditer(src):
        params, after = balanced(src, m.end() - 1)
        brace = src.find("{", after) if params is not None else -1
        if brace < 0:
            continue
        body, end = balanced(src, brace, "{", "}")
        if body is not None:
            spans.append((m.start(), end))
    var = re.compile(r"(?m)^[ \t]*(?:export\s+)?(?:const|let|var)\s+%s\s*(?::[^=\n]+)?=\s*" % re.escape(name))
    for m in var.finditer(src):
        if re.match(r"(?:async\s*)?(?:function\b|\(|[A-Za-z_$][\w$]*\s*=>)", src[m.end():m.end() + 40]):
            spans.append((m.start(), _stmt_end(src, m.end())))
    if not spans:   # دالة داخل class
        meth = re.compile(r"(?m)^[ \t]+(?:static\s+)?(?:async\s+)?%s\s*\(" % re.escape(name))
        for m in meth.finditer(src):
            params, after = balanced(src, m.end() - 1)
            rest = src[after:after + 4].lstrip() if params is not None else ""
            brace = src.find("{", after) if rest.startswith("{") else -1
            if brace >= 0:
                body, end = balanced(src, brace, "{", "}")
                if body is not None:
                    spans.append((m.start(), end))
    return sorted(set(spans))


def js_route_spans(src: str, method: str, path: str) -> List[Tuple[int, int]]:
    rx = re.compile(r"(?m)^[ \t]*(?:app|router)\.%s\(\s*(['\"`])%s\1" % (re.escape(method.lower()), re.escape(path)))
    spans = []
    for m in rx.finditer(src):
        args, after = balanced(src, src.index("(", m.start()))
        if args is None:
            continue
        if src[after:after + 1] == ";":
            after += 1
        spans.append((m.start(), after))
    return spans


def list_js_routes(src: str) -> List[str]:
    return ["%s %s" % (m.group(1).upper(), m.group(3)) for m in
            re.finditer(r"\b(?:app|router)\.(get|post|put|patch|delete|all)\(\s*(['\"`])([^'\"`]+)\2", src)]


def list_js_functions(src: str) -> List[str]:
    names = re.findall(r"(?m)^[ \t]*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(", src)
    names += re.findall(r"(?m)^[ \t]*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:function\b|\()", src)
    return list(dict.fromkeys(names))


def _py_defs(src: str):
    tree = ast.parse(src)
    lines = src.split("\n")
    offs, acc = [], 0
    for ln in lines:
        offs.append(acc)
        acc += len(ln) + 1
    out = []

    def visit(body, prefix):
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                q = prefix + n.name
                first = min([d.lineno for d in n.decorator_list] + [n.lineno])
                start = offs[first - 1]
                end = offs[n.end_lineno - 1] + len(lines[n.end_lineno - 1])
                out.append((q, n.name, start, end))
                if isinstance(n, ast.ClassDef):
                    visit(n.body, q + ".")
    visit(tree.body, "")
    return out


def py_function_spans(src: str, target: str) -> List[Tuple[int, int]]:
    defs = _py_defs(src)
    exact = [(s, e) for q, n, s, e in defs if q == target]
    return exact or [(s, e) for q, n, s, e in defs if n == target]


def list_py_functions(src: str) -> List[str]:
    try:
        return [q for q, _n, _s, _e in _py_defs(src)]
    except SyntaxError:
        return []


def line_spans(src: str, target: str) -> List[Tuple[int, int]]:
    want = [x.strip() for x in target.replace("\r\n", "\n").split("\n") if x.strip()]
    if not want:
        return []
    lines = src.split("\n")
    stripped = [x.strip() for x in lines]
    offs, acc = [], 0
    for ln in lines:
        offs.append(acc)
        acc += len(ln) + 1
    out = []
    for i in range(len(lines) - len(want) + 1):
        if stripped[i:i + len(want)] == want:
            out.append((offs[i], offs[i + len(want) - 1] + len(lines[i + len(want) - 1])))
    return out


def range_spans(src: str, first: str, last: str) -> List[Tuple[int, int]]:
    lines = src.split("\n")
    offs, acc = [], 0
    for ln in lines:
        offs.append(acc)
        acc += len(ln) + 1
    f, l = first.strip(), last.strip()
    out = []
    for i, ln in enumerate(lines):
        if ln.strip().startswith(f):
            for j in range(i, len(lines)):
                if lines[j].strip().endswith(l):
                    out.append((offs[i], offs[j] + len(lines[j])))
                    break
    return out


# ---------------------------------------------------------------------------
# التعليمات
# ---------------------------------------------------------------------------
@dataclass
class Op:
    kind: str
    attrs: Dict[str, str]
    body: Optional[str]


@dataclass
class EditSpec:
    file: str
    commit: str
    ops: List[Op]
    closed: bool


_BLOCK_RE = re.compile(r"<ryn_edit\b([^>]*)>(.*?)(</ryn_edit>|\Z)", re.S | re.I)
_OP_RE = re.compile(r"<(replace|insert_after|insert_before|delete)\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*?)\s*(?:/>|>(.*?)</\1\s*>)", re.S | re.I)
_ATTR_RE = re.compile(r"([A-Za-z_]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.S)


def _attrs(s: str) -> Dict[str, str]:
    return {m.group(1).lower(): (m.group(2) if m.group(2) is not None else m.group(3)) for m in _ATTR_RE.finditer(s or "")}


def parse_edits(ans: str) -> List[Tuple[EditSpec, Tuple[int, int]]]:
    out = []
    for m in _BLOCK_RE.finditer(ans or ""):
        at = _attrs(m.group(1))
        ops = [Op(o.group(1).lower(), _attrs(o.group(2)), None if o.group(3) is None else _clean_body(o.group(3)))
               for o in _OP_RE.finditer(m.group(2))]
        out.append((EditSpec(at.get("file", ""), at.get("commit", "Update " + at.get("file", "file")), ops, bool(m.group(3))), m.span()))
    return out


# ---------------------------------------------------------------------------
# ترجمة التعليمات إلى استبدالات على النص الأصلي
# ---------------------------------------------------------------------------
def _resolve(src: str, op: Op, lang: str) -> Tuple[int, int, bool]:
    """(بداية، نهاية، هل الهدف دالة/مسار). بيرمي EditError برسالة واضحة."""
    a = op.attrs
    is_struct = False
    desc = ""
    if a.get("function") or a.get("class"):
        name = (a.get("function") or a.get("class")).strip()
        desc = 'function "%s"' % name
        is_struct = True
        try:
            spans = py_function_spans(src, name) if lang == "python" else js_function_spans(src, name)
        except SyntaxError as e:
            raise EditError("the original Python file has a syntax error (line %s), so I cannot locate %s" % (e.lineno, desc))
        if not spans:
            seen = list_py_functions(src) if lang == "python" else list_js_functions(src)
            raise EditError('%s was not found. Functions I can see: %s' % (desc, ", ".join(seen[:15]) or "none"))
    elif a.get("route"):
        parts = a["route"].strip().split(None, 1)
        if len(parts) != 2:
            raise EditError('route must look like route="POST /api/path", got "%s"' % a["route"])
        desc = 'route "%s %s"' % (parts[0].upper(), parts[1])
        is_struct = True
        spans = js_route_spans(src, parts[0], parts[1])
        if not spans:
            raise EditError('%s was not found. Routes I can see: %s' % (desc, ", ".join(list_js_routes(src)[:15]) or "none"))
    elif a.get("from") and a.get("to"):
        desc = 'range from "%s" to "%s"' % (a["from"][:40], a["to"][:40])
        spans = range_spans(src, a["from"], a["to"])
        if not spans:
            raise EditError("%s was not found (compared ignoring indentation). Copy the first and last line exactly." % desc)
    elif a.get("lines"):
        desc = 'lines "%s"' % a["lines"].strip().split("\n")[0][:60]
        spans = line_spans(src, a["lines"])
        if not spans:
            raise EditError("%s were not found in the file (compared ignoring indentation). Copy them exactly from the original." % desc)
    else:
        raise EditError("<%s> needs one of: function=, route=, lines= (or from= and to=)" % op.kind)
    occ = a.get("occurrence")
    if len(spans) > 1 and not occ:
        where = ", ".join(str(_line_no(src, s)) for s, _e in spans[:6])
        raise EditError('%s matches %d places (lines %s). Add occurrence="K" (1-based) or target something more specific.' % (desc, len(spans), where))
    if occ:
        try:
            k = int(occ)
        except ValueError:
            raise EditError('occurrence must be a number, got "%s"' % occ)
        if not 1 <= k <= len(spans):
            raise EditError('%s has only %d match(es); occurrence="%s" is out of range' % (desc, len(spans), occ))
        s, e = spans[k - 1]
    else:
        s, e = spans[0]
    return s, e, is_struct


def _extend_over_comments(src: str, start: int) -> int:
    ls = _line_start(src, start)
    while ls > 0:
        prev_start = _line_start(src, ls - 1)
        line = src[prev_start:ls - 1].strip()
        if line.startswith(("//", "/*", "*", "*/", "#")):
            ls = prev_start
        else:
            break
    return ls


@dataclass
class Compiled:
    path: str
    commit: str
    pairs: List[Tuple[str, str]]
    original: str
    new_text: str
    diff: str = ""
    n_ops: int = 0


def compile_spec(spec: EditSpec, original: str, lang: str = "") -> Compiled:
    if not spec.ops:
        raise EditError("<ryn_edit> has no operations; use <replace>, <insert_after>, <insert_before> or <delete>")
    edits: List[Tuple[int, int, str]] = []
    for op in spec.ops:
        s, e, struct = _resolve(original, op, lang)
        new = op.body
        if op.kind != "delete" and not (new or "").strip():
            raise EditError("<%s> has an empty body" % op.kind)
        if op.kind == "replace":
            if struct and new.lstrip().startswith(("/**", "/*", "//", "#")):
                s = _extend_over_comments(original, s)
            edits.append((s, e, _reindent(new, _indent_at(original, s))))
        elif op.kind == "insert_after":
            gap = "\n\n" if struct else "\n"
            edits.append((s, e, original[s:e] + gap + _reindent(new, _indent_at(original, s))))
        elif op.kind == "insert_before":
            gap = "\n\n" if struct else "\n"
            edits.append((s, e, _reindent(new, _indent_at(original, s)) + gap + original[s:e]))
        else:   # delete
            k = 0
            while e < len(original) and original[e] == "\n" and k < 2:
                e += 1
                k += 1
            edits.append((s, e, ""))
    edits.sort(key=lambda x: (x[0], x[1]))
    for (s1, e1, _r1), (s2, e2, _r2) in zip(edits, edits[1:]):
        if s2 < e1:
            raise EditError("two operations touch the same code (around line %d); merge them into one" % _line_no(original, s2))
    new_text = original
    for s, e, r in reversed(edits):
        new_text = new_text[:s] + r + new_text[e:]

    pairs: List[Tuple[str, str]] = []
    for s, e, r in reversed(edits):   # من تحت لفوق: سياق الأعلى ما بيتأثر بتعديلات الأسفل
        search, repl = original[s:e], r
        k = 0
        while original.count(search) > 1 and k < 8:
            k += 1
            ps = s
            for _ in range(k):
                ps = _line_start(original, max(ps - 1, 0)) if ps > 0 else 0
            search, repl = original[ps:e], original[ps:s] + r
        if original.count(search) != 1:
            raise EditError("I could not make the edit near line %d unique; target a more specific function or lines" % _line_no(original, s))
        pairs.append((search, repl))
    cur = original   # فحص ذاتي: تطبيق الباتش تسلسلياً لازم يعطي نفس الملف
    for search, repl in pairs:
        if cur.count(search) != 1:
            raise EditError("internal check failed while ordering the edits; use fewer or simpler operations")
        cur = cur.replace(search, repl, 1)
    if cur != new_text:
        raise EditError("internal check failed: the generated patch does not reproduce the edited file")
    diff = "".join(difflib.unified_diff(original.splitlines(True), new_text.splitlines(True),
                                        "a/" + spec.file, "b/" + spec.file, n=2))
    return Compiled(spec.file, spec.commit, pairs, original, new_text, diff, len(spec.ops))


def render(c: Compiled, lang: str = "", max_full_lines: int = 600) -> str:
    parts = ['<github_patch path="%s" commit="%s">' % (c.path, c.commit.replace('"', "'"))]
    for search, repl in pairs_in_order(c):
        parts.append("<<<< SEARCH\n%s\n====\n%s\n>>>> REPLACE" % (search, repl))
    parts.append("</github_patch>")
    out = "\n".join(parts)
    if c.diff.strip():
        out += "\n\n**التعديل (diff):**\n```diff\n%s\n```" % c.diff.rstrip("\n")
    if c.new_text.count("\n") + 1 <= max_full_lines and lang:
        out += "\n\n**الملف كامل بعد التعديل (`%s`):**\n```%s\n%s\n```" % (c.path, lang, c.new_text.rstrip("\n"))
    return out


def pairs_in_order(c: Compiled) -> List[Tuple[str, str]]:
    return c.pairs


# ---------------------------------------------------------------------------
# الدخول من المحرّك
# ---------------------------------------------------------------------------
_EXT_LANG = {"js": "js", "mjs": "js", "cjs": "js", "py": "python", "json": "json", "sh": "bash", "ts": "ts", "html": "html", "css": "css"}


def _lang(path: str) -> str:
    return _EXT_LANG.get(path.rsplit(".", 1)[-1].lower(), "") if "." in path else ""


def resolve_path(file: str, ctx: str) -> str:
    """لو السياق فيو مسار كامل ينتهي باسم الملف (my-ai-bot-main/server.js) منستعملو."""
    best = file
    for m in re.finditer(r"[\w.\-]+(?:/[\w.\-]+)*/" + re.escape(file.lstrip("./")) + r"\b", ctx or ""):
        if len(m.group(0)) > len(best):
            best = m.group(0)
    return best


_FENCE = re.compile(r"```[A-Za-z0-9_+#.\-]*[ \t]*\n(.*?)(?:```|\Z)", re.S)


def pick_original(spec: EditSpec, ctx: str, lang: str) -> str:
    """بيختار نص الملف الأصلي من المحادثة: الكتلة اللي بتحل أكتر عدد من أهداف التعديل."""
    ctx = (ctx or "").replace("\r\n", "\n")
    base = spec.file.rsplit("/", 1)[-1]
    cands = []
    for m in _FENCE.finditer(ctx):
        cands.append((m.group(1), ctx[max(0, m.start() - 200):m.start()]))
    cands.reverse()          # الأحدث أول: عند التعادل بنفضّل آخر نسخة من الملف بالمحادثة
    cands.append((ctx, ""))
    best, best_score = None, 0.0
    for code, before in cands:
        score = 0.0
        for op in spec.ops:
            try:
                _resolve(code, op, lang)
                score += 1
            except EditError as e:
                if "matches" in str(e):    # موجود بس بيتكرر: بيحسب كحل جزئي
                    score += 0.7
            except Exception:  # noqa: BLE001
                pass
        if score and (base in before or base in code[:200]):
            score += 0.5
        if score > best_score:
            best, best_score = code, score
    if best is None:
        # ما انحلّ ولا هدف: لو الملف موجود بالمحادثة بنرجّع أفضل مرشّح عشان رسالة الخطأ تعدّد الموجود فعلاً
        named = [code for code, before in cands[:-1] if base and (base in before or base in code[:200])]
        pick = named[0] if named else None
        if pick is None:
            raise EditError('the file "%s" (or the functions/lines you target) is not in this conversation, so I cannot edit it. '
                            "Tell the user you cannot see it and ask them to send it." % spec.file)
        return pick
    return best


def compile_edits(ans: str, ctx: str, max_full_lines: int = 600) -> Tuple[str, List[str], int]:
    """بيستبدل كل <ryn_edit> بباتش مبني ومتحقق منو. (الجواب الجديد، مشاكل "edit:"، عدد اللي انبنوا)."""
    issues: List[str] = []
    done = 0
    blocks = parse_edits(ans)
    if not blocks:
        return ans, issues, 0
    out, pos = [], 0
    for spec, (a, b) in blocks:
        out.append(ans[pos:a])
        pos = b
        raw = ans[a:b]
        if not spec.closed:
            issues.append("edit: <ryn_edit file=\"%s\"> is not closed with </ryn_edit>" % spec.file)
            out.append(raw)
            continue
        lang = _lang(spec.file)
        try:
            original = pick_original(spec, ctx, lang)
            comp = compile_spec(spec, original, lang)
            comp.path = resolve_path(spec.file, ctx)
            comp.diff = comp.diff.replace("a/" + spec.file, "a/" + comp.path).replace("b/" + spec.file, "b/" + comp.path)
            out.append(render(comp, lang, max_full_lines))
            done += 1
        except EditError as e:
            issues.append("edit: %s: %s" % (spec.file or "?", e))
            out.append(raw)
    out.append(ans[pos:])
    return "".join(out), issues, done
