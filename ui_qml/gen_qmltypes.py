"""Generate qmllint-only type metadata for the Python-registered QML singletons.

``pyside6-qmllint`` cannot see Python ``qmlRegisterSingletonInstance`` types.
This script introspects our QObject classes and writes a minimal .qmltypes
file so the lint pass can resolve ThemeBridge / Settings / NavModel without
touching the runtime module registration.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtGui import QGuiApplication  # noqa: E402

from ui_qml.nav_model import NavItemModel  # noqa: E402
from ui_qml.settings_app import AppController  # noqa: E402
from ui_qml.settings_controller import SettingsController  # noqa: E402
from ui_qml.settings_llm import LlmProfileController  # noqa: E402
from ui_qml.settings_models import ModelsController  # noqa: E402
from ui_qml.settings_pipeline import PipelineController  # noqa: E402
from ui_qml.settings_project import ProjectController  # noqa: E402
from ui_qml.settings_quickmenus import QuickMenusController  # noqa: E402
from ui_qml.settings_shortcuts import ShortcutsController  # noqa: E402
from ui_qml.settings_typesetting import (  # noqa: E402
    FontExclusionController,
    TypesettingController,
)
from ui_qml.settings_workbench import WorkbenchController  # noqa: E402
from ui_qml.theme_bridge import ThemeBridge  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "ui_qml" / "qmllint" / "Ballons" / "Backend"

_TYPE_MAP = {
    "QString": "QString",
    "QColor": "QColor",
    "QVariant": "QVariant",
    "int": "int",
    "bool": "bool",
    "double": "double",
    "float": "real",
    "QVariantList": "QVariantList",
    "QStringList": "QStringList",
    "QObject": "QObject",
}


def _qml_type(type_name: str) -> str:
    return _TYPE_MAP.get(type_name, type_name)


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode()
    text = str(value)
    if len(text) >= 3 and text[0] == "b" and text[1] in ("'", '"') and text[-1] == text[1]:
        return text[2:-1]
    return text


def _component_block(
    *,
    file: str,
    name: str,
    qml_name: str,
    obj: QObject,
) -> list[str]:
    lines = [
        "    Component {",
        f'        file: "{file}"',
        f'        name: "{name}"',
        "        isSingleton: true",
        '        prototype: "QObject"',
        f'        exports: ["Ballons.Backend/{qml_name} 1.0"]',
    ]
    meta = obj.metaObject()
    # Scan from 0: PySide6 can report bogus ``propertyOffset()`` /
    # ``methodOffset()`` values for larger Python QObject subclasses (they can
    # equal the count, hiding every member).  Dedupe and skip QObject builtins.
    seen_props: set[str] = set()
    for index in range(meta.propertyCount()):
        prop = meta.property(index)
        prop_name = prop.name()
        if prop_name == "objectName" or prop_name in seen_props:
            continue
        seen_props.add(prop_name)
        line = (
            f'        Property {{ name: "{prop_name}"; '
            f'type: "{_qml_type(prop.typeName())}"; isReadonly: true'
        )
        if prop.hasNotifySignal():
            signal_name = _text(prop.notifySignal().name())
            line += f'; notify: "{signal_name}"'
        line += " }"
        lines.append(line)

    signal_names: set[str] = set()
    slot_names: set[str] = set()
    _skip_methods = {"destroyed", "objectNameChanged", "deleteLater"}
    for index in range(meta.methodCount()):
        method = meta.method(index)
        method_type = method.methodType()
        raw_sig = method.methodSignature().data().decode()
        name_part = raw_sig.split("(", 1)[0]
        if name_part in _skip_methods:
            continue
        if method_type == method.MethodType.Signal:
            if name_part in signal_names:
                continue
            signal_names.add(name_part)
            lines.append(f'        Signal {{ name: "{name_part}" }}')
        elif method_type == method.MethodType.Slot:
            if name_part in slot_names:
                continue
            slot_names.add(name_part)
            args = raw_sig[len(name_part) + 1 : -1]
            params = []
            if args:
                parameter_names = list(method.parameterNames())
                for i, arg_type in enumerate(args.split(",")):
                    arg_type = _qml_type(arg_type.strip())
                    raw_name = parameter_names[i] if i < len(parameter_names) else f"arg{i}"
                    raw_name = _text(raw_name)
                    raw_name = raw_name or f"arg{i}"
                    params.append(
                        f'Parameter {{ name: "{raw_name}"; type: "{arg_type}" }}'
                    )
            return_type = _qml_type(method.typeName())
            if params or (return_type and return_type != "void"):
                lines.append("        Method {")
                lines.append(f'            name: "{name_part}"')
                if return_type and return_type != "void":
                    lines.append(f'            type: "{return_type}"')
                for param in params:
                    lines.append(f"            {param}")
                lines.append("        }")
            else:
                lines.append(f'        Method {{ name: "{name_part}" }}')
    lines.append("    }")
    return lines


def generate() -> str:
    app = QGuiApplication.instance() or QGuiApplication([])
    theme = ThemeBridge()
    controller = SettingsController(theme, persist=False)
    nav_model = NavItemModel()
    controllers = [
        ("ui_qml/settings_project.py", "ProjectController", "SettingsProject", ProjectController(persist=False)),
        ("ui_qml/settings_typesetting.py", "TypesettingController", "SettingsTypesetting", TypesettingController(persist=False)),
        ("ui_qml/settings_typesetting.py", "FontExclusionController", "SettingsFonts", FontExclusionController(persist=False)),
        ("ui_qml/settings_app.py", "AppController", "SettingsApp", AppController(persist=False)),
        ("ui_qml/settings_workbench.py", "WorkbenchController", "SettingsWorkbench", WorkbenchController(persist=False)),
        ("ui_qml/settings_models.py", "ModelsController", "SettingsModels", ModelsController(persist=False)),
        ("ui_qml/settings_pipeline.py", "PipelineController", "SettingsPipeline", PipelineController(persist=False)),
        ("ui_qml/settings_llm.py", "LlmProfileController", "SettingsLlm", LlmProfileController(persist=False)),
        ("ui_qml/settings_shortcuts.py", "ShortcutsController", "SettingsShortcuts", ShortcutsController(persist=False)),
        ("ui_qml/settings_quickmenus.py", "QuickMenusController", "SettingsQuickMenus", QuickMenusController(persist=False)),
    ]

    lines = [
        "// Auto-generated by ui_qml/gen_qmltypes.py — qmllint metadata only.",
        "import QtQuick.tooling 1.2",
        "",
        "Module {",
    ]
    lines += _component_block(
        file="ui_qml/theme_bridge.py",
        name="ThemeBridge",
        qml_name="ThemeBridge",
        obj=theme,
    )
    lines += _component_block(
        file="ui_qml/settings_controller.py",
        name="SettingsController",
        qml_name="Settings",
        obj=controller,
    )
    lines += _component_block(
        file="ui_qml/nav_model.py",
        name="NavItemModel",
        qml_name="NavModel",
        obj=nav_model,
    )
    for file, name, qml_name, obj in controllers:
        lines += _component_block(
            file=file,
            name=name,
            qml_name=qml_name,
            obj=obj,
        )
    lines.append("}")
    del app
    return "\n".join(lines) + "\n"


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "backend.qmltypes").write_text(generate(), encoding="utf-8")
    (OUT_DIR / "qmldir").write_text(
        "module Ballons.Backend\ntypeinfo backend.qmltypes\ndepends QtQuick\n",
        encoding="utf-8",
    )
    print(f"Wrote {OUT_DIR / 'backend.qmltypes'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
