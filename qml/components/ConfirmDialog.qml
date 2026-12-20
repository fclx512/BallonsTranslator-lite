import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0

Dialog {
    id: dialog
    property string dialogTitle: ""
    property string message: ""
    property string confirmText: ""
    property string cancelText: ""
    property bool showCancel: true
    signal confirmed()
    signal cancelled()

    modal: true
    anchors.centerIn: Overlay.overlay
    width: Theme.comboWidthLong + Theme.configLabelWidth
    padding: Theme.space4
    closePolicy: Popup.CloseOnEscape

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
            text: dialog.dialogTitle
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeCardTitle
            font.weight: Font.DemiBold
            color: Theme.textPrimary
            Layout.fillWidth: true
            wrapMode: Text.Wrap
        }

        Text {
            text: dialog.message
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textSecondary
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceInline
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "dialogConfirm"
                variant: "primary"
                text: dialog.confirmText.length > 0
                      ? dialog.confirmText
                      : qsTranslate("ConfigPanel", "OK")
                onClicked: {
                    dialog.close()
                    dialog.confirmed()
                }
            }
            AppButton {
                visible: dialog.showCancel
                text: dialog.cancelText.length > 0
                      ? dialog.cancelText
                      : qsTranslate("ConfigPanel", "Cancel")
                onClicked: {
                    dialog.close()
                    dialog.cancelled()
                }
            }
        }
    }
}
