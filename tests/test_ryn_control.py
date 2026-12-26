import unittest

import ryn_control


class ControlTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(ryn_control.parse('{"do":"click","x":5000,"y":1}')["x"], 1000)
        self.assertEqual(ryn_control.parse('x {"do":"press","keys":"ctrl+l"} y')["do"], "press")
        for bad in ('{"do":"rm"}', '{"do":"press","keys":"ctrl+boom"}'):
            with self.assertRaises(ValueError):
                ryn_control.parse(bad)


if __name__ == "__main__":
    unittest.main()
