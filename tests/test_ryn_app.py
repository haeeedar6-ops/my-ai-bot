"""اختبارات وضع التطبيق (ويندوز/أندرويد): سيرفر محلي بدون تسجيل دخول، ومن نفس الجهاز بس."""
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class PE(Exception):
    def __init__(self, code=None, msg=""):
        self.code = code
        super().__init__(msg)


def fake_bot_module(app):
    return types.SimpleNamespace(
        app=app, client=None, FAST_MODELS=["m"], DEEP_MODELS=["m"], chat_provider={}, code_route_off=set(), doc_ctx={},
        types=types.SimpleNamespace(Content=lambda **kw: types.SimpleNamespace(**kw), Part=lambda **kw: types.SimpleNamespace(**kw)),
        _groq_ready=lambda: False, _or_ready=lambda: False, _or_key=lambda: "", _env_key=lambda n: "", _GROQ_SKIP=(),
        FREE_API_PROVIDERS={}, free_api_ready=lambda s: False, openrouter_catalog=lambda: [], free_chat_models=lambda limit=0: [],
        groq_catalog=lambda: [], discover_gemini_models=lambda: [], get_doc=lambda w: None, set_doc=lambda w, n, p: None,
        ProviderError=PE, is_code_request=lambda t: False, is_deep_question=lambda t: False, _text_only=lambda c: True,
        load_knowledge=lambda: "", ask_model=lambda *a, **k: ("رد", "t"))


class TestAppMode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"RYN_APP_MODE": "1", "RYN_DATA_DIR": self.tmp,
                                                 "WEB_PASSWORD": "", "GEMINI_API_KEY": ""}, clear=False)
        self.env.start()
        import flask
        import webapp
        self.app = flask.Flask("t")
        self.app.secret_key = "k"
        self.b = fake_bot_module(self.app)
        webapp.register(self.app, self.b)

    def tearDown(self):
        self.env.stop()

    def test_no_login_needed_from_localhost(self):
        c = self.app.test_client()
        d = c.get("/api/me", environ_base={"REMOTE_ADDR": "127.0.0.1"}).get_json()
        self.assertTrue(d["ok"])
        self.assertTrue(d["app"])
        r = c.get("/api/models", environ_base={"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(r.status_code, 200)

    def test_not_open_to_other_machines(self):
        c = self.app.test_client()
        d = c.get("/api/me", environ_base={"REMOTE_ADDR": "192.168.1.50"}).get_json()
        self.assertFalse(d["ok"])
        self.assertEqual(c.get("/api/models", environ_base={"REMOTE_ADDR": "192.168.1.50"}).status_code, 401)

    def test_post_still_requires_header(self):
        c = self.app.test_client()
        r = c.post("/api/model", json={"id": "gemini"}, environ_base={"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(r.status_code, 403)

    def test_website_mode_unchanged(self):
        """بدون RYN_APP_MODE الموقع العادي بيطلب تسجيل دخول متل قبل."""
        import flask
        import webapp
        with mock.patch.dict(os.environ, {"RYN_APP_MODE": "", "WEB_PASSWORD": "pw12345"}):
            app2 = flask.Flask("t2")
            app2.secret_key = "k"
            webapp.register(app2, fake_bot_module(app2))
            c = app2.test_client()
            d = c.get("/api/me", environ_base={"REMOTE_ADDR": "127.0.0.1"}).get_json()
            self.assertFalse(d["ok"])
            self.assertFalse(d["app"])
            self.assertEqual(c.get("/api/models", environ_base={"REMOTE_ADDR": "127.0.0.1"}).status_code, 401)


class TestLauncher(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.saved)

    def test_prepare_env_copies_registry_and_reads_saved_key(self):
        import ryn_app
        json.dump({"gemini_api_key": "AIzaSyTESTKEY1234567890abcdefgh"}, open(os.path.join(self.tmp, "ryn_code_settings.json"), "w"))
        os.environ.pop("GEMINI_API_KEY", None)
        env = ryn_app.prepare_env(self.tmp, llama_server="/x/llama-server", models_dir="/m")
        self.assertEqual(os.environ["RYN_APP_MODE"], "1")
        self.assertEqual(os.environ["RYN_DATA_DIR"], self.tmp)
        self.assertEqual(os.environ["RYN_LLAMA_SERVER"], "/x/llama-server")
        self.assertEqual(os.environ["RYN_MODELS_DIR"], "/m")
        self.assertTrue(os.path.isfile(os.environ["RYN_MODELS_JSON"]))
        self.assertTrue(os.environ["GEMINI_API_KEY"].startswith("AIza"))
        self.assertIn("levels", json.load(open(os.environ["RYN_MODELS_JSON"])))

    def test_existing_env_key_is_not_overridden(self):
        import ryn_app
        json.dump({"gemini_api_key": "saved-key-1234567890"}, open(os.path.join(self.tmp, "ryn_code_settings.json"), "w"))
        os.environ["GEMINI_API_KEY"] = "from-env-key"
        ryn_app.prepare_env(self.tmp)
        self.assertEqual(os.environ["GEMINI_API_KEY"], "from-env-key")

    def test_start_server_serves_and_stops(self):
        import flask
        import urllib.request
        import ryn_app
        app = flask.Flask("srv")

        @app.get("/api/me")
        def me():
            return {"ok": True}
        sys.modules["fake_bot_for_app"] = types.SimpleNamespace(app=app)
        try:
            h = ryn_app.start_server(0, "fake_bot_for_app")
            with urllib.request.urlopen(h.url + "api/me", timeout=5) as r:
                self.assertEqual(json.loads(r.read())["ok"], True)
            self.assertGreater(h.port, 1024)
            h.stop()
        finally:
            sys.modules.pop("fake_bot_for_app", None)


class TestKeyHook(unittest.TestCase):
    def test_saving_key_in_app_mode_rebuilds_main_client(self):
        import ryn_code
        tmp = tempfile.mkdtemp()
        calls = {}
        fake_genai = types.SimpleNamespace(Client=lambda api_key=None, **kw: calls.setdefault("key", api_key) or "client")
        fake_google = types.SimpleNamespace(genai=fake_genai)
        b = types.SimpleNamespace(client=None, GEMINI_API_KEY="", ProviderError=PE)
        with mock.patch.dict(os.environ, {"RYN_APP_MODE": "1", "RYN_DATA_DIR": tmp}), \
                mock.patch.dict(sys.modules, {"google": fake_google, "google.genai": fake_genai}):
            rc = ryn_code.RynCode(b, storage_path=os.path.join(tmp, "s.json"), settings_path=os.path.join(tmp, "set.json"))
            rc.update_settings(gemini_api_key="AIzaSyABCDEFGHIJKLMNOP1234")
            self.assertEqual(calls["key"], "AIzaSyABCDEFGHIJKLMNOP1234")
            self.assertTrue(b.client)
            self.assertEqual(b.GEMINI_API_KEY, "AIzaSyABCDEFGHIJKLMNOP1234")

    def test_website_mode_does_not_touch_client(self):
        import ryn_code
        tmp = tempfile.mkdtemp()
        b = types.SimpleNamespace(client="orig", ProviderError=PE)
        with mock.patch.dict(os.environ, {"RYN_APP_MODE": "", "RYN_DATA_DIR": tmp}):
            rc = ryn_code.RynCode(b, storage_path=os.path.join(tmp, "s.json"), settings_path=os.path.join(tmp, "set.json"))
            rc.update_settings(gemini_api_key="AIzaSyABCDEFGHIJKLMNOP1234")
            self.assertEqual(b.client, "orig")



class TestAppPackaging(unittest.TestCase):
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_android_source_bundle_runs_standalone(self):
        """النسخة يلي بتنزل بتطبيق أندرويد (assets/ryn) لازم تشتغل لحالها: سيرفر + صفحة رئيسية + صفحة Ultra."""
        import subprocess
        dest = tempfile.mkdtemp()
        env = dict(os.environ, RYN_SYNC_DEST=dest)
        r = subprocess.run([sys.executable, os.path.join(self.ROOT, "ryn-app-android", "sync_python.py")], env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        for must in ("ryn_app.py", "bot.py", "webapp.py", "ryn_code.py", "ryn_local.py", "ryn_models.json", "ryn_ultra.html", "ryn_memory.js"):
            self.assertTrue(os.path.isfile(os.path.join(dest, must)), must)
        for excluded in ("tests", "ryn-app-android", "ryn-app-windows", "server.js"):
            self.assertFalse(os.path.exists(os.path.join(dest, excluded)), excluded)
        code = (
            "import sys,os,json,urllib.request\n"
            "sys.path.insert(0,%r); os.chdir(%r)\n"
            "import ryn_app\n"
            "h=ryn_app.start(%r, port=0)\n"
            "me=json.loads(urllib.request.urlopen(h.url+'api/me').read())\n"
            "idx=urllib.request.urlopen(h.url,timeout=20).read().decode()\n"
            "ul=urllib.request.urlopen(h.url+'ultra',timeout=20).status\n"
            "h.stop()\n"
            "print('OK' if me['ok'] and me['app'] and 'id=\"plusSheet\"' in idx and ul==200 else 'BAD')\n"
        ) % (dest, dest, tempfile.mkdtemp())
        env2 = {k: v for k, v in os.environ.items() if k not in ("RYN_APP_MODE", "RYN_DATA_DIR", "PYTHONPATH")}
        r2 = subprocess.run([sys.executable, "-c", code], env=env2, capture_output=True, text=True, timeout=90, cwd=tempfile.gettempdir())
        self.assertIn("OK", r2.stdout, r2.stdout + r2.stderr[-800:])

    def test_workflows_and_android_project_are_consistent(self):
        import yaml
        for name in ("build-windows", "build-android"):
            d = yaml.safe_load(open(os.path.join(self.ROOT, ".github", "workflows", name + ".yml"), encoding="utf-8"))
            self.assertIn("workflow_dispatch", d[True])           # بيتشغّل من الجوال
            steps = d["jobs"]["build"]["steps"]
            self.assertTrue(any("upload-artifact" in str(s.get("uses", "")) for s in steps), name)
        man = open(os.path.join(self.ROOT, "ryn-app-android", "app", "src", "main", "AndroidManifest.xml"), encoding="utf-8").read()
        for needle in ("android.permission.INTERNET", "MANAGE_EXTERNAL_STORAGE", "RECORD_AUDIO", 'extractNativeLibs="true"', "network_security_config"):
            self.assertIn(needle, man)
        kt = open(os.path.join(self.ROOT, "ryn-app-android", "app", "src", "main", "java", "com", "ryn", "app", "MainActivity.kt"), encoding="utf-8").read()
        self.assertIn("libllama_server.so", kt)
        self.assertIn("ryn_android_entry", kt)
        wf = open(os.path.join(self.ROOT, ".github", "workflows", "build-android.yml"), encoding="utf-8").read()
        self.assertIn("libllama_server.so", wf)                    # نفس الاسم بالبناء وبالتطبيق

    def test_default_port_is_fixed(self):
        import ryn_app
        self.assertEqual(ryn_app.DEFAULT_PORT, 47831)              # بورت ثابت ليضل التخزين المحلي للمحادثات



class TestKeysAndOfflineMessages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = dict(os.environ)
        os.environ["RYN_DATA_DIR"] = self.tmp
        for k in ("GROQ_API_KEY", "HF_TOKEN", "OPENROUTER_API_KEY"):
            os.environ.pop(k, None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.saved)

    def test_keys_save_mask_clear_and_whitelist(self):
        import ryn_keys
        self.assertTrue(ryn_keys.set_key("GROQ_API_KEY", '  "gsk_abcdefghijklmnop1234"  '))
        self.assertEqual(os.environ["GROQ_API_KEY"], "gsk_abcdefghijklmnop1234")
        st = {k["env"]: k for k in ryn_keys.status()}
        self.assertTrue(st["GROQ_API_KEY"]["set"])
        self.assertEqual(st["GROQ_API_KEY"]["masked"], "…1234")
        self.assertNotIn("abcdefgh", json.dumps(ryn_keys.status()))          # القيمة الكاملة ما بتطلع أبداً
        self.assertFalse(ryn_keys.set_key("WEB_PASSWORD", "x"))               # بس المفاتيح المسموحة
        self.assertFalse(ryn_keys.set_key("PATH", "x"))
        self.assertTrue(ryn_keys.set_key("GROQ_API_KEY", ""))                 # مسح
        self.assertNotIn("GROQ_API_KEY", os.environ)
        self.assertFalse(ryn_keys.status()[0]["set"])

    def test_keys_applied_on_startup(self):
        import ryn_keys
        import ryn_app
        ryn_keys.set_key("HF_TOKEN", "hf_testtoken1234567890")
        os.environ.pop("HF_TOKEN", None)
        ryn_app.prepare_env(self.tmp)
        self.assertEqual(os.environ.get("HF_TOKEN"), "hf_testtoken1234567890")

    def _app(self, app_mode):
        import flask
        import webapp
        with mock.patch.dict(os.environ, {"RYN_APP_MODE": "1" if app_mode else "", "WEB_PASSWORD": "" if app_mode else "pw12345"}):
            app = flask.Flask("k%s" % app_mode)
            app.secret_key = "k"
            webapp.register(app, fake_bot_module(app))
        return app

    def test_routes_app_mode_only(self):
        hdr = {"X-Requested-With": "astra"}
        loop = {"REMOTE_ADDR": "127.0.0.1"}
        app = self._app(True)
        c = app.test_client()
        r = c.post("/api/ryn-code/settings", json={"set_key": {"name": "OPENROUTER_API_KEY", "value": "sk-or-123456789012"}}, headers=hdr, environ_base=loop)
        self.assertEqual(r.status_code, 200)
        d = c.get("/api/ryn-code/settings", environ_base=loop).get_json()
        self.assertTrue(d["keys_editable"])
        self.assertTrue(next(k for k in d["keys"] if k["env"] == "OPENROUTER_API_KEY")["set"])
        bad = c.post("/api/ryn-code/settings", json={"set_key": {"name": "WEB_SECRET", "value": "x"}}, headers=hdr, environ_base=loop)
        self.assertEqual(bad.status_code, 400)
        # الموقع العادي: ممنوع تعديل المفاتيح من الواجهة، ولا بتنعرض
        site = self._app(False)
        c2 = site.test_client()
        with c2.session_transaction() as s:
            s["ok"] = True
            s["u"] = "main"
        r2 = c2.post("/api/ryn-code/settings", json={"set_key": {"name": "GROQ_API_KEY", "value": "x"}}, headers=hdr)
        self.assertEqual(r2.status_code, 403)
        d2 = c2.get("/api/ryn-code/settings").get_json()
        self.assertFalse(d2["keys_editable"])
        self.assertEqual(d2["keys"], [])

    def test_friendly_error_says_no_internet(self):
        import bot
        import requests
        for exc in (requests.exceptions.ConnectionError("Max retries exceeded"), OSError("[Errno -2] Name or service not known"),
                    RuntimeError("Failed to establish a new connection")):
            self.assertIn("إنترنت", bot.friendly_error(exc))
        self.assertNotIn("إنترنت", bot.friendly_error(ValueError("bad value")))
        wrapped = RuntimeError("boom")
        wrapped.__cause__ = requests.exceptions.ConnectionError("x")
        self.assertIn("إنترنت", bot.friendly_error(wrapped))
        with mock.patch.dict(os.environ, {"RYN_APP_MODE": "1"}):
            self.assertIn("مهمة", bot.friendly_error(requests.exceptions.ConnectionError("x")))
            self.assertIn("عدادات", bot.friendly_error(type("E", (Exception,), {"code": 401})("k")))

    def test_ryn_code_tells_when_search_fell_back_to_local(self):
        import ryn_code
        tmp = tempfile.mkdtemp()
        models = os.path.join(tmp, "m")
        os.makedirs(models)
        open(os.path.join(models, "Qwen-Coder.gguf"), "wb").write(b"x")
        open(os.path.join(tmp, "llama-server"), "w").write("x")
        b = types.SimpleNamespace(client=object(), ProviderError=PE, CODE_SYSTEM_PROMPT="s")
        with mock.patch.dict(os.environ, {"RYN_MODELS_DIR": models, "RYN_LLAMA_SERVER": os.path.join(tmp, "llama-server"),
                                           "RYN_MODELS_JSON": os.path.join(tmp, "r.json"), "RYN_DATA_DIR": tmp}):
            json.dump({"models_dir": "", "local": []}, open(os.path.join(tmp, "r.json"), "w"))
            rc = ryn_code.RynCode(b, storage_path=os.path.join(tmp, "s.json"), settings_path=os.path.join(tmp, "st.json"))

            def boom(*a, **k):
                import requests
                raise requests.exceptions.ConnectionError("offline")
            rc._call_gemini = boom
            rc._call_local = lambda c, cts, extra: "local answer"
            cts = [types.SimpleNamespace(role="user", parts=[types.SimpleNamespace(text="ابحث على الانترنت عن آخر إصدار")])]
            ans, note = rc.ask(cts)
        self.assertEqual(ans, "local answer")
        self.assertIn("بدون بحث", note)


if __name__ == "__main__":
    unittest.main()
