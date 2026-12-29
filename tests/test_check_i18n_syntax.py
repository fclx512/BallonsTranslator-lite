"""i18n 调用形状检查回归：字面量放行，不可提取写法与休眠豁免。

Run:
    ./ballontrans_pylibs_win/python.exe tests/test_check_i18n_syntax.py
"""

import json
import os
import os.path as osp
import sys
import tempfile
import unittest
from pathlib import Path

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
sys.path.insert(0, osp.join(APP_ROOT, "scripts"))

import check_i18n_syntax as chk  # noqa: E402


class CheckI18nSyntaxTest(unittest.TestCase):
    def test_literal_calls_pass(self):
        src = '''class W:
    def f(self):
        a = self.tr("plain")
        b = self.tr("with {placeholder}")
        c = self.tr(
            "trailing comma",
        )
        d = QCoreApplication.translate("Ctx", "source")
        e = self.tr("""triple quoted""")
'''
        self.assertEqual(chk.find_problems(src, "ui/x.py"), [])

    def test_non_extractable_shapes_are_reported(self):
        src = '''class W:
    def f(self, var):
        a = self.tr(f"dynamic {var}")
        b = self.tr("left " + var)
        c = self.tr("part one " "part two")
        d = QCoreApplication.translate("Ctx", "part one " "part two")
'''
        msgs = [msg for _, msg in chk.find_problems(src, "ui/x.py")]
        self.assertEqual(len(msgs), 4)
        self.assertTrue(any("f-string" in m for m in msgs))
        self.assertTrue(any("+ var" in m for m in msgs))
        self.assertTrue(any("隐式拼接" in m for m in msgs))

    def test_variable_lookup_and_registered_dynamic_stay_out(self):
        src = '''class W:
    def f(self, var):
        a = self.tr(var)
        b = QCoreApplication.translate(PIE_MENU_TR_CONTEXT, name)
'''
        self.assertEqual(chk.find_problems(src, "ui/pie_menu.py"), [])

    def test_suspended_registry_paths_are_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "scripts" / "audit_registry.json").write_text(
                json.dumps({"suspended": {"ui/dead.py": {}}}), encoding="utf-8"
            )
            old = chk.ROOT
            chk.ROOT = root
            try:
                self.assertEqual(chk._suspended_paths(), {"ui/dead.py"})
            finally:
                chk.ROOT = old

    def test_missing_or_bad_registry_means_no_exemption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = chk.ROOT
            chk.ROOT = root
            try:
                self.assertEqual(chk._suspended_paths(), set())
            finally:
                chk.ROOT = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
