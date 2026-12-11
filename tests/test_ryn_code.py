"""اختبارات Ryn code: ترتيب السلسلة، التحويل التلقائي، حظر الحد، التعافي، تصفير اليوم."""
import os
import sys
import tempfile
import time
import types
import unittest
os.environ["RYN_CODE_GEMINI_PAID"] = "1"   # الاختبارات بتفترض مفتاح Gemini مدفوع (Carbon/Argon/Neon)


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

    def __init__(self, gemini=True, groq=False, openrouter=False, nvidia=False, extra=()):
        self.calls = []
        self.behavior = {}
        self.client = types.SimpleNamespace(models=FakeModels(self)) if gemini else None
        self._groq, self._or, self._nv = groq, openrouter, nvidia
        self._ready = set(extra) | ({"nvidia"} if nvidia else set())
        self.FREE_API_PROVIDERS = {slug: {"name": slug} for slug in (set(extra) | {"nvidia"})}

    def make_config(self, deep=True, system=None, *a, **k):
        self.last_system = system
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
        return slug in self._ready

    def free_api_backend(self, slug):
        return {"name": "NVIDIA NIM", "base": "x", "key_env": "NVIDIA_API_KEY"}

    def _call_backend(self, be, contents, deep, json_mode, models=None, out=None):
        self.last_backend = be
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
        unavailable = [c for c in ryn_code.CANDIDATES if not rc2.has_key(c)]
        self.assertEqual(rc2.status()["missing_keys"], len(unavailable))
        self.assertTrue(all(c[3] in ("codestral",) or c[3].startswith("freeapi:") and c[3] != "freeapi:nvidia"
                            for c in unavailable))

    def test_no_keys_means_empty_chain(self):
        rc = ryn_code.RynCode(FakeBot(gemini=False), storage_path=os.path.join(self.tmp, "e.json"))
        self.assertEqual(rc.status()["models"], [])
        with self.assertRaises(FakeErr):
            rc.ask(contents())

    def test_non_text_uses_gemini_only(self):
        full = FakeBot(groq=True, openrouter=True, nvidia=True)
        rc = ryn_code.RynCode(full, storage_path=os.path.join(self.tmp, "t.json"))
        self.assertTrue(all(c[3] == "gemini" for c in rc.chain(text_only=False)))


class TestNewProvidersAndPools(Base):
    def test_new_free_providers_from_awesome_list_join_the_chain(self):
        full = FakeBot(extra=("sambanova", "cf", "cohere"))
        rc = ryn_code.RynCode(full, storage_path=os.path.join(self.tmp, "n.json"))
        provs = {m["provider"] for m in rc.status()["models"]}
        self.assertTrue({"SambaNova", "Cloudflare", "Cohere"} <= provs)
        keys = [m["key"] for m in rc.status()["models"]]
        self.assertEqual(keys, [c[0] for c in ryn_code.CANDIDATES if c[0] in keys])

    def test_openrouter_models_share_one_daily_limit(self):
        bot = FakeBot(gemini=False, openrouter=True)
        rc = ryn_code.RynCode(bot, storage_path=os.path.join(self.tmp, "p.json"), clock=lambda: self.now[0])
        rc.ask(contents())
        rc.ask(contents())
        st = rc.status()["models"]
        self.assertTrue(all(m["used"] == 2 and m["shared"] == "OpenRouter" for m in st))
        self.assertEqual(st[0]["limit"], 50)

    def test_pool_daily_limit_blocks_every_pool_member(self):
        bot = FakeBot(gemini=False, openrouter=True)
        rc = ryn_code.RynCode(bot, storage_path=os.path.join(self.tmp, "q.json"), clock=lambda: self.now[0])
        first = rc.chain()[0][4]
        bot.behavior[first] = FakeErr(429, "free-models-per-day quota exceeded")
        with self.assertRaises(FakeErr):
            rc.ask(contents())
        self.assertEqual(bot.calls, [first])   # الباقي انحظر فوراً بدون محاولات ضايعة
        self.assertTrue(all(m["state"] == "limit" for m in rc.status()["models"]))

    def test_auth_error_blocks_whole_provider_after_one_call(self):
        self.bot.behavior["gemini-4-carbon"] = FakeErr(403, "API key not valid")
        with self.assertRaises(FakeErr):
            self.rc.ask(contents())
        self.assertEqual(self.bot.calls, ["gemini-4-carbon"])
        self.assertTrue(all(m["state"] == "auth" for m in self.rc.status()["models"]))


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

    def test_missing_and_generic_errors_skip_to_next(self):
        self.bot.behavior["gemini-4-carbon"] = FakeErr(404, "model not found")
        self.bot.behavior["gemini-4-argon"] = FakeErr(500, "boom")
        ans, note = self.rc.ask(contents())
        self.assertIn("Neon", note)
        st = {m["key"]: m["state"] for m in self.rc.status()["models"]}
        self.assertEqual((st["gemini_4_carbon"], st["gemini_4_argon"], st["gemini_4_neon"]),
                         ("missing", "error", "ok"))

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


class TestSkills(unittest.TestCase):
    def test_catalog_is_complete_and_unique(self):
        cat = ryn_code.skills_catalog()
        ids = [x["id"] for x in cat]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 6)
        for x in cat:
            self.assertTrue(x["label"] and x["desc"] and x["emoji"])

    def test_prompt_uses_only_whitelisted_unique_ids(self):
        out = ryn_code.build_skills_prompt(["tests", "evil", "tests", 5, None, "secure"])
        self.assertIn("كتابة اختبارات", out)
        self.assertIn("أمان أولاً", out)
        self.assertNotIn("evil", out)
        self.assertEqual(out.count("كتابة اختبارات"), 1)

    def test_empty_or_bad_input_gives_empty_prompt(self):
        for bad in (None, [], "tests", {"a": 1}, ["nope"], 7):
            self.assertEqual(ryn_code.build_skills_prompt(bad), "")


class TestCustomSkills(unittest.TestCase):
    def test_custom_skill_included_with_name_and_text(self):
        out = ryn_code.build_skills_prompt([], [{"name": "مراجع صارم", "text": "راجع كل سطر"}])
        self.assertIn("مراجع صارم", out)
        self.assertIn("راجع كل سطر", out)

    def test_custom_mixed_with_builtin(self):
        out = ryn_code.build_skills_prompt(["tests"], [{"name": "x", "text": "y"}])
        self.assertIn("كتابة اختبارات", out)
        self.assertIn("«x»", out)

    def test_bad_custom_items_are_ignored(self):
        bad = [None, 5, "x", {"name": 1, "text": "t"}, {"name": "n"}, {"name": "", "text": "t"}, {"name": "n", "text": "   "}]
        self.assertEqual(ryn_code.build_skills_prompt([], bad), "")
        self.assertEqual(ryn_code.build_skills_prompt([], "nope"), "")

    def test_count_and_length_limits(self):
        many = [{"name": "s%d" % i, "text": "t"} for i in range(9)]
        self.assertEqual(len(ryn_code.clean_custom_skills(many)), ryn_code.CUSTOM_MAX_COUNT)
        big = ryn_code.clean_custom_skills([{"name": "n", "text": "ب" * 50000}])
        self.assertEqual(len(big[0][1]), ryn_code.CUSTOM_MAX_CHARS)
        total = ryn_code.clean_custom_skills([{"name": "n%d" % i, "text": "a" * 7000} for i in range(5)])
        self.assertLessEqual(sum(len(t) for _, t in total), ryn_code.CUSTOM_MAX_TOTAL)

    def test_null_bytes_removed(self):
        out = ryn_code.clean_custom_skills([{"name": "n", "text": "a\x00b"}])
        self.assertEqual(out[0][1], "ab")


class TestSystemExtra(Base):
    def test_gemini_gets_extra_after_base_system_prompt(self):
        self.rc.ask(contents(), system_extra="EXTRA-PLAYBOOK")
        self.assertTrue(self.bot.last_system.startswith("sys"))
        self.assertTrue(self.bot.last_system.endswith("EXTRA-PLAYBOOK"))

    def test_no_extra_keeps_system_unchanged(self):
        self.rc.ask(contents())
        self.assertEqual(self.bot.last_system, "sys")

    def test_openai_compatible_backends_get_extra(self):
        bot = FakeBot(gemini=False, groq=True, openrouter=True, nvidia=True, extra=("sambanova",))
        for slug_kind, key in (("groq", "gptoss_120b"), ("or", "nemotron_ultra_550b_or"), ("freeapi", "sn_deepseek_v31")):
            rc = ryn_code.RynCode(bot, storage_path=os.path.join(self.tmp, key + ".json"))
            cand = next(c for c in ryn_code.CANDIDATES if c[0] == key)
            rc._call(cand, contents(), True, "EXTRA-X")
            self.assertTrue(bot.last_backend["system"].endswith("EXTRA-X"), key)
            self.assertIn("code", bot.last_backend["system"])


class TestTiersAndExclude(Base):
    def test_tier_assignment(self):
        self.assertEqual(ryn_code.tier_of("gemini_4_carbon"), 1)
        self.assertEqual(ryn_code.tier_of("gemini_38_flash"), 2)
        self.assertEqual(ryn_code.tier_of("gptoss_20b"), 3)
        self.assertEqual(ryn_code.tier_of("unknown_model"), 3)

    def test_max_tier_filters_chain_and_status_shows_tier(self):
        only_strong = self.rc.usable_chain(True, max_tier=1)
        self.assertTrue(only_strong and all(ryn_code.tier_of(c[0]) == 1 for c in only_strong))
        self.assertEqual({m["tier"] for m in self.rc.status()["models"]} - {1, 2, 3}, set())

    def test_ask_respects_max_tier_even_if_weaker_models_are_free(self):
        for key in ("gemini_4_carbon", "gemini_4_argon", "gemini_4_neon", "gemini_4_hydrogen"):
            self.bot.behavior[next(c[4] for c in ryn_code.CANDIDATES if c[0] == key)] = FakeErr(429, "quota per day")
        with self.assertRaises(FakeErr):
            self.rc.ask(contents(), max_tier=1)
        ans, note = self.rc.ask(contents(), max_tier=3)
        self.assertIn("3.8 Flash", note)

    def test_exclude_skips_models_and_last_key_is_recorded(self):
        ans, note = self.rc.ask(contents(), exclude={"gemini_4_carbon"})
        self.assertIn("Argon", note)
        self.assertEqual(self.rc.last_key, "gemini_4_argon")


class TestCapacityAndAvailability(Base):
    def test_paid_only_gemini_models_are_hidden_without_the_flag(self):
        old = os.environ.pop("RYN_CODE_GEMINI_PAID", None)
        try:
            rc = ryn_code.RynCode(self.bot, storage_path=os.path.join(self.tmp, "free.json"))
            keys = [m["key"] for m in rc.status()["models"]]
            self.assertNotIn("gemini_4_carbon", keys)
            self.assertNotIn("gemini_4_argon", keys)
            self.assertNotIn("gemini_4_neon", keys)
            self.assertEqual(keys[0], "gemini_4_hydrogen")        # أول نموذج مجاني متاح
            ans, note = rc.ask(contents())
            self.assertIn("Hydrogen", note)
            self.assertEqual(self.bot.calls, ["gemini-4-hydrogen"])  # ما ضيّع طلبات على المدفوعين
        finally:
            if old is not None:
                os.environ["RYN_CODE_GEMINI_PAID"] = old

    def test_hydrogen_is_tier_one_and_flagged_paid_models_come_first(self):
        self.assertEqual(ryn_code.tier_of("gemini_4_hydrogen"), 1)
        order = [m["key"] for m in self.rc.status()["models"]][:4]
        self.assertEqual(order, ["gemini_4_carbon", "gemini_4_argon", "gemini_4_neon", "gemini_4_hydrogen"])

    def test_large_input_skips_models_that_would_truncate_it(self):
        full = FakeBot(groq=True, openrouter=False)
        rc = ryn_code.RynCode(full, storage_path=os.path.join(self.tmp, "cap.json"))
        small = rc.usable_chain(need_chars=10_000)
        big = rc.usable_chain(need_chars=60_000)
        self.assertIn("gptoss_120b", [c[0] for c in small])
        self.assertNotIn("gptoss_120b", [c[0] for c in big])      # Groq: سقف 24000 حرف بالتطبيق
        self.assertTrue(all(c[3] == "gemini" for c in big))

    def test_ask_never_sends_an_oversized_prompt_to_groq(self):
        full = FakeBot(gemini=False, groq=True)
        rc = ryn_code.RynCode(full, storage_path=os.path.join(self.tmp, "cap2.json"))
        with self.assertRaises(FakeErr) as cm:
            rc.ask(contents("x" * 40_000))
        self.assertEqual(cm.exception.code, 413)
        self.assertIn("كبير", str(cm.exception))
        self.assertEqual(full.calls, [])

    def test_capacity_env_override(self):
        full = FakeBot(gemini=False, groq=True)
        rc = ryn_code.RynCode(full, storage_path=os.path.join(self.tmp, "cap3.json"))
        os.environ["RYN_CODE_CAPACITY_GPTOSS_120B"] = "90000"
        try:
            ans, note = rc.ask(contents("x" * 40_000))
            self.assertIn("GPT-OSS 120B", note)
        finally:
            os.environ.pop("RYN_CODE_CAPACITY_GPTOSS_120B", None)

    def test_token_budget_blocks_groq_after_200k_tokens(self):
        full = FakeBot(gemini=False, groq=True)
        rc = ryn_code.RynCode(full, storage_path=os.path.join(self.tmp, "tpd.json"))
        rc._m("gptoss_120b")["tokens"] = 200_001
        self.assertEqual({m["key"]: m["state"] for m in rc.status()["models"]}["gptoss_120b"], "limit")
        self.assertGreaterEqual({m["key"]: m for m in rc.status()["models"]}["gptoss_120b"]["pct"], 100)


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
