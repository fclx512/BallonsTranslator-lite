pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../../components" as Shared

// Emphasis mark popup (legacy EmphasisFormatGroup): wraps the selection or
// whole translation in a CSS text-emphasis-style span inside rich_text.
Item {
    id: root

    objectName: "emphasisPanel"
    property int selectionStart: 0
    property int selectionEnd: 0
    property string selectedText: ""
    property bool wholeBlock: selectedText.length === 0
    property string statusMessage: ""

    readonly property var styles: ops.emphasisStyles
    readonly property var positions: ops.emphasisPositions
    readonly property var styleLabels: [
        qsTranslate("EmphasisFormatGroup", "None"),
        qsTranslate("EmphasisFormatGroup", "Filled Dot"),
        qsTranslate("EmphasisFormatGroup", "Open Dot"),
        qsTranslate("EmphasisFormatGroup", "Filled Circle"),
        qsTranslate("EmphasisFormatGroup", "Open Circle"),
        qsTranslate("EmphasisFormatGroup", "Filled Double Circle"),
        qsTranslate("EmphasisFormatGroup", "Open Double Circle"),
        qsTranslate("EmphasisFormatGroup", "Filled Triangle"),
        qsTranslate("EmphasisFormatGroup", "Open Triangle"),
        qsTranslate("EmphasisFormatGroup", "Filled Sesame"),
        qsTranslate("EmphasisFormatGroup", "Open Sesame")
    ]
    readonly property var positionLabels: [
        qsTranslate("EmphasisFormatGroup", "Over / Right"),
        qsTranslate("EmphasisFormatGroup", "Under / Right"),
        qsTranslate("EmphasisFormatGroup", "Over / Left"),
        qsTranslate("EmphasisFormatGroup", "Under / Left")
    ]

    implicitHeight: contentColumn.implicitHeight
    width: parent ? parent.width : Theme.space10 * 9

    TextPanelOps {
        id: ops
    }

    function currentStyle() {
        var index = markCombo.currentIndex
        return index >= 0 && index < root.styles.length ? root.styles[index] : "none"
    }

    function currentPosition() {
        var index = positionCombo.currentIndex
        return index >= 0 && index < root.positions.length ? root.positions[index] : "over right"
    }

    function currentGlyph() {
        var style = root.currentStyle()
        return style !== "none" && ops.emphasisGlyphs[style] !== undefined
            ? ops.emphasisGlyphs[style] : ""
    }

    function applyEmphasis() {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        var style = root.currentStyle()
        var position = root.currentPosition()
        var out = []
        var firstError = ""
        for (var i = 0; i < blocks.length; ++i) {
            var block = blocks[i]
            var whole = root.wholeBlock || !block.primary
            var start = whole ? 0 : root.selectionStart
            var end = whole ? 0 : root.selectionEnd
            var result = ops.applyEmphasis(
                block.richText,
                block.translation,
                start,
                end,
                style,
                position,
                whole
            )
            if (!result.ok) {
                if (firstError.length === 0)
                    firstError = result.message
                out.push(block.richText)
            } else {
                out.push(result.html)
            }
        }
        if (firstError.length > 0) {
            root.statusMessage = firstError
            return
        }
        MainWindow.setSelectedRichTextList(out)
        root.statusMessage = style === "none"
            ? qsTranslate("TextPanel", "Emphasis cleared")
            : qsTranslate("TextPanel", "Emphasis applied")
    }

    function removeEmphasis() {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        var out = []
        var changed = false
        for (var i = 0; i < blocks.length; ++i) {
            var before = blocks[i].richText
            var after = ops.removeEmphasis(before)
            if (after !== before)
                changed = true
            out.push(after)
        }
        if (!changed) {
            root.statusMessage = qsTranslate("TextPanel", "No emphasis found on this block")
            return
        }
        MainWindow.setSelectedRichTextList(out)
        root.statusMessage = qsTranslate("TextPanel", "Emphasis removed")
    }

    ColumnLayout {
        id: contentColumn
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space2

        Text {
            Layout.fillWidth: true
            visible: MainWindow.selectedBlockCount === 0
            text: qsTranslate("TextPanel", "Select a text block first")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Text {
                text: qsTranslate("EmphasisFormatGroup", "Marks")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            Shared.AppComboBox {
                id: markCombo
                objectName: "emphasisMarkCombo"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                model: root.styleLabels
            }
            Rectangle {
                Layout.preferredWidth: Theme.controlHeightSm
                Layout.preferredHeight: Theme.controlHeightSm
                radius: Theme.radiusSm
                color: Theme.bgInput
                border.width: 1
                border.color: Theme.border

                Text {
                    anchors.centerIn: parent
                    text: root.currentGlyph()
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textPrimary
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Text {
                Layout.preferredWidth: Theme.space10 * 2
                text: qsTranslate("TextPanel", "Scope")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            Shared.AppComboBox {
                id: scopeCombo
                objectName: "emphasisScopeCombo"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                model: [
                    qsTranslate("TextPanel", "Selection"),
                    qsTranslate("TextPanel", "Whole block")
                ]
                currentIndex: root.wholeBlock ? 1 : 0
                onActivated: function(index) {
                    root.wholeBlock = index === 1
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Text {
                Layout.preferredWidth: Theme.space10 * 2
                text: qsTranslate("EmphasisFormatGroup", "Position")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            Shared.AppComboBox {
                id: positionCombo
                objectName: "emphasisPositionCombo"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                model: root.positionLabels
            }
        }

        Text {
            Layout.fillWidth: true
            text: root.selectedText.length > 0
                ? qsTranslate("TextPanel", "Translation selection: ") + root.selectedText
                : qsTranslate("TextPanel", "No translation selection; using the whole block.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            elide: Text.ElideRight
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "emphasisApplyButton"
                text: qsTranslate("RubyFuriganaGroup", "Apply")
                variant: "primary"
                enabled: MainWindow.selectedBlockCount > 0
                onClicked: root.applyEmphasis()
            }
            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "emphasisRemoveButton"
                text: qsTranslate("RubyFuriganaGroup", "Remove")
                variant: "secondary"
                enabled: MainWindow.selectedBlockCount > 0
                onClicked: root.removeEmphasis()
            }
        }

        Text {
            Layout.fillWidth: true
            text: ops.hasDeclarationKind(MainWindow.selectedRichText, "emphasis")
                ? qsTranslate("TextPanel", "This block currently has emphasis marks.")
                : qsTranslate("TextPanel", "This block has no emphasis marks.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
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
