"""check_docs.py 的契约自检（文档索引 / 脚本登记 / 运行时路径豁免）。

背景：文档索引与 scripts/README 登记原先靠人工检查，容易漂移；gitignore
运行时目录（ballontrans_pylibs_win/）在文档里作为示意路径出现时不应误报。
这些用例覆盖正反两面，防止新守卫变成脆性误报。
"""

import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "check_docs", REPO_ROOT / "scripts" / "check_docs.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


check_docs = _load_module()


class TestDocsIndexCheck(unittest.TestCase):
    def _make_root(self, docs, index_text):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel in docs:
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("# doc\n", encoding="utf-8")
        p = root / check_docs.DOC_INDEX_REL
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(index_text, encoding="utf-8")
        return root

    def test_all_docs_indexed_passes(self):
        root = self._make_root(
            ["docs/基础速查/快捷键.md", "docs/技术实现/设计_说明.md"],
            "| `快捷键.md` | 快捷键 |\n| `设计_说明.md` | 设计 |\n",
        )
        self.assertEqual(check_docs.check_docs_index(root), [])

    def test_missing_doc_is_reported(self):
        root = self._make_root(
            ["docs/基础速查/快捷键.md", "docs/技术实现/未登记.md"],
            "| `快捷键.md` | 快捷键 |\n",
        )
        self.assertEqual(
            check_docs.check_docs_index(root), ["docs/技术实现/未登记.md"]
        )

    def test_special_filename_metacharacters_are_escaped(self):
        name = "a+b_(草案).md"
        root = self._make_root(
            [f"docs/技术实现/{name}"],
            f"| `{name}` | 草案 |\n",
        )
        self.assertEqual(check_docs.check_docs_index(root), [])
        root2 = self._make_root(
            [f"docs/技术实现/{name}"],
            "| `a+b_草案.md` | 近似名不算 |\n",
        )
        self.assertEqual(
            check_docs.check_docs_index(root2), [f"docs/技术实现/{name}"]
        )

    def test_substring_filename_does_not_count_as_indexed(self):
        root = self._make_root(
            ["docs/技术实现/a.md"],
            "| `old_a.md` | 仅子串命中不算 |\n",
        )
        self.assertEqual(check_docs.check_docs_index(root), ["docs/技术实现/a.md"])

    def test_missing_index_file_is_reported(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "docs/基础速查").mkdir(parents=True)
        (root / "docs/基础速查/x.md").write_text("# x\n", encoding="utf-8")
        self.assertEqual(
            check_docs.check_docs_index(root), [check_docs.DOC_INDEX_REL]
        )

    def test_exempt_doc_only_needs_no_index(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "docs/基础速查").mkdir(parents=True)
        (root / "docs/基础速查/经验教训.md").write_text(
            "# log\n", encoding="utf-8"
        )
        self.assertEqual(check_docs.check_docs_index(root), [])

    def test_exempt_doc_is_not_required_in_index(self):
        root = self._make_root(
            ["docs/基础速查/经验教训.md", "docs/基础速查/快捷键.md"],
            "| `快捷键.md` | x |\n",
        )
        self.assertEqual(check_docs.check_docs_index(root), [])


class TestScriptsReadmeCheck(unittest.TestCase):
    def _make_root(self, scripts, readme_text):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        sd = root / "scripts"
        sd.mkdir(parents=True)
        for rel in scripts:
            p = sd / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("\n", encoding="utf-8")
        (sd / "README.md").write_text(readme_text, encoding="utf-8")
        return root

    def test_table_row_registration_passes(self):
        root = self._make_root(
            ["check_x.py", "run_x.bat", "x_y.sh"],
            "| 脚本 | 用途 |\n|---|---|\n"
            "| `scripts/check_x.py` | x |\n"
            "| `scripts/run_x.bat` | x |\n"
            "| `scripts/x_y.sh` | x |\n",
        )
        self.assertEqual(check_docs.check_scripts_readme(root), [])

    def test_prose_mention_is_not_registration(self):
        root = self._make_root(
            ["check_x.py"],
            "说明里提到 scripts/check_x.py，但没有表格行。\n",
        )
        self.assertEqual(check_docs.check_scripts_readme(root), ["check_x.py"])

    def test_special_filename_metacharacters_are_escaped(self):
        root = self._make_root(
            ["a+b.py"],
            "| `scripts/a+b.py` | x |\n",
        )
        self.assertEqual(check_docs.check_scripts_readme(root), [])
        root2 = self._make_root(
            ["a+b.py"],
            "| `scripts/aab.py` | 错名 |\n",
        )
        self.assertEqual(check_docs.check_scripts_readme(root2), ["a+b.py"])

    def test_subdir_and_non_scripts_are_exempt(self):
        root = self._make_root(
            ["ok.py", "probes/helper.py", "notes.txt"],
            "| `scripts/ok.py` | x |\n",
        )
        self.assertEqual(check_docs.check_scripts_readme(root), [])


class TestLineReferenceGuard(unittest.TestCase):
    def test_single_and_range_line_refs_are_detected(self):
        for text in (
            "`ui/configpanel.py:123`",
            "`utils/structures.py:28-38`",
        ):
            self.assertIsNotNone(check_docs.LINE_REF.search(text), text)

    def test_symbol_ref_is_not_line_ref(self):
        for text in (
            "`ui/configpanel.py::DEFAULT_SHORTCUTS`",
            "`docs/基础速查/快捷键.md`",
        ):
            self.assertIsNone(check_docs.LINE_REF.search(text), text)


class TestRuntimePathExemption(unittest.TestCase):
    def test_gitignored_runtime_prefix_is_skipped(self):
        token = "ballontrans_pylibs_win/Lib/site-packages/onnxocr/operators.py"
        self.assertIsNone(check_docs.resolve_path(token, set()))

    def test_release_assets_prefix_is_skipped(self):
        self.assertIsNone(
            check_docs.resolve_path("release_assets/patchmatch_inpaint.dll", set())
        )

    def test_normal_repo_path_still_resolves(self):
        p = check_docs.resolve_path("scripts/check_docs.py", set())
        self.assertIsNotNone(p)
        self.assertTrue(Path(p).is_file())

    def test_missing_normal_path_is_still_checked(self):
        p = check_docs.resolve_path("scripts/definitely_missing_file.py", set())
        self.assertIsNotNone(p)
        self.assertFalse(Path(p).exists())


if __name__ == "__main__":
    unittest.main()
