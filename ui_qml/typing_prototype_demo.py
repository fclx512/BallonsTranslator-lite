"""Isolated, interactive QML typing-workspace prototype.

Run from the repository root::

    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe \
        -m ui_qml.typing_prototype_demo

The prototype loads the deterministic parity fixture from ``tmp/`` into the
real ``MainWindowController`` so canvas rendering, fonts and undo are real,
without touching the default main window, user projects or persistent config.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from scripts.test_config_sandbox import install_config_sandbox

_SANDBOX = install_config_sandbox()

from PySide6.QtCore import QEventLoop, QTimer, QTranslator, QUrl  # noqa: E402
from PySide6.QtGui import QFont, QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterSingletonInstance  # noqa: E402
from PySide6.QtQuick import QQuickWindow  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

from .main_window_controller import (  # noqa: E402
    BlockTextProvider,
    MainWindowController,
    PageListModel,
    ProjectImageProvider,
    TextBlockModel,
    ThumbnailProvider,
)
from .parity_fixture import ensure_parity_project  # noqa: E402
from .theme_bridge import ThemeBridge  # noqa: E402
from .typing_prototype_controller import TypingPrototypeBridge  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
QML_DIR = ROOT / "qml"
QML_ENTRY = QML_DIR / "typing_prototype" / "TypingWorkspace.qml"
COLOR_PALETTE_QML = QML_DIR / "dialogs" / "ColorPaletteDialog.qml"
DEFAULT_FIXTURE_DIR = ROOT / "tmp" / "typing_prototype_agent" / "workspace_sample"


@dataclass
class TypingPrototypeContext:
    app: QGuiApplication
    engine: QQmlApplicationEngine
    theme: ThemeBridge
    controller: MainWindowController
    bridge: TypingPrototypeBridge
    image_provider: ProjectImageProvider
    thumbnail_provider: ThumbnailProvider
    block_text_provider: BlockTextProvider
    fixture_dir: Path
    warnings: list[str] = field(default_factory=list)

    @property
    def window(self) -> QQuickWindow | None:
        roots = self.engine.rootObjects()
        return roots[0] if roots and isinstance(roots[0], QQuickWindow) else None


def wait_ms(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _install_system_fonts() -> None:
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")


def create_typing_prototype_context(
    *,
    dark: bool = False,
    lang: str = "zh_CN",
    project_dir: str | Path | None = None,
    width: int | None = None,
    height: int | None = None,
    show: bool = True,
) -> TypingPrototypeContext:
    """Build the isolated prototype window using the real controller + fixture."""
    _install_system_fonts()
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        QQuickStyle.setStyle("Basic")
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

    if lang != "en":
        translator = QTranslator(app)
        if not translator.load(str(ROOT / "translate" / f"{lang}.qm")):
            raise RuntimeError(f"Missing translation: {lang}")
        app.installTranslator(translator)
    theme = ThemeBridge(is_dark=bool(dark))
    app.setFont(QFont(theme.fontFamily))
    controller = MainWindowController(theme, persist=False)

    fixture_dir = ensure_parity_project(project_dir or DEFAULT_FIXTURE_DIR, page_footer=False)
    if not controller.load_project(str(fixture_dir)):
        raise RuntimeError(
            f"Could not load prototype fixture: {fixture_dir} ({controller.statusMessage})"
        )
    bridge = TypingPrototypeBridge(controller)

    image_provider = ProjectImageProvider(controller)
    thumbnail_provider = ThumbnailProvider(controller)
    block_text_provider = BlockTextProvider(controller)

    qmlRegisterSingletonInstance(
        ThemeBridge, "Ballons.Backend", 1, 0, "ThemeBridge", theme
    )
    qmlRegisterSingletonInstance(
        MainWindowController, "Ballons.Shell", 1, 0, "MainWindow", controller
    )
    qmlRegisterSingletonInstance(
        PageListModel, "Ballons.Shell", 1, 0, "Pages", controller.pages_model
    )
    qmlRegisterSingletonInstance(
        TextBlockModel, "Ballons.Shell", 1, 0, "Blocks", controller.blocks_model
    )
    qmlRegisterSingletonInstance(
        TypingPrototypeBridge, "Ballons.Prototype", 1, 0, "Prototype", bridge
    )

    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda items: warnings.extend(item.toString() for item in items))
    engine.addImportPath(str(QML_DIR))
    engine.addImageProvider("project", image_provider)
    engine.addImageProvider("thumb", thumbnail_provider)
    engine.addImageProvider("blocktext", block_text_provider)
    engine.load(QUrl.fromLocalFile(str(QML_ENTRY)))
    if not engine.rootObjects():
        raise RuntimeError("Could not load TypingWorkspace.qml:\n" + "\n".join(warnings))

    context = TypingPrototypeContext(
        app=app,
        engine=engine,
        theme=theme,
        controller=controller,
        bridge=bridge,
        image_provider=image_provider,
        thumbnail_provider=thumbnail_provider,
        block_text_provider=block_text_provider,
        fixture_dir=fixture_dir,
        warnings=warnings,
    )
    window = context.window
    if window is not None:
        if width and height:
            window.resize(int(width), int(height))
        if not show:
            window.hide()
        controller.attach_window(window)
        blocks = controller.current_blocks()
        if blocks:
            controller.selectBlockOnly(blocks[0].bid)

    def _open_color_palette() -> None:
        for root in engine.rootObjects():
            if root.objectName() == "colorPaletteWindow":
                if hasattr(root, "show"):
                    root.show()
                    root.raise_()
                    root.requestActivate()
                return
        before = len(engine.rootObjects())
        engine.load(QUrl.fromLocalFile(str(COLOR_PALETTE_QML)))
        for root in engine.rootObjects()[before:]:
            if root.objectName() == "colorPaletteWindow" and hasattr(root, "show"):
                root.show()
                root.raise_()
                root.requestActivate()

    def _on_action(action_id: str) -> None:
        if action_id == "workbench_fg_palette":
            _open_color_palette()

    controller.actionRequested.connect(_on_action)
    return context


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Isolated QML typing workspace prototype")
    parser.add_argument("--lang", choices=("zh_CN", "en"), default="zh_CN")
    parser.add_argument("--dark", action="store_true", help="Start with the EVA dark theme")
    parser.add_argument(
        "--demo-data",
        default=None,
        help="Project directory or fixture root; default = tmp/typing_prototype_agent/workspace_sample",
    )
    parser.add_argument("--width", type=int, default=None)
    parser.add_argument("--height", type=int, default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _parse_args(argv)
    context = create_typing_prototype_context(
        dark=bool(args.dark),
        lang=args.lang,
        project_dir=args.demo_data,
        width=args.width,
        height=args.height,
    )
    window = context.window
    if window is not None:
        window.show()
        window.raise_()
        window.requestActivate()
    code = int(context.app.exec())
    from .config_persistence import flush_config_save

    flush_config_save()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
