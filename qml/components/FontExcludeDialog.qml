pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0

Dialog {
    id: dialog
    objectName: "fontExcludeDialog"
    title: qsTranslate("FontExcludeDialog", "Font Exclusion")
    modal: true
    anchors.centerIn: Overlay.overlay
    width: Theme.comboWidthLong * 2
    height: Theme.controlHeight * 16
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

        AppTextField {
            objectName: "fontSearchField"
            Layout.fillWidth: true
            placeholderText: qsTranslate("FontExcludeDialog", "Search fonts...")
            fieldValue: SettingsFonts.searchText
            onEdited: function(text) {
                SettingsFonts.setSearchText(text)
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.space3

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Theme.space1

                Text {
                    text: qsTranslate("FontExcludeDialog", "Available Fonts")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }

                ListView {
                    objectName: "availableFontsList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: SettingsFonts.availableModel
                    boundsBehavior: Flickable.StopAtBounds
                    spacing: Theme.spaceHalf
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    delegate: AppCheckBox {
                        required property string name
                        required property string fontDisplay
                        required property bool selected
                        required property bool isLegacy
                        width: ListView.view.width
                        text: fontDisplay
                        checked: selected
                        font.family: isLegacy ? Theme.fontFamily : name
                        onClicked: SettingsFonts.setAvailableChecked(name, checked)
                    }
                }
            }

            ColumnLayout {
                Layout.alignment: Qt.AlignVCenter
                spacing: Theme.spaceInline

                AppButton {
                    objectName: "hideFontsButton"
                    text: ">"
                    Layout.preferredWidth: Theme.controlHeight + Theme.space2
                    tip: qsTranslate("FontExcludeDialog", "Hide selected fonts")
                    onClicked: SettingsFonts.hideSelected()
                }
                AppButton {
                    objectName: "showFontsButton"
                    text: "<"
                    Layout.preferredWidth: Theme.controlHeight + Theme.space2
                    tip: qsTranslate("FontExcludeDialog", "Show selected fonts")
                    onClicked: SettingsFonts.showSelected()
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Theme.space1

                Text {
                    text: qsTranslate("FontExcludeDialog", "Hidden Fonts")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }

                ListView {
                    objectName: "excludedFontsList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: SettingsFonts.excludedModel
                    boundsBehavior: Flickable.StopAtBounds
                    spacing: Theme.spaceHalf
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    delegate: AppCheckBox {
                        required property string name
                        required property string fontDisplay
                        required property bool selected
                        required property bool isLegacy
                        width: ListView.view.width
                        text: fontDisplay
                        checked: selected
                        font.family: isLegacy ? Theme.fontFamily : name
                        onClicked: SettingsFonts.setExcludedChecked(name, checked)
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            AppButton {
                objectName: "addLegacyFontsButton"
                text: qsTranslate("FontExcludeDialog", "Add Legacy Fonts to Hidden List")
                onClicked: SettingsFonts.addLegacyFonts()
            }
            AppButton {
                objectName: "simplifyFontsButton"
                text: qsTranslate("FontExcludeDialog", "Simplify Font List")
                tip: qsTranslate("FontExcludeDialog", "Hide duplicate font name variants (mainly for CJK fonts)")
                onClicked: SettingsFonts.simplify()
            }
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "acceptFontsButton"
                variant: "primary"
                text: qsTranslate("ConfigPanel", "OK")
                onClicked: {
                    SettingsFonts.acceptDialog()
                    dialog.close()
                }
            }
            AppButton {
                objectName: "cancelFontsButton"
                text: qsTranslate("ConfigPanel", "Cancel")
                onClicked: {
                    SettingsFonts.cancelDialog()
                    dialog.close()
                }
            }
        }
    }

    ConfirmDialog {
        id: messageDialog
        dialogTitle: SettingsFonts.messageTitle
        message: SettingsFonts.messageText
        showCancel: false
        confirmText: qsTranslate("ConfigPanel", "OK")
        onConfirmed: SettingsFonts.clearMessage()
    }

    ConfirmDialog {
        id: simplifyDialog
        dialogTitle: SettingsFonts.confirmTitle
        message: SettingsFonts.confirmText
        confirmText: qsTranslate("ConfigPanel", "Yes")
        cancelText: qsTranslate("ConfigPanel", "No")
        onConfirmed: SettingsFonts.confirmSimplify()
        onCancelled: SettingsFonts.cancelSimplify()
    }

    Connections {
        target: SettingsFonts
        function onMessageChanged() {
            if (SettingsFonts.messageText.length > 0)
                messageDialog.open()
            else
                messageDialog.close()
        }
        function onConfirmChanged() {
            if (SettingsFonts.confirmVisible)
                simplifyDialog.open()
            else
                simplifyDialog.close()
        }
    }
}
