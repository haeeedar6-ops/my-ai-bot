"""اختبارات Ryn code الجديد: نماذج محلية + Gemini للبحث والاحتياط (بدون شبكة ولا llama-server حقيقي)."""
import os
os.environ.setdefault("RYN_LOCAL", "1")  # لاختبار الكود المحلي القديم
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ryn_code  # noqa: E402
import ryn_local  # noqa: E402


class PE(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def contents(text):
    return [SimpleNamespace(role="user", parts=[SimpleNamespace(text=text)])]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.models = os.path.join(self.tmp, "models")
        os.makedirs(self.models)
        reg = os.path.join(self.tmp, "ryn_models.json")
        json.dump({"models_dir": "models", "local": [
            {"id": "ds", "label": "DS", "file": "deepseek-coder-6.7b-instruct.Q4_K_M.gguf", "role": "code", "ctx": 4096, "tier": 2},
            {"id": "qw", "label": "QW", "file": "qwen2.5-coder-1.5b-instruct-q8_0.gguf", "role": "code", "ctx": 8192, "tier": 3},
            {"id": "sm", "label": "SM", "file": "SmolLM2-1.7B-Instruct*.gguf", "role": "chat", "ctx": 4096, "tier": 3},
        ]}, open(reg, "w"))
        for n in ("deepseek-coder-6.7b-instruct.Q4_K_M.gguf", "qwen2.5-coder-1.5b-instruct-q8_0.gguf",
                  "SmolLM2-1.7B-Instruct-Q8_0.gguf"):
            open(os.path.join(self.models, n), "wb").write(b"x")
        self.env = mock.patch.dict(os.environ, {"RYN_MODELS_JSON": reg, "RYN_DATA_DIR": self.tmp,
                                                 "RYN_LLAMA_SERVER": os.path.join(self.tmp, "llama-server")})
        self.env.start()
        open(os.path.join(self.tmp, "llama-server"), "w").write("x")
        self.calls = []
        self.bot = SimpleNamespace(client=object(), ProviderError=PE, CODE_SYSTEM_PROMPT="sys", get_system_prompt=lambda: "sys")
        self.rc = ryn_code.RynCode(self.bot)
        self.local_fail = set()
        self.gem_fail = None

        def fake_local(c, cts, extra):
            self.calls.append(c[0])
            if c[0] in self.local_fail:
                raise RuntimeError("boom")
            return "local:" + c[0]

        def fake_gem(model, cts, extra="", search=False):
            self.calls.append(("g", model, search))
            if self.gem_fail:
                raise self.gem_fail
            return "gem:" + model

        self.rc._call_local = fake_local
        self.rc._call_gemini = fake_gem

    def tearDown(self):
        self.env.stop()


class TestRouting(Base):
    def test_registry_finds_files_and_patterns(self):
        ms = {m["id"]: m for m in ryn_local.local_models()}
        self.assertTrue(all(m["path"] for m in ms.values()))
        self.assertTrue(ms["sm"]["path"].endswith("Q8_0.gguf"))

    def test_chat_goes_to_chat_model(self):
        ans, note = self.rc.ask(contents("what is the capital of France"))
        self.assertEqual(ans, "local:sm")

    def test_code_goes_to_code_model_by_tier(self):
        ans, _ = self.rc.ask(contents("اكتب لي دالة python بترتب قائمة"))
        self.assertEqual(ans, "local:ds")

    def test_web_request_goes_to_gemini_with_search(self):
        ans, _ = self.rc.ask(contents("ابحث على الانترنت عن آخر إصدار من flask"))
        self.assertTrue(ans.startswith("gem:"))
        self.assertTrue(self.calls[0][2])

    def test_local_failure_falls_back_to_gemini(self):
        self.local_fail = {"ds", "qw", "sm"}
        ans, note = self.rc.ask(contents("اكتب كود python"))
        self.assertTrue(ans.startswith("gem:"))
        self.assertIn("تحوّل تلقائي", note)

    def test_manual_selection_is_first(self):
        self.rc.update_settings(mode="manual", selected="qw")
        ans, _ = self.rc.ask(contents("what is the capital of France"))
        self.assertEqual(ans, "local:qw")

    def test_manual_still_escalates_when_web_needed(self):
        self.rc.update_settings(mode="manual", selected="qw")
        ans, _ = self.rc.ask(contents("search for the latest news"))
        self.assertTrue(ans.startswith("gem:"))

    def test_images_need_gemini(self):
        ans, _ = self.rc.ask(contents("وصف الصورة"), text_only=False)
        self.assertTrue(ans.startswith("gem:"))

    def test_too_big_for_local_goes_gemini(self):
        ans, _ = self.rc.ask(contents("x" * 30000))
        self.assertTrue(ans.startswith("gem:"))

    def test_daily_limit_blocks_gemini_not_local(self):
        self.gem_fail = PE(429, "quota exceeded per day")
        self.rc.ask(contents("hello"))   # محلي يجاوب
        with self.assertRaises(PE):
            self.local_fail = {"ds", "qw", "sm"}
            self.rc.ask(contents("hello"))
        st = self.rc.status()
        g = next(m for m in st["models"] if m["key"] == "gemini_38_flash")
        self.assertEqual(g["state"], "limit")
        l = next(m for m in st["models"] if m["key"] == "ds")
        self.assertEqual(l["limit"], 0)


class TestStatusAndSettings(Base):
    def test_missing_file_and_binary_states(self):
        os.remove(os.path.join(self.models, "qwen2.5-coder-1.5b-instruct-q8_0.gguf"))
        st = {m["key"]: m for m in self.rc.status()["models"]}
        self.assertEqual(st["qw"]["state"], "nofile")
        self.assertEqual(st["ds"]["state"], "ok")

    def test_no_models_no_key_message(self):
        self.rc.b.client = None
        for f in os.listdir(self.models):
            os.remove(os.path.join(self.models, f))
        with self.assertRaises(PE):
            self.rc.ask(contents("hi"))

    def test_settings_roundtrip_masks_key(self):
        self.rc.update_settings(gemini_api_key="AIzaSyABCDEFGHIJKL1234")
        s = self.rc.get_settings()
        self.assertTrue(s["gemini_key_set"])
        self.assertNotIn("ABCDEFGH", json.dumps(s))
        rc2 = ryn_code.RynCode(self.bot)
        self.assertTrue(rc2.get_settings()["gemini_key_set"])

    def test_add_and_remove_model(self):
        ryn_local.add_model({"id": "new1", "label": "N", "file": "n.gguf", "role": "code", "ctx": 2048, "tier": 3})
        self.assertIn("new1", [m["id"] for m in ryn_local.local_models()])
        self.assertIsNone(ryn_local.clean_entry({"id": "x", "file": "../evil.gguf"}))
        ryn_local.remove_model("new1")
        self.assertNotIn("new1", [m["id"] for m in ryn_local.local_models()])

    def test_selected_must_exist(self):
        self.rc.update_settings(mode="manual", selected="nope")
        self.assertEqual(self.rc.get_settings()["selected"], "")



class TestAirLLMIdeas(Base):
    def test_plan_load_ram_vs_stream(self):
        m = {"path": os.path.join(self.models, "qwen2.5-coder-1.5b-instruct-q8_0.gguf"), "ctx": 4096}
        big = 4 * 1024 ** 3
        with open(m["path"], "wb") as f:
            f.truncate(big)
        self.assertEqual(ryn_local.plan_load(m, {"total": 16 * 1024 ** 3, "avail": 12 * 1024 ** 3})["mode"], "ram")
        p = ryn_local.plan_load(m, {"total": 6 * 1024 ** 3, "avail": 3 * 1024 ** 3})
        self.assertEqual(p["mode"], "stream")
        self.assertLessEqual(p["ctx"], 2048)
        self.assertEqual(ryn_local.plan_load(m, {"total": 0, "avail": 0})["mode"], "unknown")

    def test_prewarm_reads_up_to_budget(self):
        path = os.path.join(self.models, "SmolLM2-1.7B-Instruct-Q8_0.gguf")
        with open(path, "wb") as f:
            f.write(b"a" * 100000)
        t = ryn_local.prewarm(path, 50000, chunk=10000)
        t.join(5)
        self.assertFalse(t.is_alive())

    def test_mem_info_has_keys(self):
        mi = ryn_local.mem_info()
        self.assertIn("avail", mi)
        self.assertIn("total", mi)

    def test_status_exposes_run_mode_and_speed(self):
        ryn_local.RUNTIME.stats["qw"] = {"tps": 4.2, "load_s": 3.1}
        st = {m["key"]: m for m in self.rc.status()["models"]}
        self.assertEqual(st["qw"]["speed"], 4.2)
        self.assertIn(st["qw"]["run_mode"], ("ram", "stream", "unknown"))
        self.assertEqual(st["gemini_38_flash"]["speed"], 0)
        ryn_local.RUNTIME.stats.clear()

    def test_idle_reaper_stops_runtime(self):
        rt = ryn_local.LocalRuntime()
        rt._proc = mock.Mock(poll=lambda: None)
        rt._proc.terminate = mock.Mock()
        rt._proc.wait = mock.Mock()
        rt._loaded, rt._last_used = "qw", 0.0
        with mock.patch.dict(os.environ, {"RYN_LOCAL_IDLE_SECONDS": "1"}), \
                mock.patch.object(ryn_local.time, "sleep", lambda s: None):
            rt._reap_loop()
        self.assertEqual(rt._loaded, "")



class TestDropInFolder(Base):
    def test_any_gguf_is_discovered_without_registry(self):
        open(os.path.join(self.models, "My-Coder-7B-Q4.gguf"), "wb").write(b"x")
        open(os.path.join(self.models, "Tiny-Chat.gguf"), "wb").write(b"x")
        ms = {m["id"]: m for m in ryn_local.local_models()}
        self.assertIn("auto_my_coder_7b_q4", ms)
        self.assertEqual(ms["auto_my_coder_7b_q4"]["role"], "code")
        self.assertEqual(ms["auto_tiny_chat"]["role"], "chat")
        self.assertTrue(ms["auto_tiny_chat"]["path"])

    def test_registered_files_are_not_duplicated(self):
        ids = [m["id"] for m in ryn_local.local_models()]
        self.assertEqual(len([i for i in ids if i.startswith("auto_")]), 0)

    def test_llama_server_found_inside_models_folder(self):
        with mock.patch.dict(os.environ, {"RYN_LLAMA_SERVER": ""}):
            open(os.path.join(self.models, "llama-server.exe"), "w").write("x")
            self.assertTrue(ryn_local.server_binary().endswith("llama-server.exe"))

    def test_auto_model_is_usable_in_chain(self):
        open(os.path.join(self.models, "Another-Model.gguf"), "wb").write(b"x")
        keys = [c[0] for c in self.rc.chain()]
        self.assertIn("auto_another_model", keys)



class TestDeviceFolder(Base):
    def _plain_registry(self):
        reg = os.path.join(self.tmp, "plain.json")
        json.dump({"models_dir": "", "local": []}, open(reg, "w"))
        return reg

    def test_default_is_on_device_outside_project(self):
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        with mock.patch.dict(os.environ, {"RYN_MODELS_JSON": self._plain_registry(), "HOME": home, "USERPROFILE": home,
                                           "RYN_MODELS_DIR": ""}), \
                mock.patch.object(ryn_local, "is_android", lambda: False):
            d = ryn_local.models_dir(ryn_local.load_registry())
            self.assertEqual(d, os.path.join(home, "RynModels"))
            self.assertTrue(os.path.isdir(d))            # بينعمل لحاله
            open(os.path.join(d, "Some-Coder.gguf"), "wb").write(b"x")
            self.assertIn("auto_some_coder", [m["id"] for m in ryn_local.local_models()])

    def test_user_folder_overrides_and_is_saved(self):
        newdir = os.path.join(self.tmp, "my models")
        self.rc.update_settings(models_dir=newdir)
        self.assertTrue(os.path.isdir(newdir))
        self.assertEqual(ryn_local.models_dir(ryn_local.load_registry()), newdir)
        self.assertEqual(self.rc.status()["models_dir"], newdir)
        self.assertEqual(self.rc.get_settings()["models_dir"], newdir)

    def test_relative_or_empty_path_rejected(self):
        with self.assertRaises(ValueError):
            ryn_local.check_models_dir("models")
        with self.assertRaises(ValueError):
            ryn_local.check_models_dir("")

    def test_android_default_path(self):
        with mock.patch.object(ryn_local, "is_android", lambda: True), \
                mock.patch.object(ryn_local.os.path, "isdir", lambda p: p == "/storage/emulated/0"):
            self.assertEqual(ryn_local.default_models_dir(), "/storage/emulated/0/RynModels")



@unittest.skipUnless(__import__("shutil").which("node"), "node غير متوفر")
class TestChatMemoryJs(unittest.TestCase):
    def test_per_chat_memory_harness(self):
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run(["node", os.path.join(root, "tests", "chat_memory_harness.js")],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)



class TestThinkingLevels(Base):
    def _setup_levels(self):
        reg = os.path.join(self.tmp, "ryn_models.json")
        d = json.load(open(reg))
        d["levels"] = {"low": "sm", "medium": "qw", "high": "ds"}
        json.dump(d, open(reg, "w"))
        return ryn_code.RynCode(self.bot, storage_path=os.path.join(self.tmp, "s2.json"),
                                settings_path=os.path.join(self.tmp, "set2.json"))

    def test_default_level_is_medium_and_selects_qwen(self):
        rc = self._setup_levels()
        st = rc.status()
        self.assertEqual(st["level"], "medium")
        self.assertEqual([l["key"] for l in st["levels"]], ["low", "medium", "high"])
        self.assertEqual(st["selected"], "qw")

    def test_levels_route_to_their_models(self):
        rc = self._setup_levels()
        rc._call_local = lambda c, cts, extra: "local:" + c[0]
        rc._call_gemini = lambda *a, **k: "gem"
        for level, mid in (("low", "sm"), ("medium", "qw"), ("high", "ds")):
            self.assertTrue(rc.set_level(level))
            ans, _ = rc.ask(contents("اكتب لي كود python"))
            self.assertEqual(ans, "local:" + mid)

    def test_level_still_escalates_to_gemini_for_web(self):
        rc = self._setup_levels()
        rc._call_local = lambda c, cts, extra: "local"
        rc._call_gemini = lambda model, cts, extra="", search=False: "gem-search" if search else "gem"
        rc.set_level("low")
        ans, _ = rc.ask(contents("ابحث على الانترنت عن آخر إصدار من flask"))
        self.assertEqual(ans, "gem-search")

    def test_unknown_level_rejected_and_persisted(self):
        rc = self._setup_levels()
        self.assertFalse(rc.set_level("ultra"))
        rc.set_level("high")
        rc2 = ryn_code.RynCode(self.bot, storage_path=os.path.join(self.tmp, "s2.json"),
                               settings_path=os.path.join(self.tmp, "set2.json"))
        self.assertEqual(rc2.level(), "high")
        self.assertEqual(rc2.status()["selected"], "ds")


if __name__ == "__main__":
    unittest.main()
