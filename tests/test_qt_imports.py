"""qtpy 导入约束检查器的正反例回归（纯 AST）。

规则：应用代码统一 `from qtpy...`，不直接导入 PyQt5/PyQt6/PySide2/PySide6。
用例覆盖：注释/字符串/文档串里的字样不误报；各种 import 形态被拦截；
合法豁免路径放行；当前仓库扫描通过。
"""

import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "check_qt_imports", REPO_ROOT / "scripts" / "check_qt_imports.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


qt_imports = _load_module()


class TestFindDirectImports(unittest.TestCase):
    def test_qtpy_import_is_allowed(self):
        src = "from qtpy.QtCore import QCoreApplication\nimport qtpy\n"
        self.assertEqual(qt_imports.find_direct_qt_imports(src), [])

    def test_from_and_import_forms_are_flagged(self):
        src = (
            "from PyQt6.QtCore import QCoreApplication\n"
            "import PyQt6.QtGui as g\n"
            "from PyQt5 import QtCore\n"
            "import PySide6.QtWidgets\n"
        )
        hits = qt_imports.find_direct_qt_imports(src)
        self.assertEqual([h[0] for h in hits], [1, 2, 3, 4])
        self.assertEqual(
            [h[1] for h in hits], ["PyQt6", "PyQt6", "PyQt5", "PySide6"]
        )

    def test_comments_strings_and_docstrings_are_ignored(self):
        src = (
            '"""from PyQt6.QtCore import QCoreApplication"""\n'
            "# import PyQt6.QtGui\n"
            "text = 'from PyQt6.QtWidgets import QWidget'\n"
        )
        self.assertEqual(qt_imports.find_direct_qt_imports(src), [])


class TestScanAndExemptions(unittest.TestCase):
    def _make_root(self, files):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return root

    def test_direct_import_in_scan_dirs_is_reported(self):
        root = self._make_root(
            {"ui/panel.py": "from PyQt6.QtWidgets import QWidget\n"}
        )
        problems, _ = qt_imports.scan(root)
        self.assertEqual(len(problems), 1)
        self.assertIn("ui/panel.py", problems[0])

    def test_valid_exemption_path_passes(self):
        root = self._make_root(
            {
                "ui/framelesswindow/win32_utils.py": (
                    "if USE_PYSIDE6:\n"
                    "    from PySide6.QtCore import QVersionNumber\n"
                )
            }
        )
        problems, allowed = qt_imports.scan(root)
        self.assertEqual(problems, [])
        self.assertEqual(len(allowed), 1)
        self.assertEqual(allowed[0][0], "ui/framelesswindow/win32_utils.py")

    def test_launch_and_scripts_scope(self):
        root = self._make_root(
            {
                "launch.py": "import PyQt5\n",
                "tests/test_x.py": "from PyQt6 import QtCore\n",
            }
        )
        problems, _ = qt_imports.scan(root)
        self.assertEqual(len(problems), 1)
        self.assertIn("launch.py", problems[0])

    def test_current_repo_passes(self):
        problems, _ = qt_imports.scan()
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
