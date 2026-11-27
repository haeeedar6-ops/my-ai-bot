"""اختبارات Ryn code: ترتيب السلسلة، التحويل التلقائي، حظر الحد، التعافي، تصفير اليوم."""
import os
import sys
import tempfile
import time
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ryn_code  # noqa: E402


class FakeErr(Exception):
    def __init__(self, code, msg=""):
        self.code = code
        super().__init__(msg)


class FakeModels:
    def __init__(self, owner):
        self.owner = owner

    def generate_content(self, model, contents, config):
        self.owner.calls.append(model)
        beh = self.owner.behavior.get(model)
        if isinstance(beh, Exception):
            raise beh
        return types.SimpleNamespace(text=beh or ("جواب من " + model))


class FakeBot:
    CODE_SYSTEM_PROMPT = "code"
    GROQ_BACKEND = {"name": "Groq", "base": "x", "key_env": "GROQ_API_KEY"}
    OR_BACKEND = {"name": "OpenRouter", "base": "x", "key_env": "OPENROUTER_API_KEY"}
    ProviderError = FakeErr

    def __init__(self, gemini=True, groq=False, openrouter=False, nvidia=False):
        self.calls = []
        self.behavior = {}
        self.client = types.SimpleNamespace(models=FakeModels(self)) if gemini else None
        self._groq, self._or, self._nv = groq, openrouter, nvidia
        self.FREE_API_PROVIDERS = {"nvidia": {"name": "NVIDIA NIM"}}

    def make_config(self, *a, **k):
        return {}

    def get_system_prompt(self):
        return "sys"

    def discover_gemini_models(self):
        return []

    def _groq_ready(self):
        return self._groq

    def groq_catalog(self):
        return []

    def _or_key(self):
        return "k" if self._or else ""

    def _env_key(self, name):
        return ""

    def free_api_ready(self, slug):
        return self._nv

    def free_api_backend(self, slug):
        return {"name": "NVIDIA NIM", "base": "x", "key_env": "NVIDIA_API_KEY"}

    def _call_backend(self, be, contents, deep, json_mode, models=None, out=None):
        m = models[0]
        self.calls.append(m)
        beh = self.behavior.get(m)
        if isinstance(beh, Exception):
            raise beh
        return beh or ("جواب من " + m)


def contents(text="اكتب كود"):
    part = types.SimpleNamespace(text=text)
    return [types.SimpleNamespace(role="user", parts=[part])]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.now = [1_800_000_000.0]
        self.bot = FakeBot()
        self.rc = ryn_code.RynCode(self.bot, storage_path=os.path.join(self.tmp, "s.json"),
                                   clock=lambda: self.now[0])


class TestChain(Base):
    def test_only_models_with_keys_ordered_strong_to_weak(self):
        labels = [m["label"] for m in self.rc.status()["models"]]
        self.assertEqual(labels[0], "Gemini 4 Carbon")
        self.assertTrue(all("Gemini" in x for x in labels))
        full = FakeBot(groq=True, openrouter=True, nvidia=True)
        rc2 = ryn_code.RynCode(full, storage_path=os.path.join(self.tmp, "s2.json"))
        order = [m["key"] for m in rc2.status()["models"]]
        keys = [c[0] for c in ryn_code.CANDIDATES]
        self.assertEqual(order, [k for k in keys if k in order])
        self.assertEqual(rc2.status()["missing_keys"], 5)  # Mistral×3 + Z AI + Codestral بدون مفاتيح

    def test_no_keys_means_empty_chain(self):
        rc = ryn_code.RynCode(FakeBot(gemini=False), storage_path=os.path.join(self.tmp, "e.json"))
        self.assertEqual(rc.status()["models"], [])
        with self.assertRaises(FakeErr):
            rc.ask(contents())

    def test_non_text_uses_gemini_only(self):
        full = FakeBot(groq=True, openrouter=True, nvidia=True)
        rc = ryn_code.RynCode(full, storage_path=os.path.join(self.tmp, "t.json"))
        self.assertTrue(all(c[3] == "gemini" for c in rc.chain(text_only=False)))


class TestFallback(Base):
    def test_first_model_answers_and_usage_counted(self):
        ans, note = self.rc.ask(contents())
        self.assertIn("Carbon", note)
        self.assertEqual(self.bot.calls, ["gemini-4-carbon"])
        st = self.rc.status()["models"][0]
        self.assertEqual((st["used"], st["state"]), (1, "ok"))

    def test_daily_limit_moves_to_next_and_stays_blocked(self):
        self.bot.behavior["gemini-4-carbon"] = FakeErr(429, "Quota exceeded: requests per day")
        ans, note = self.rc.ask(contents())
        self.assertIn("Argon", note)
        self.assertIn("خلص الحد", note)
        st = {m["key"]: m for m in self.rc.status()["models"]}
        self.assertEqual(st["gemini_4_carbon"]["state"], "limit")
        self.assertEqual(self.rc.status()["active"], "gemini_4_argon")
        self.bot.calls.clear()
        self.rc.ask(contents())
        self.assertNotIn("gemini-4-carbon", self.bot.calls)

    def test_per_minute_limit_recovers_after_cooldown(self):
        self.bot.behavior["gemini-4-carbon"] = FakeErr(429, "rate limit per minute")
        self.rc.ask(contents())
        self.assertEqual({m["key"]: m for m in self.rc.status()["models"]}["gemini_4_carbon"]["state"], "cooldown")
        self.now[0] += 120
        self.bot.behavior.pop("gemini-4-carbon")
        self.bot.calls.clear()
        self.rc.ask(contents())
        self.assertEqual(self.bot.calls[0], "gemini-4-carbon")

    def test_local_limit_marks_limit_without_provider_error(self):
        os.environ["RYN_CODE_LIMIT_GEMINI_4_CARBON"] = "2"
        try:
            self.rc.ask(contents())
            self.rc.ask(contents())
            st = {m["key"]: m for m in self.rc.status()["models"]}["gemini_4_carbon"]
            self.assertEqual((st["used"], st["limit"], st["state"]), (2, 2, "limit"))
            self.bot.calls.clear()
            self.rc.ask(contents())
            self.assertEqual(self.bot.calls, ["gemini-4-argon"])
        finally:
            os.environ.pop("RYN_CODE_LIMIT_GEMINI_4_CARBON", None)

    def test_auth_and_missing_and_generic_errors(self):
        self.bot.behavior["gemini-4-carbon"] = FakeErr(403, "denied")
        self.bot.behavior["gemini-4-argon"] = FakeErr(404, "model not found")
        self.bot.behavior["gemini-4-neon"] = FakeErr(500, "boom")
        self.rc.ask(contents())
        st = {m["key"]: m["state"] for m in self.rc.status()["models"]}
        self.assertEqual((st["gemini_4_carbon"], st["gemini_4_argon"], st["gemini_4_neon"]),
                         ("auth", "missing", "error"))

    def test_all_exhausted_raises_and_flags(self):
        for c in self.rc.chain():
            self.bot.behavior[c[4]] = FakeErr(429, "quota per day")
        with self.assertRaises(FakeErr) as cm:
            self.rc.ask(contents())
        self.assertEqual(cm.exception.code, 503)
        self.assertTrue(self.rc.status()["all_exhausted"])

    def test_empty_answer_counts_as_failure(self):
        self.bot.behavior["gemini-4-carbon"] = "   "
        ans, note = self.rc.ask(contents())
        self.assertIn("Argon", note)

    def test_new_day_resets_counters_and_blocks(self):
        self.bot.behavior["gemini-4-carbon"] = FakeErr(429, "quota per day")
        self.rc.ask(contents())
        self.bot.behavior.pop("gemini-4-carbon")
        self.now[0] += 86400 * 2
        real = ryn_code._today
        ryn_code._today = lambda: "2099-01-01"
        try:
            st = {m["key"]: m for m in self.rc.status()["models"]}["gemini_4_carbon"]
            self.assertEqual((st["used"], st["state"]), (0, "ok"))
        finally:
            ryn_code._today = real

    def test_state_persists_between_instances(self):
        self.rc.ask(contents())
        rc2 = ryn_code.RynCode(self.bot, storage_path=self.rc.path, clock=lambda: self.now[0])
        self.assertEqual(rc2.status()["models"][0]["used"], 1)


class TestClassify(unittest.TestCase):
    def test_kinds(self):
        c = ryn_code.classify_error
        self.assertEqual(c(FakeErr(429, "x"))[0], "limit")
        self.assertEqual(c(FakeErr(None, "RESOURCE_EXHAUSTED quota"))[0], "limit")
        self.assertEqual(c(FakeErr(401, "x"))[0], "auth")
        self.assertEqual(c(FakeErr(404, "x"))[0], "missing")
        self.assertEqual(c(FakeErr(500, "x"))[0], "error")
        self.assertTrue(c(FakeErr(429, "requests per day"))[1])
        self.assertFalse(c(FakeErr(429, "rate limit per minute"))[1])


if __name__ == "__main__":
    unittest.main()
