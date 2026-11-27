"""اختبار تدفق Ryn code من الموقع: اختيار الوضع -> رسالة -> الجواب من السلسلة -> حالة الزر العائم."""
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock


class TestRynCodeFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ["RYN_DATA_DIR"] = cls.tmp.name
        os.environ["RYN_DB_PATH"] = os.path.join(cls.tmp.name, "test.db")
        os.environ["WEB_PASSWORD"] = "secret123"
        os.environ["GEMINI_API_KEY"] = "AIzaSyFAKEKEY_0123456789abcdefghijk"
        try:
            import flask
        except ImportError:
            import _flask_compat as flask
            sys.modules["flask"] = flask
        import webapp
        cls.webapp = webapp
        cls.app = flask.Flask("test_ryn_code")
        cls.app.secret_key = "test_secret"

        class PE(Exception):
            def __init__(self, code=None, msg=""):
                self.code = code
                super().__init__(msg)

        cls.calls = []
        b = types.SimpleNamespace(
            client=None,
            types=types.SimpleNamespace(Content=lambda **kw: types.SimpleNamespace(**kw),
                                        Part=lambda **kw: types.SimpleNamespace(**kw)),
            FAST_MODELS=["gemini-2.5-flash"], DEEP_MODELS=["gemini-2.5-pro"],
            chat_provider={}, code_route_off=set(), doc_ctx={},
            _groq_ready=lambda: False, _or_ready=lambda: False, _or_key=lambda: "",
            _env_key=lambda n: "", _GROQ_SKIP=(), FREE_API_PROVIDERS={},
            free_api_ready=lambda s: False, openrouter_catalog=lambda: [], free_chat_models=lambda limit=0: [],
            groq_catalog=lambda: [], discover_gemini_models=lambda: [],
            get_doc=lambda w: None, set_doc=lambda w, n, p: None,
            ProviderError=PE,
            is_code_request=lambda t: True, is_deep_question=lambda t: False,
            _text_only=lambda c: True, load_knowledge=lambda: "",
            ask_model=lambda *a, **k: ("جواب افتراضي", None),
        )
        cls.b = b
        webapp.register(cls.app, b)
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _auth(self):
        self.client.post("/api/login", json={"password": "secret123"}, headers={"X-Requested-With": "astra"})
        return {"X-Requested-With": "astra"}

    def test_code_is_listed_and_mix_is_gone(self):
        h = self._auth()
        d = self.client.get("/api/models", headers=h).get_json()
        ids = [o["id"] for o in d["options"]]
        self.assertIn("code", ids)
        self.assertNotIn("mix", ids)
        self.assertEqual(ids.index("code"), 1)

    def test_select_code_and_chat_uses_chain(self):
        h = self._auth()
        r = self.client.post("/api/model", json={"id": "code"}, headers=h)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(self.client.get("/api/models", headers=h).get_json()["current"], "code")
        self.assertTrue(self.client.get("/api/ryn-code/status", headers=h).get_json()["mode_on"])

        class FakeRC:
            def ask(self_, contents, deep=True, progress=None, text_only=True):
                TestRynCodeFlow.calls.append(text_only)
                return "```python\nprint('hi')\n```\nتمام", "Ryn code · Gemini 4 Carbon"

        with mock.patch.object(self.webapp, "get_ryn_code", lambda b: FakeRC()):
            r = self.client.post("/api/chat", json={"message": "اكتب برنامج hello"}, headers=h)
            job = r.get_json()["job"]
            out = None
            for _ in range(100):
                out = self.client.get("/api/job/" + job, headers=h).get_json()
                if out.get("status") != "running":
                    break
                time.sleep(0.1)
        self.assertEqual(self.calls[-1], True)
        self.assertEqual(out.get("status"), "done", out)
        self.assertIn("print('hi')", out.get("answer", "") or out.get("text", "") or str(out))
        self.assertIn("Ryn code", str(out.get("note", "")) + str(out))

    def test_chain_failure_falls_back_to_default_model(self):
        h = self._auth()
        self.client.post("/api/model", json={"id": "code"}, headers=h)

        class DeadRC:
            def ask(self_, *a, **k):
                raise RuntimeError("كل النماذج خلصت")

        with mock.patch.object(self.webapp, "get_ryn_code", lambda b: DeadRC()):
            job = self.client.post("/api/chat", json={"message": "اكتب كود"}, headers=h).get_json()["job"]
            out = None
            for _ in range(100):
                out = self.client.get("/api/job/" + job, headers=h).get_json()
                if out.get("status") != "running":
                    break
                time.sleep(0.1)
        self.assertEqual(out.get("status"), "done", out)
        self.assertIn("جواب افتراضي", str(out))

    def test_switching_back_turns_code_mode_off(self):
        h = self._auth()
        self.client.post("/api/model", json={"id": "code"}, headers=h)
        self.client.post("/api/model", json={"id": "gemini"}, headers=h)
        self.assertFalse(self.client.get("/api/ryn-code/status", headers=h).get_json()["mode_on"])


if __name__ == "__main__":
    unittest.main()
