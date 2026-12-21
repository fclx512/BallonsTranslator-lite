pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../../components" as Shared

// Ruby / furigana annotation popup (legacy AnnotationFormatGroup Ruby).
// Writes semantic <ruby> HTML into rich_text via the shared renderer format.
Item {
    id: root

    objectName: "rubyPanel"
    property int selectionStart: 0
    property int selectionEnd: 0
    property string selectedText: ""
    property string baseText: ""
    property string statusMessage: ""

    implicitHeight: contentColumn.implicitHeight
    width: parent ? parent.width : Theme.space10 * 9

    TextPanelOps {
        id: ops
    }

    Component.onCompleted: {
        root.baseText = root.selectedText.length > 0
            ? root.selectedText
            : MainWindow.selectedTranslationText
    }

    function applyRuby() {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        var rubyType = typeCombo.currentIndex === 1 ? "mono" : "group"
        var position = positionCombo.currentIndex === 1 ? "under" : "over"
        var reading = String(readingField.fieldValue)
        var primaryTranslation = blocks.length > 0 ? blocks[0].translation : ""
        var selectionMode = root.selectedText.length > 0
            && (root.baseText.length === 0 || root.baseText === root.selectedText)
        var wholeDefault = root.baseText.length === 0
            || root.baseText === primaryTranslation
        var out = []
        var applied = 0
        var firstError = ""
        for (var i = 0; i < blocks.length; ++i) {
            var block = blocks[i]
            var start = 0
            var end = 0
            var base = block.translation
            if (block.primary && selectionMode) {
                start = root.selectionStart
                end = root.selectionEnd
                base = root.baseText.length > 0 ? root.baseText : block.translation.slice(start, end)
            } else if (!wholeDefault) {
                base = root.baseText
            }
            var result = ops.applyRuby(
                block.richText,
                block.translation,
                start,
                end,
                base,
                reading,
                rubyType,
                position
            )
            if (result.ok) {
                out.push(result.html)
                applied += 1
            } else {
                out.push(block.richText)
                if (firstError.length === 0)
                    firstError = result.message
            }
        }
        if (applied === 0) {
            root.statusMessage = firstError.length > 0
                ? firstError : qsTranslate("TextPanel", "No Ruby found on this block")
            return
        }
        MainWindow.setSelectedRichTextList(out)
        root.statusMessage = qsTranslate("TextPanel", "Ruby applied")
    }

    function removeRuby() {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        var out = []
        var changed = false
        for (var i = 0; i < blocks.length; ++i) {
            var before = blocks[i].richText
            var after = ops.removeRuby(before)
            if (after !== before)
                changed = true
            out.push(after)
        }
        if (!changed) {
            root.statusMessage = qsTranslate("TextPanel", "No Ruby found on this block")
            return
        }
        MainWindow.setSelectedRichTextList(out)
        root.statusMessage = qsTranslate("TextPanel", "Ruby removed")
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

        Text {
            Layout.fillWidth: true
            text: root.selectedText.length > 0
                ? qsTranslate("TextPanel", "Translation selection will be used by default; edit Base to target another substring.")
                : qsTranslate("TextPanel", "No translation selection; the whole block is used by default.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.Wrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Text {
                text: qsTranslate("RubyFuriganaGroup", "Type")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            Shared.AppComboBox {
                id: typeCombo
            objectName: "rubyTypeCombo"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                model: [
                    qsTranslate("RubyFuriganaGroup", "Group"),
                    qsTranslate("RubyFuriganaGroup", "Mono")
                ]
            }
            Text {
                text: qsTranslate("RubyFuriganaGroup", "Position")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            Shared.AppComboBox {
                id: positionCombo
            objectName: "rubyPositionCombo"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                model: [
                    qsTranslate("RubyFuriganaGroup", "Over / Right"),
                    qsTranslate("RubyFuriganaGroup", "Under / Left")
                ]
            }
        }

        Text {
            text: qsTranslate("TextPanel", "Base")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
        }
        Shared.AppTextField {
            id: baseField
            objectName: "rubyBaseField"
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.controlHeightSm
            fieldValue: root.baseText
            placeholderText: qsTranslate("TextPanel", "Base text")
            onEdited: function(newValue) {
                root.baseText = newValue
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2
            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                text: qsTranslate("TextPanel", "Use Selection")
                variant: "ghost"
                enabled: root.selectedText.length > 0
                onClicked: {
                    root.baseText = root.selectedText
                    baseField.fieldValue = root.selectedText
                    baseField.resetBinding()
                }
            }
            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                text: qsTranslate("TextPanel", "Use Whole Block")
                variant: "ghost"
                onClicked: {
                    root.baseText = MainWindow.selectedTranslationText
                    baseField.fieldValue = root.baseText
                    baseField.resetBinding()
                }
            }
        }

        Text {
            text: qsTranslate("RubyFuriganaGroup", "Reading")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
        }
        Shared.AppTextField {
            id: readingField
            objectName: "rubyReadingField"
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.controlHeightSm
            fieldValue: ""
            placeholderText: qsTranslate("RubyFuriganaGroup", "Ruby text")
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "rubyApplyButton"
                text: qsTranslate("RubyFuriganaGroup", "Apply")
                variant: "primary"
                enabled: MainWindow.selectedBlockCount > 0
                onClicked: root.applyRuby()
            }
            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "rubyRemoveButton"
                text: qsTranslate("RubyFuriganaGroup", "Remove")
                variant: "secondary"
                enabled: MainWindow.selectedBlockCount > 0
                onClicked: root.removeRuby()
            }
        }

        Text {
            Layout.fillWidth: true
            text: ops.hasDeclarationKind(MainWindow.selectedRichText, "ruby")
                ? qsTranslate("TextPanel", "This block currently has Ruby.")
                : qsTranslate("TextPanel", "This block has no Ruby.")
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
