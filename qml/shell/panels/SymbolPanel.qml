pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../../components" as Shared

// Soft keyboard / quick symbols popup (legacy QuickSymbolPanel): symbol
// groups from the legacy defaults (custom characters from pcfg are not
// exposed to the QML process yet), kana grids, and romaji → kana input.
Item {
    id: root

    objectName: "symbolPanel"
    property string targetMode: "translation" // "translation" | "source"
    property string insertMode: "cursor" // "cursor" | "append" | "replace"
    property string page: "symbols" // "symbols" | "kana"
    property string romajiText: ""
    property bool katakana: false
    property string customChars: MainWindow.quickSymbolCustomChars

    signal insertRequested(string text, string target, string mode)
    signal backspaceRequested(string target)

    readonly property var kanaMain: [
        ["あ", "い", "う", "え", "お"],
        ["か", "き", "く", "け", "こ"],
        ["さ", "し", "す", "せ", "そ"],
        ["た", "ち", "つ", "て", "と"],
        ["な", "に", "ぬ", "ね", "の"],
        ["は", "ひ", "ふ", "へ", "ほ"],
        ["ま", "み", "む", "め", "も"],
        ["や", "", "ゆ", "", "よ"],
        ["ら", "り", "る", "れ", "ろ"],
        ["わ", "", "", "", "を"],
        ["ん", "", "", "", ""]
    ]
    readonly property var kanaDakuten: [
        ["が", "ぎ", "ぐ", "げ", "ご"],
        ["ざ", "じ", "ず", "ぜ", "ぞ"],
        ["だ", "ぢ", "づ", "で", "ど"],
        ["ば", "び", "ぶ", "べ", "ぼ"],
        ["ぱ", "ぴ", "ぷ", "ぺ", "ぽ"],
        ["ぁ", "ぃ", "ぅ", "ぇ", "ぉ"],
        ["っ", "ゃ", "ゅ", "ょ", "ゎ"],
        ["ー", "・", "。", "「", "」"],
        ["～", "…", "『", "』", ""]
    ]

    implicitHeight: contentColumn.implicitHeight
    width: parent ? parent.width : Theme.space10 * 9

    TextPanelOps {
        id: ops
    }

    function kanaChar(ch) {
        if (!ch || !root.katakana)
            return ch
        var code = ch.charCodeAt(0)
        return code >= 0x3041 && code <= 0x3096
            ? String.fromCharCode(code + 0x60) : ch
    }

    function kanaCells(rows) {
        var cells = []
        for (var r = 0; r < rows.length; ++r) {
            for (var c = 0; c < rows[r].length; ++c) {
                if (rows[r][c].length > 0) {
                    cells.push({
                        "text": kanaChar(rows[r][c]),
                        "row": r,
                        "col": c
                    })
                }
            }
        }
        return cells
    }

    function symbolGroups() {
        var groups = [
            {
                "name": qsTranslate("QuickSymbolPanel", "Quotes"),
                "chars": ["「", "」", "『", "』", "〝", "〟", "【", "】", "（", "）"]
            },
            {
                "name": qsTranslate("QuickSymbolPanel", "Punctuation"),
                "chars": ["！", "？", "…", "——", "～", "〜", "〰", "·", "‼", "⁉"]
            },
            {
                "name": qsTranslate("QuickSymbolPanel", "Decoratives"),
                "chars": ["※", "♥", "♡", "●", "○", "■", "□", "◆", "◇", "♪", "♫", "♬"]
            }
        ]
        var custom = String(root.customChars || "").replace(/\s+/g, "").split("")
        if (custom.length > 0) {
            groups.push({
                "name": qsTranslate("QuickSymbolPanel", "Custom"),
                "chars": custom
            })
        }
        return groups
    }

    ColumnLayout {
        id: contentColumn
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space2

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Text {
                text: qsTranslate("QuickSymbolPanel", "Insert into")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            Shared.AppComboBox {
                id: targetCombo
                objectName: "symbolTargetCombo"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                model: [
                    qsTranslate("QuickSymbolPanel", "Translation"),
                    qsTranslate("QuickSymbolPanel", "Source")
                ]
                currentIndex: root.targetMode === "source" ? 1 : 0
                onActivated: function(index) {
                    root.targetMode = index === 1 ? "source" : "translation"
                }
            }
            Shared.AppComboBox {
                id: modeCombo
                objectName: "symbolModeCombo"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                model: [
                    qsTranslate("QuickSymbolPanel", "At Cursor"),
                    qsTranslate("QuickSymbolPanel", "Append"),
                    qsTranslate("QuickSymbolPanel", "Replace Block")
                ]
                currentIndex: root.insertMode === "append" ? 1
                              : root.insertMode === "replace" ? 2 : 0
                onActivated: function(index) {
                    root.insertMode = index === 1 ? "append"
                                    : index === 2 ? "replace" : "cursor"
                }
            }
        }

        Text {
            Layout.fillWidth: true
            visible: MainWindow.selectedBlockCount === 0
            text: qsTranslate("QuickSymbolPanel", "Select a text block to insert characters")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
            wrapMode: Text.Wrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space1

            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                text: qsTranslate("QuickSymbolPanel", "Symbols")
                variant: "ghost"
                selected: root.page === "symbols"
                onClicked: root.page = "symbols"
            }
            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                text: qsTranslate("QuickSymbolPanel", "Kana")
                variant: "ghost"
                selected: root.page === "kana"
                onClicked: root.page = "kana"
            }
            Shared.AppButton {
                Layout.preferredHeight: Theme.controlHeightSm
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                text: qsTranslate("QuickSymbolPanel", "Full-width space")
                variant: "secondary"
                enabled: MainWindow.selectedBlockCount > 0
                onClicked: root.insertRequested("　", root.targetMode, root.insertMode)
            }
            PanelKey {
                objectName: "symbolBackspaceKey"
                Layout.preferredWidth: Theme.controlHeightSm * 2
                text: "⌫"
                tip: qsTranslate("QuickSymbolPanel", "Backspace")
                enabled: MainWindow.selectedBlockCount > 0
                onClicked: root.backspaceRequested(root.targetMode)
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            visible: root.page === "symbols"
            spacing: Theme.space2

            Repeater {
                model: root.symbolGroups()

                ColumnLayout {
                    id: groupColumn
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: Theme.space1

                    Text {
                        text: groupColumn.modelData.name
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textSecondary
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: Theme.space1

                        Repeater {
                            model: groupColumn.modelData.chars

                            PanelKey {
                                required property string modelData
                                objectName: "symbolKey_" + modelData
                                text: modelData
                                enabled: MainWindow.selectedBlockCount > 0
                                onClicked: root.insertRequested(modelData, root.targetMode, root.insertMode)
                            }
                        }
                    }
                }
            }

            Shared.AppTextField {
                id: customField
                objectName: "symbolCustomField"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                fieldValue: root.customChars
                placeholderText: qsTranslate("QuickSymbolPanel", "Custom")
                onEdited: function(newValue) {
                    root.customChars = newValue
                    MainWindow.setQuickSymbolCustomChars(newValue)
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            visible: root.page === "kana"
            spacing: Theme.space2

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Shared.AppTextField {
                    id: romajiField
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    fieldValue: root.romajiText
                    placeholderText: qsTranslate("QuickSymbolPanel", "Romaji → kana (Enter to insert)")
                    onTextChanged: {
                        if (text !== root.romajiText)
                            root.romajiText = text
                    }
                    onAccepted: {
                        var converted = ops.romajiToKana(root.romajiText, root.katakana)
                        if (converted.length > 0 && MainWindow.selectedBlockCount > 0) {
                            root.insertRequested(converted, root.targetMode, root.insertMode)
                            root.romajiText = ""
                        }
                    }
                }
                Shared.AppButton {
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: root.katakana ? qsTranslate("QuickSymbolPanel", "Katakana") : qsTranslate("QuickSymbolPanel", "Hiragana")
                    variant: "secondary"
                    selected: root.katakana
                    onClicked: root.katakana = !root.katakana
                }
                Shared.AppButton {
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("QuickSymbolPanel", "Insert")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: {
                        var converted = ops.romajiToKana(root.romajiText, root.katakana)
                        if (converted.length > 0) {
                            root.insertRequested(converted, root.targetMode, root.insertMode)
                            root.romajiText = ""
                        }
                    }
                }
            }

            Text {
                Layout.fillWidth: true
                visible: root.romajiText.length > 0
                text: ops.romajiToKana(root.romajiText, root.katakana)
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.accent
                elide: Text.ElideRight
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                GridLayout {
                    columns: 5
                    rowSpacing: Theme.space1
                    columnSpacing: Theme.space1

                    Repeater {
                        model: root.kanaCells(root.kanaMain)

                        PanelKey {
                            required property var modelData
                            objectName: "kanaKey_" + modelData.text
                            Layout.row: modelData.row
                            Layout.column: modelData.col
                            text: modelData.text
                            enabled: MainWindow.selectedBlockCount > 0
                            onClicked: root.insertRequested(modelData.text, root.targetMode, root.insertMode)
                        }
                    }
                }

                GridLayout {
                    columns: 5
                    rowSpacing: Theme.space1
                    columnSpacing: Theme.space1

                    Repeater {
                        model: root.kanaCells(root.kanaDakuten)

                        PanelKey {
                            required property var modelData
                            Layout.row: modelData.row
                            Layout.column: modelData.col
                            text: modelData.text
                            enabled: MainWindow.selectedBlockCount > 0
                            onClicked: root.insertRequested(modelData.text, root.targetMode, root.insertMode)
                        }
                    }
                }
            }
        }
    }
}
