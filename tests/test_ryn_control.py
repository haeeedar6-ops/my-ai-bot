import unittest
from unittest import mock

import ryn_control as c


def bot(reply):
    b = mock.MagicMock()
    b.client = None
    b.ask_gemini.return_value = reply
    return b


class ControlTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(c.parse('{"actions":[{"do":"click","x":5000,"y":1}]}')["actions"][0]["x"], 1000)
        self.assertTrue(c.parse('{"actions":[{"do":"press","keys":"alt+f4"}]}')["risky"])
        with self.assertRaises(ValueError):
            c.parse('{"actions":[{"do":"rm"}]}')

    def test_runs_safe_and_waits_on_risky(self):
        with mock.patch.object(c, "_release_focus"), mock.patch.object(c, "_grab", return_value=b"x"), \
                mock.patch.object(c, "execute") as ex, mock.patch.object(c.time, "sleep"):
            out = c.step(bot('{"actions":[{"do":"type","text":"a"}]}'), {"task": "t"})
            self.assertEqual(ex.call_count, 1)
            risky = bot('{"actions":[{"do":"type","text":"b"}],"risky":true}')
            out = c.step(risky, {"next": out["id"]})
            self.assertTrue(out["confirm"])
            self.assertEqual(ex.call_count, 1)
            c.step(bot('{"actions":[{"do":"done"}]}'), {"next": out["id"], "ok": True})
            self.assertEqual(ex.call_count, 2)

    def test_open_known_app_needs_no_model(self):
        b = bot("")
        with mock.patch.object(c, "_release_focus"), mock.patch.object(c, "execute") as ex:
            self.assertTrue(c.step(b, {"task": "افتح المفكرة"})["done"])
        ex.assert_called_once_with({"do": "open", "app": "notepad"})
        b.ask_gemini.assert_not_called()

    def test_page_sends_guard_header(self):
        self.assertIn("'X-Requested-With':'astra'", c.PAGE)


if __name__ == "__main__":
    unittest.main()
