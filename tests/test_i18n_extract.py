"""i18n 提取器回归：含 ``{}`` 占位符的句式与 Python 转义也必须可见。

Run:
    ./ballontrans_pylibs_win/python.exe -m unittest tests.test_i18n_extract -v
"""

import os
import os.path as osp
import sys
import unittest

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
sys.path.insert(0, osp.join(APP_ROOT, "scripts"))

import i18n_check  # noqa: E402
from i18n_common import extract_tr_calls  # noqa: E402


class ExtractTrCallsTest(unittest.TestCase):
    def test_brace_format_string_is_extracted(self):
        src = '''class Card:
    def f(self):
        return self.tr("Missing: {fields}").format(fields="x")
'''
        self.assertIn(("Card", "Missing: {fields}"), list(extract_tr_calls(src)))

    def test_escapes_are_decoded(self):
        src = '''class Widget:
    def f(self):
        return self.tr(
            "  \\u2026 and {n} more",
        )
'''
        self.assertIn(("Widget", "  … and {n} more"), list(extract_tr_calls(src)))

        src_nl = '''class Widget:
    def f(self):
        return self.tr("Line: {a}\\nNext")
'''
        self.assertIn(("Widget", "Line: {a}\nNext"), list(extract_tr_calls(src_nl)))

    def test_explicit_context_mixed_quotes(self):
        src = '''
def f():
    return QCoreApplication.translate("Ctx", 'HTTP {code}: {text}')
'''
        self.assertIn(("Ctx", "HTTP {code}: {text}"), list(extract_tr_calls(src)))

    def test_non_literal_and_other_receivers_stay_out(self):
        src = '''class Widget:
    def f(self, var):
        a = self.tr(f"动态 {var}")
        b = self.tr("part1 " "part2")
        c = self.tr(var)
        d = other.tr("Not mine")
        e = self.tr("Chunk " + var)
'''
        self.assertEqual(list(extract_tr_calls(src)), [])


class MissingOrphanTest(unittest.TestCase):
    def test_brace_entries_are_checked_like_normal_entries(self):
        calls = {("Ctx", "Missing: {fields}")}
        ts = {
            ("Ctx", "Missing: {fields}"),
            ("Ctx", "Stale {n} entry"),
        }
        missing, orphans, expected = i18n_check.find_missing_and_orphans(ts, calls)
        self.assertEqual(missing, [])
        self.assertEqual(orphans, [("Ctx", "Stale {n} entry")])
        self.assertEqual(expected, [])

    def test_missing_brace_entry_is_reported(self):
        missing, orphans, _ = i18n_check.find_missing_and_orphans(
            set(), {("Ctx", "Missing: {fields}")}
        )
        self.assertEqual(missing, [("Ctx", "Missing: {fields}")])
        self.assertEqual(orphans, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
