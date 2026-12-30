"""文档引用检查器回归：扩展扫描范围、点分符号与运行时路径豁免。

Run:
    ./ballontrans_pylibs_win/python.exe tests/test_check_docs.py
"""

import os
import os.path as osp
import sys
import tempfile
import unittest
from pathlib import Path

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
sys.path.insert(0, osp.join(APP_ROOT, "scripts"))

import check_docs  # noqa: E402


class CheckDocsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._old_root = check_docs.ROOT
        check_docs.ROOT = self.root
        (self.root / "ui").mkdir()
        (self.root / "ui" / "sample.py").write_text(
            "class Sample:\n    value = 1\n\ndef helper():\n    pass\n",
            encoding="utf-8",
        )
        (self.root / "scripts" / "probes").mkdir(parents=True)
        (self.root / "docs").mkdir()
        (self.root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        (self.root / "scripts" / "README.md").write_text(
            "| `scripts/demo.py` | demo |\n", encoding="utf-8"
        )
        (self.root / "scripts" / "demo.py").write_text("pass\n", encoding="utf-8")
        (self.root / "scripts" / "probes" / "README.md").write_text(
            "`tmp/probe_out.md`\n", encoding="utf-8"
        )

    def tearDown(self):
        check_docs.ROOT = self._old_root
        self._tmp.cleanup()

    def test_valid_repo_and_script_readmes_pass(self):
        (self.root / "AGENTS.md").write_text(
            "`ui/sample.py::Sample.value` `ui/sample.py::helper`\n",
            encoding="utf-8",
        )
        broken, _ = check_docs.scan()
        self.assertEqual(broken, [])
        self.assertEqual(check_docs.check_scripts_readme(), [])

    def test_broken_refs_in_agents_docs_and_script_readmes_are_reported(self):
        (self.root / "AGENTS.md").write_text(
            "`ui/missing.py` `ui/sample.py::missing_symbol` `ui/sample.py:12`\n"
            "[link](docs/nope.md)\n",
            encoding="utf-8",
        )
        (self.root / "scripts" / "probes" / "README.md").write_text(
            "`ui/nope.py`\n", encoding="utf-8"
        )
        broken, _ = check_docs.scan()
        tokens = {token for _, _, token, _ in broken}
        self.assertIn("ui/missing.py", tokens)
        self.assertIn("ui/sample.py::missing_symbol", tokens)
        self.assertIn("`ui/sample.py:12`", tokens)
        self.assertTrue(any("docs/nope.md" in token for token in tokens))
        self.assertIn("ui/nope.py", tokens)

    def test_runtime_tmp_paths_are_skipped(self):
        (self.root / "AGENTS.md").write_text(
            "`tmp/report.md`\n", encoding="utf-8"
        )
        broken, skipped = check_docs.scan()
        self.assertEqual(broken, [])
        self.assertTrue(any(token == "tmp/report.md" for _, _, token, _ in skipped))

    def test_unregistered_script_is_reported(self):
        (self.root / "scripts" / "extra.py").write_text("pass\n", encoding="utf-8")
        self.assertEqual(check_docs.check_scripts_readme(), ["extra.py"])

    def test_dotted_symbol_requires_each_segment(self):
        self.assertTrue(check_docs.symbol_in_file("Sample.value", "class Sample:\n    value = 1"))
        self.assertFalse(check_docs.symbol_in_file("Sample.missing", "class Sample:\n    value = 1"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
