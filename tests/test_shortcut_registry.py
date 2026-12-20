"""快捷键登记契约检查器的正反例回归（纯 AST，无需 QApplication）。

把 `docs/基础速查/快捷键.md` 的规则固化为可执行检查后，这些用例保证检查器
不会漏报（少显示名/漏注册/新增 setShortcut）也不会误报（docstring 提及、
注释/字符串里的 setShortcut、子目录豁免）。
"""

import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "check_shortcut_registry",
        REPO_ROOT / "scripts" / "check_shortcut_registry.py",
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


shortcuts = _load_module()


class TestConfigConsistency(unittest.TestCase):
    def test_consistent_tables_pass(self):
        src = (
            "DEFAULT_SHORTCUTS = {'a': ['Ctrl+A'], 'b': []}\n"
            "_ACTION_NAMES = {'a': 'A', 'b': 'B'}\n"
            "_SHORTCUT_GROUPS = [('G', ['a', 'b'])]\n"
        )
        defs = shortcuts.extract_config_defs(src)
        self.assertIsNotNone(defs)
        self.assertEqual(shortcuts.check_config_consistency(defs), [])

    def test_missing_display_name_and_group_fail(self):
        src = (
            "DEFAULT_SHORTCUTS = {'a': ['Ctrl+A'], 'b': []}\n"
            "_ACTION_NAMES = {'a': 'A'}\n"
            "_SHORTCUT_GROUPS = [('G', ['a'])]\n"
        )
        problems = shortcuts.check_config_consistency(
            shortcuts.extract_config_defs(src)
        )
        joined = "\n".join(problems)
        self.assertIn("'b'", joined)
        self.assertIn("_ACTION_NAMES", joined)
        self.assertIn("_SHORTCUT_GROUPS", joined)

    def test_extra_name_and_duplicate_group_fail(self):
        src = (
            "DEFAULT_SHORTCUTS = {'a': [], 'b': []}\n"
            "_ACTION_NAMES = {'a': 'A', 'b': 'B', 'ghost': 'G'}\n"
            "_SHORTCUT_GROUPS = [('G1', ['a', 'b']), ('G2', ['a'])]\n"
        )
        problems = shortcuts.check_config_consistency(
            shortcuts.extract_config_defs(src)
        )
        joined = "\n".join(problems)
        self.assertIn("'ghost'", joined)
        self.assertIn("重复", joined)

    def test_missing_tables_reported(self):
        self.assertEqual(
            len(shortcuts.check_config_consistency(None)), 1
        )


class TestRegistrationExtraction(unittest.TestCase):
    def _defs(self):
        return shortcuts.extract_config_defs(
            "DEFAULT_SHORTCUTS = {'a': [], 'hand_tool': []}\n"
            "_ACTION_NAMES = {'a': 'A', 'hand_tool': 'H'}\n"
            "_SHORTCUT_GROUPS = [('G', ['a', 'hand_tool'])]\n"
        )

    def test_registration_via_call_and_mapping_passes(self):
        src = (
            "class W:\n"
            "    def _install_shortcuts(self):\n"
            "        self.shortcut_registry['a'] = self._make_shortcuts('a', None)\n"
            "        drawpanel_info = {'hand': 'hand_tool'}\n"
            "        for tool, action_id in drawpanel_info.items():\n"
            "            self._get_shortcut_keys(action_id)\n"
        )
        registered = shortcuts.extract_install_shortcuts(src)
        self.assertEqual(registered, {"a", "hand_tool"})
        self.assertEqual(
            shortcuts.check_registration(self._defs(), registered), []
        )

    def test_missing_registration_is_reported(self):
        src = (
            "class W:\n"
            "    def _install_shortcuts(self):\n"
            "        self._make_shortcuts('a', None)\n"
        )
        problems = shortcuts.check_registration(
            self._defs(), shortcuts.extract_install_shortcuts(src)
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("hand_tool", problems[0])

    def test_docstring_mention_does_not_count_as_registration(self):
        src = (
            "class W:\n"
            "    def _install_shortcuts(self):\n"
            "        '''mentions 'a' and 'hand_tool' only'''\n"
            "        self._make_shortcuts('a', None)\n"
        )
        registered = shortcuts.extract_install_shortcuts(src)
        self.assertEqual(registered, {"a"})

    def test_unknown_registered_action_is_reported(self):
        src = (
            "class W:\n"
            "    def _install_shortcuts(self):\n"
            "        self._make_shortcuts('alias', None)\n"
            "        self._make_shortcuts('hand_tool', None)\n"
        )
        problems = shortcuts.check_registration(
            self._defs(), shortcuts.extract_install_shortcuts(src)
        )
        self.assertTrue(any("'alias'" in p for p in problems))


class TestSetShortcutLint(unittest.TestCase):
    def test_comments_and_strings_are_ignored(self):
        src = (
            "# QAction.setShortcut(x)\n"
            "text = 'setShortcut()'\n"
            "'''docstring setShortcut()'''\n"
        )
        self.assertEqual(shortcuts.find_set_shortcut_calls(src), [])

    def test_real_calls_are_counted(self):
        src = "a.setShortcut(k)\nQShortcut(k, self)\nobj.setShortcut(x)\n"
        self.assertEqual(len(shortcuts.find_set_shortcut_calls(src)), 2)

    def _make_ui(self, files):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return root

    def test_baseline_and_exemption(self):
        root = self._make_ui(
            {
                "ui/context_menu_config.py": "act.setShortcut(k)\n",
                "ui/ok.py": "QShortcut(k, self)\n",
            }
        )
        problems, _ = shortcuts.check_set_shortcut_usage(
            root, allowance={"ui/context_menu_config.py": 1}
        )
        self.assertEqual(problems, [])

    def test_new_set_shortcut_is_reported(self):
        root = self._make_ui({"ui/new.py": "act.setShortcut(k)\n"})
        problems, _ = shortcuts.check_set_shortcut_usage(root, allowance={})
        self.assertEqual(len(problems), 1)
        self.assertIn("ui/new.py", problems[0])


class TestRepositoryPasses(unittest.TestCase):
    def test_current_repo_contract(self):
        problems = []
        config_src = (REPO_ROOT / "ui" / "configpanel.py").read_text(
            encoding="utf-8"
        )
        main_src = (REPO_ROOT / "ui" / "mainwindow.py").read_text(
            encoding="utf-8"
        )
        defs = shortcuts.extract_config_defs(config_src)
        problems.extend(shortcuts.check_config_consistency(defs))
        problems.extend(
            shortcuts.check_registration(
                defs, shortcuts.extract_install_shortcuts(main_src)
            )
        )
        sc_problems, _ = shortcuts.check_set_shortcut_usage()
        problems.extend(sc_problems)
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
