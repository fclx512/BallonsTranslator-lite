import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0

Dialog {
    id: dialog
    property string dialogTitle: ""
    property string placeholder: ""
    property string initialText: ""
    property string confirmText: ""
    signal acceptedText(string text)

    modal: true
    anchors.centerIn: Overlay.overlay
    width: Theme.comboWidthMedium
    padding: Theme.space4
    closePolicy: Popup.CloseOnEscape

    function openFor(text, title, placeholderText) {
        dialog.dialogTitle = title
        dialog.placeholder = placeholderText
        dialog.initialText = text
        field.fieldValue = text
        field.resetBinding()
        dialog.open()
    }

    background: Rectangle {
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.border
        radius: Theme.radiusLg
    }

    contentItem: ColumnLayout {
        spacing: Theme.space3

        Text {
            visible: dialog.dialogTitle.length > 0
            Layout.fillWidth: true
            text: dialog.dialogTitle
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeCardTitle
            font.weight: Font.DemiBold
            color: Theme.textPrimary
            wrapMode: Text.Wrap
        }

        AppTextField {
            id: field
            objectName: "textPromptField"
            Layout.fillWidth: true
            placeholderText: dialog.placeholder
            fieldValue: dialog.initialText
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceInline
            Item { Layout.fillWidth: true }
            AppButton {
                variant: "primary"
                text: dialog.confirmText.length > 0
                      ? dialog.confirmText
                      : qsTranslate("ConfigPanel", "OK")
                onClicked: {
                    var value = field.text
                    dialog.close()
                    dialog.acceptedText(value)
                }
            }
            AppButton {
                text: qsTranslate("ConfigPanel", "Cancel")
                onClicked: dialog.close()
            }
        }
    }
}
