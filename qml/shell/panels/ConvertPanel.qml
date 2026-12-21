pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../../components" as Shared

// Text conversion popup.  rail_convert in the legacy panel is the auto
// symbol-merge toggle (！！ → ‼, ！？ → ⁉); this popup keeps that toggle
// plus the plain-text conversion actions requested for the QML panel.
Item {
    id: root

    objectName: "convertPanel"
    property bool symbolConvertEnabled: false
    property string statusMessage: ""

    signal symbolConvertRequested(bool enabled)

    readonly property var operations: [
        { "key": "full_to_half", "label": qsTranslate("TextPanel", "Full-width → Half") },
        { "key": "half_to_full", "label": qsTranslate("TextPanel", "Half-width → Full") },
        { "key": "upper", "label": qsTranslate("TextPanel", "UPPERCASE") },
        { "key": "lower", "label": qsTranslate("TextPanel", "lowercase") },
        { "key": "remove_spaces", "label": qsTranslate("TextPanel", "Remove Spaces") },
        { "key": "remove_linebreaks", "label": qsTranslate("TextPanel", "Remove Line Breaks") },
        { "key": "collapse_spaces", "label": qsTranslate("TextPanel", "Collapse Spaces") },
        { "key": "trim", "label": qsTranslate("TextPanel", "Trim Whitespace") }
    ]

    implicitHeight: contentColumn.implicitHeight
    width: parent ? parent.width : Theme.space10 * 9

    TextPanelOps {
        id: ops
    }

    function runOperation(op) {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        if (!blocks || blocks.length === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var out = []
        var changed = false
        var failed = false
        var hadRich = false
        for (var i = 0; i < blocks.length; ++i) {
            var block = blocks[i]
            var before = String(block.translation === null || block.translation === undefined
                                ? "" : block.translation)
            if (String(block.richText || "").length > 0)
                hadRich = true
            var result = ops.applyTextOperation(before, op)
            if (!result.ok) {
                failed = true
                out.push(before)
                continue
            }
            if (result.text !== before)
                changed = true
            out.push(result.text)
        }
        if (!changed) {
            root.statusMessage = failed
                ? qsTranslate("TextPanel", "Conversion failed")
                : qsTranslate("TextPanel", "No changes")
            return
        }
        MainWindow.setSelectedTranslationTextList(out)
        root.statusMessage = hadRich
            ? qsTranslate("TextPanel", "Converted plain text; rich-text formatting was cleared")
            : qsTranslate("TextPanel", "Converted")
    }

    ColumnLayout {
        id: contentColumn
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space2

        Shared.AppCheckBox {
            objectName: "symbolConvertCheck"
            Layout.fillWidth: true
            text: qsTranslate("FontFormatPanel", "Auto Symbol Conversion")
            checked: root.symbolConvertEnabled
            onToggled: root.symbolConvertRequested(checked)
        }

        Text {
            Layout.fillWidth: true
            text: qsTranslate("TextPanel", "Merges ！！ → ‼ and ！？ → ⁉ while typing in the focused editor.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.Wrap
        }

        Shared.AppButton {
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.controlHeightSm
            objectName: "convertSymbolsButton"
            text: qsTranslate("TextPanel", "Convert Symbols Now")
            variant: "secondary"
            enabled: MainWindow.selectedBlockCount > 0
            onClicked: root.runOperation("symbols")
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: Theme.border
        }

        Text {
            Layout.fillWidth: true
            text: qsTranslate("TextPanel", "Plain-text conversion (applies to the selected block translation; rich-text formatting is cleared)")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.Wrap
        }

        GridLayout {
            Layout.fillWidth: true
            columns: 2
            rowSpacing: Theme.space1
            columnSpacing: Theme.space1

            Repeater {
                model: root.operations

                Shared.AppButton {
                    required property var modelData
                    objectName: "convertOp_" + modelData.key
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: modelData.label
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: root.runOperation(modelData.key)
                }
            }
        }

        Text {
            Layout.fillWidth: true
            visible: root.statusMessage.length > 0
            text: root.statusMessage
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.Wrap
        }
    }
}
