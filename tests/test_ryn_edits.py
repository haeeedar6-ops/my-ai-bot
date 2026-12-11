"""اختبارات ryn_edits: بناء باتشات دقيقة من تعليمات <ryn_edit> بدل ما النموذج ينسخ SEARCH بإيده."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ryn_edits as R  # noqa: E402
import ryn_engineer as E  # noqa: E402

SRC = """const express = require('express');
const { verifyToken, getJwtSecret } = require('./middleware/auth');
const app = express();

/**
 * Old doc
 */
function helper(a, b) {
    return a + b;
}

const arrow = async (req, res) => {
    res.json({ ok: true });
};

const short = (x) => x * 2;

app.post('/api/login', (req, res) => {
    const token = jwt.sign(
        { user: 'u' },
        getJwtSecret(),
        { expiresIn: '7d' }
    );
    res.json({ token });
});

app.get('/api/a', (req, res) => res.send('a'));
app.get('/api/b', (req, res) => res.send('b'));

class Svc {
    async chat(message) {
        return message;
    }
}

module.exports = app;
"""

PY = '''import os

def helper(a):
    return a

class Svc:
    @staticmethod
    def chat(message):
        return message

    def other(self):
        return 1

@decorator
def top():
    return 2
'''


def spec(*ops, file="server.js", commit="c"):
    return R.EditSpec(file, commit, list(ops), True)


def op(kind, body=None, **attrs):
    return R.Op(kind, attrs, body)


def node_ok(code):
    node = shutil.which("node")
    if not node:
        return True
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "c.js")
        with open(p, "w", encoding="utf-8") as f:
            f.write(code)
        return subprocess.run([node, "--check", p], capture_output=True).returncode == 0


class TestLocators(unittest.TestCase):
    def test_js_function_forms(self):
        for name in ("helper", "arrow", "short", "chat"):
            self.assertEqual(len(R.js_function_spans(SRC, name)), 1, name)
        s, e = R.js_function_spans(SRC, "helper")[0]
        self.assertTrue(SRC[s:e].startswith("function helper") and SRC[s:e].endswith("}"))
        s, e = R.js_function_spans(SRC, "short")[0]
        self.assertEqual(SRC[s:e], "const short = (x) => x * 2;")
        s, e = R.js_function_spans(SRC, "arrow")[0]
        self.assertTrue(SRC[s:e].endswith("};"))

    def test_js_route(self):
        s, e = R.js_route_spans(SRC, "POST", "/api/login")[0]
        self.assertTrue(SRC[s:e].startswith("app.post('/api/login'") and SRC[s:e].endswith("});"))
        self.assertEqual(R.js_route_spans(SRC, "get", "/api/zzz"), [])

    def test_python_spans_with_decorators_and_methods(self):
        s, e = R.py_function_spans(PY, "Svc.chat")[0]
        self.assertTrue(PY[s:e].lstrip().startswith("@staticmethod") and PY[s:e].rstrip().endswith("return message"))
        s, e = R.py_function_spans(PY, "top")[0]
        self.assertTrue(PY[s:e].startswith("@decorator"))
        self.assertEqual(len(R.py_function_spans(PY, "other")), 1)   # اسم مجرد لدالة داخل كلاس
        self.assertIn("Svc.chat", R.list_py_functions(PY))

    def test_line_spans_ignore_indentation_and_support_multiline(self):
        self.assertEqual(len(R.line_spans(SRC, "const app = express();")), 1)
        self.assertEqual(len(R.line_spans(SRC, "{ user: 'u' },\ngetJwtSecret(),")), 1)
        self.assertEqual(R.line_spans(SRC, "not here"), [])


class TestCompile(unittest.TestCase):
    def compile(self, *ops, src=SRC, lang="js"):
        return R.compile_spec(spec(*ops), src, lang)

    def test_replace_function_keeps_rest_and_is_valid_js(self):
        c = self.compile(op("replace", "function helper(a, b) {\n  return Number(a) + Number(b);\n}", function="helper"))
        self.assertIn("Number(a) + Number(b)", c.new_text)
        self.assertIn("const short = (x) => x * 2;", c.new_text)
        self.assertTrue(node_ok(c.new_text))

    def test_replace_arrow_and_expression_arrow(self):
        c = self.compile(op("replace", "const short = (x) => x * 3;", function="short"),
                         op("replace", "const arrow = async (req, res) => {\n  res.json({ ok: 1 });\n};", function="arrow"))
        self.assertIn("x * 3", c.new_text)
        self.assertIn("ok: 1", c.new_text)
        self.assertTrue(node_ok(c.new_text))

    def test_replace_route_and_multiline_lines(self):
        c = self.compile(op("replace", "app.get('/api/a', (req, res) => res.send('A!'));", route="GET /api/a"),
                         op("replace", "        JWT_SECRET,", lines="getJwtSecret(),"))
        self.assertIn("res.send('A!')", c.new_text)
        self.assertIn("JWT_SECRET,", c.new_text)
        self.assertNotIn("getJwtSecret(),", c.new_text)
        c2 = self.compile(op("replace", "const token = signToken();", lines="const token = jwt.sign(\n{ user: 'u' },\ngetJwtSecret(),\n{ expiresIn: '7d' }\n);"))
        self.assertIn("signToken()", c2.new_text)
        self.assertTrue(node_ok(c2.new_text))

    def test_insert_after_before_and_delete(self):
        c = self.compile(op("insert_after", "const SECRET = process.env.SECRET;\nif (!SECRET) throw new Error('x');", lines="const app = express();"),
                         op("insert_before", "// exported below", lines="module.exports = app;"),
                         op("delete", function="short"))
        self.assertIn("const app = express();\nconst SECRET", c.new_text)
        self.assertIn("// exported below\nmodule.exports", c.new_text)
        self.assertNotIn("const short", c.new_text)
        self.assertTrue(node_ok(c.new_text))

    def test_replace_function_swallows_old_doc_when_new_has_doc(self):
        c = self.compile(op("replace", "/** New doc */\nfunction helper(a, b) {\n  return 0;\n}", function="helper"))
        self.assertNotIn("Old doc", c.new_text)
        self.assertEqual(c.new_text.count("function helper"), 1)
        c2 = self.compile(op("replace", "function helper(a, b) {\n  return 0;\n}", function="helper"))
        self.assertIn("Old doc", c2.new_text)

    def test_method_in_class_is_reindented(self):
        c = self.compile(op("replace", "async chat(message) {\n  return String(message);\n}", function="chat"))
        self.assertIn("    async chat(message) {\n      return String(message);\n    }", c.new_text)
        self.assertTrue(node_ok(c.new_text))

    def test_python_edit(self):
        c = R.compile_spec(spec(op("replace", "@staticmethod\ndef chat(message):\n    return str(message)", function="Svc.chat"), file="a.py"), PY, "python")
        self.assertIn("return str(message)", c.new_text)
        compile(c.new_text, "a.py", "exec")

    def test_errors_are_precise(self):
        def err(*ops, src=SRC, lang="js"):
            with self.assertRaises(R.EditError) as cm:
                R.compile_spec(spec(*ops), src, lang)
            return str(cm.exception)
        self.assertIn("Functions I can see", err(op("replace", "x", function="nope")))
        self.assertIn("helper", err(op("replace", "x", function="nope")))
        self.assertIn("Routes I can see: POST /api/login", err(op("replace", "x", route="GET /nope")))
        self.assertIn("were not found", err(op("replace", "x", lines="zzz")))
        self.assertIn("needs one of", err(op("replace", "x")))
        self.assertIn("empty body", err(op("replace", "  ", function="helper")))
        self.assertIn("no operations", err())
        self.assertIn("syntax error", err(op("replace", "x", function="a"), src="def f(:\n", lang="python"))

    def test_ambiguity_and_occurrence(self):
        src = "a();\nreturn x;\nb();\nreturn x;\n"
        with self.assertRaises(R.EditError) as cm:
            R.compile_spec(spec(op("replace", "return y;", lines="return x;")), src, "")
        self.assertIn("matches 2 places (lines 2, 4)", str(cm.exception))
        c = R.compile_spec(spec(op("replace", "return y;", lines="return x;", occurrence="2")), src, "")
        self.assertEqual(c.new_text, "a();\nreturn x;\nb();\nreturn y;\n")
        with self.assertRaises(R.EditError):
            R.compile_spec(spec(op("replace", "z", lines="return x;", occurrence="3")), src, "")

    def test_search_is_made_unique_with_context(self):
        src = "function a() {\n  return 1;\n}\nfunction b() {\n  return 1;\n}\n"
        c = R.compile_spec(spec(op("replace", "  return 2;", lines="return 1;", occurrence="2")), src, "js")
        search, repl = c.pairs[0]
        self.assertEqual(src.count(search), 1)
        self.assertIn("function b()", search)
        self.assertEqual(src.replace(search, repl, 1), c.new_text)

    def test_overlapping_operations_are_rejected(self):
        with self.assertRaises(R.EditError) as cm:
            self.compile(op("replace", "function helper() {}", function="helper"), op("delete", function="helper"))
        self.assertIn("same code", str(cm.exception))

    def test_generated_patch_round_trips_through_engineer_parser(self):
        c = self.compile(op("replace", "const short = (x) => x * 3;", function="short"),
                         op("replace", "        JWT_SECRET,", lines="getJwtSecret(),"),
                         op("insert_after", "const A = 1;", lines="const app = express();"))
        text = R.render(c, "js")
        patch = E.parse_patches(text)[0]
        self.assertEqual(len(patch.pairs), 3)
        applied, problems = E.apply_pairs(c.original, patch.pairs)
        self.assertEqual(problems, [])
        self.assertEqual(applied, c.new_text)
        self.assertEqual(E.validate_patches(text, c.original, check_size=False), [])


class TestCompileEdits(unittest.TestCase):
    CTX = "صحح ملف my-ai-bot-main/server.js\n```js\n" + SRC + "```"

    def test_end_to_end_answer_rewrite(self):
        ans = ('الحل:\n<ryn_edit file="server.js" commit="Fail closed">\n'
               '<replace function="helper">\n```js\nfunction helper(a, b) {\n  return 7;\n}\n```\n</replace>\n</ryn_edit>\nانتهى.')
        out, issues, n = R.compile_edits(ans, self.CTX)
        self.assertEqual((issues, n), ([], 1))
        self.assertNotIn("<ryn_edit", out)
        self.assertIn('<github_patch path="my-ai-bot-main/server.js" commit="Fail closed">', out)
        self.assertIn("```diff", out)
        self.assertIn("**الملف كامل بعد التعديل", out)
        self.assertTrue(out.startswith("الحل:") and out.rstrip().endswith("انتهى."))

    def test_large_files_skip_the_full_copy(self):
        ans = '<ryn_edit file="server.js" commit="c"><replace function="short">const short = (x) => 1;</replace></ryn_edit>'
        out, issues, n = R.compile_edits(ans, self.CTX, max_full_lines=5)
        self.assertEqual(n, 1)
        self.assertNotIn("الملف كامل بعد التعديل", out)
        self.assertIn("```diff", out)

    def test_picks_the_right_file_among_several(self):
        other = "```js\nfunction unrelated() {\n  return 0;\n}\n```\n"
        ctx = "صحح\n" + other + "// server.js\n```js\n" + SRC + "```"
        ans = '<ryn_edit file="server.js" commit="c"><replace function="helper">function helper() { return 1; }</replace></ryn_edit>'
        out, issues, n = R.compile_edits(ans, ctx)
        self.assertEqual(n, 1)
        self.assertIn("function unrelated", ctx)
        self.assertNotIn("function unrelated", out)

    def test_missing_file_and_bad_target_become_issues_and_keep_raw_block(self):
        ans = '<ryn_edit file="x.js" commit="c"><replace function="ghost">function ghost() {}</replace></ryn_edit>'
        out, issues, n = R.compile_edits(ans, self.CTX)
        self.assertEqual(n, 0)
        self.assertIn("<ryn_edit", out)
        self.assertTrue(issues and issues[0].startswith("edit: x.js:") and "not in this conversation" in issues[0])
        ans2 = '<ryn_edit file="server.js" commit="c"><replace function="ghost">function ghost() {}</replace></ryn_edit>'
        out2, issues2, _ = R.compile_edits(ans2, self.CTX)
        self.assertIn("Functions I can see", issues2[0])

    def test_unclosed_block_and_no_edits(self):
        out, issues, n = R.compile_edits('<ryn_edit file="server.js" commit="c"><replace function="helper">x', self.CTX)
        self.assertEqual(n, 0)
        self.assertIn("not closed", issues[0])
        self.assertEqual(R.compile_edits("لا تعديلات هون", self.CTX), ("لا تعديلات هون", [], 0))

    def test_newest_copy_of_the_file_wins(self):
        v1 = "```js\n// v1\nfunction f() {\n  return 1;\n}\n```"
        v2 = "```js\n// v2\nfunction f() {\n  return 1;\n}\nfunction g() {}\n```"
        ans = '<ryn_edit file="a.js" commit="c"><replace function="f">function f() { return 9; }</replace></ryn_edit>'
        out, issues, n = R.compile_edits(ans, "a.js\n" + v1 + "\nثم عدّلتو\n" + v2)
        self.assertEqual((issues, n), ([], 1))
        self.assertIn("// v2", out)
        self.assertNotIn("// v1", out)

    def test_two_files_in_one_answer(self):
        ctx = "صحح\n// a.js\n```js\nfunction fa() { return 1; }\n```\n// b.py\n```python\ndef fb():\n    return 1\n```"
        ans = ('<ryn_edit file="a.js" commit="c"><replace function="fa">function fa() { return 2; }</replace></ryn_edit>\n'
               '<ryn_edit file="b.py" commit="c"><replace function="fb">def fb():\n    return 2</replace></ryn_edit>')
        out, issues, n = R.compile_edits(ans, ctx)
        self.assertEqual((issues, n), ([], 2))
        self.assertIn('path="a.js"', out)
        self.assertIn('path="b.py"', out)


if __name__ == "__main__":
    unittest.main()
