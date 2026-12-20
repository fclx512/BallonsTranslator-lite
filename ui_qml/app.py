"""PySide6 + Qt Quick entry point for the Phase-1 migration spike.

Run from the repository root::

    .venv/Scripts/python.exe -m ui_qml --lang zh_CN

The spike only launches standalone QML windows (no ``QQuickWidget`` and no
QtWidgets import) so it cannot mix PyQt6/PySide6 in one process.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QTranslator, QUrl
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterSingletonInstance
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtQuick import QQuickWindow

from utils import shared
from utils.config import pcfg

from .nav_model import NavItemModel
from .settings_controller import SettingsController
from .theme_bridge import ThemeBridge

ROOT = Path(__file__).resolve().parent.parent
QML_DIR = ROOT / "qml"
QML_ENTRY = QML_DIR / "SettingsWindow.qml"
TRANSLATE_DIR = ROOT / "translate"


@dataclass
class QmlAppContext:
    app: QGuiApplication
    engine: QQmlApplicationEngine
    theme: ThemeBridge
    controller: SettingsController
    nav_model: NavItemModel
    translator: QTranslator | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def window(self) -> QQuickWindow | None:
        roots = self.engine.rootObjects()
        return roots[0] if roots and isinstance(roots[0], QQuickWindow) else None


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PySide6/QML settings spike")
    parser.add_argument(
        "--lang",
        default=None,
        choices=("zh_CN", "English"),
        help="UI language (default: pcfg.display_lang)",
    )
    parser.add_argument(
        "--theme",
        choices=("antheia", "eva"),
        default=None,
        help="Theme family override for this run",
    )
    parser.add_argument("--dark", action="store_true", help="Start in dark mode")
    parser.add_argument(
        "--no-persist",
        action="store_true",
        help="Do not write changes to config/config.json",
    )
    return parser.parse_args(argv)


def _install_translator(app: QGuiApplication, lang: str) -> QTranslator | None:
    if lang not in ("zh_CN",):
        return None
    translator = QTranslator(app)
    if translator.load(lang, str(TRANSLATE_DIR)):
        app.installTranslator(translator)
        return translator
    return None


def create_qml_app(
    argv: list[str] | None = None,
    *,
    persist: bool | None = None,
    lang: str | None = None,
) -> QmlAppContext:
    """Build the QGuiApplication, Python singletons and load SettingsWindow.qml."""
    args = _parse_args(list(argv or []))
    if persist is None:
        persist = not args.no_persist

    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        QQuickStyle.setStyle("Basic")
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    chosen_lang = lang or args.lang or str(getattr(pcfg, "display_lang", "English"))
    translator = _install_translator(app, chosen_lang)

    theme = ThemeBridge()
    app.setFont(QFont(theme.fontFamily))
    controller = SettingsController(theme, persist=persist)
    nav_model = NavItemModel()

    if args.theme is not None:
        controller.setThemeFamily(1 if args.theme == "eva" else 0)
    if args.dark:
        controller.setDarkMode(True)

    # Register explicit singletons instead of scattering setContextProperty calls.
    qmlRegisterSingletonInstance(
        ThemeBridge, "Ballons.Backend", 1, 0, "ThemeBridge", theme
    )
    qmlRegisterSingletonInstance(
        SettingsController, "Ballons.Backend", 1, 0, "Settings", controller
    )
    qmlRegisterSingletonInstance(
        NavItemModel, "Ballons.Backend", 1, 0, "NavModel", nav_model
    )

    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(
        lambda items: warnings.extend(item.toString() for item in items)
    )
    engine.addImportPath(str(QML_DIR))
    engine.load(QUrl.fromLocalFile(str(QML_ENTRY)))
    if not engine.rootObjects():
        raise RuntimeError(
            "Could not load QML settings window:\n" + "\n".join(warnings)
        )

    return QmlAppContext(
        app=app,
        engine=engine,
        theme=theme,
        controller=controller,
        nav_model=nav_model,
        translator=translator,
        warnings=warnings,
    )


def run(argv: list[str] | None = None) -> int:
    context = create_qml_app(argv)
    app = context.app
    window = context.window
    if window is not None:
        window.show()
    if context.warnings:
        print("\n".join(context.warnings), file=sys.stderr)
    return app.exec()


def main() -> int:
    # Offscreen rendering on Windows needs a font directory for QML text.
    if os.name == "nt" and os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    return run(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
