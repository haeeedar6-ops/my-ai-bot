import os
import unittest
from unittest import mock

import ryn_verify


class VerifyTest(unittest.TestCase):
    def test_app_runs_safe_code_only(self):
        with mock.patch.dict(os.environ, {"RYN_APP_MODE": "1"}):
            self.assertEqual(ryn_verify.check("print(1)")[0], "ran")
            self.assertEqual(ryn_verify.check("1/0")[0], "fail")
            self.assertEqual(ryn_verify.check("import os\nos.remove('x')")[0], "syntax_only")
            self.assertEqual(ryn_verify.check("open('x','w')")[0], "syntax_only")

    def test_website_never_runs(self):
        with mock.patch.dict(os.environ, {"RYN_APP_MODE": ""}):
            self.assertEqual(ryn_verify.check("1/0")[0], "syntax_only")
            self.assertEqual(ryn_verify.check("def (")[0], "fail")


if __name__ == "__main__":
    unittest.main()
