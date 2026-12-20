import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0

Dialog {
    id: dialog
    objectName: "networkDialog"
    title: qsTranslate("NetworkSettingsDialog", "Network & Mirror Settings")
    modal: true
    anchors.centerIn: Overlay.overlay
    width: Theme.comboWidthLong * 2
    height: Theme.controlHeight * 18
    padding: Theme.space4
    closePolicy: Popup.CloseOnEscape

    function githubDescription(index) {
        if (index === 0)
            return qsTranslate("NetworkSettingsDialog", "Uses official GitHub servers. This covers both software update checks and most AI model file downloads (text detection, OCR, inpainting).")
        if (index === 1)
            return qsTranslate("NetworkSettingsDialog", "Gitclone mirror — recommended for users in China who experience slow or failed downloads.")
        return ""
    }

    function packageDescription(index) {
        if (index === 0)
            return qsTranslate("NetworkSettingsDialog", "Installs Python packages from the official PyPI index. Reliable worldwide.")
        if (index === 1)
            return qsTranslate("NetworkSettingsDialog", "Tsinghua mirror — one of the fastest PyPI mirrors in China.")
        if (index === 2)
            return qsTranslate("NetworkSettingsDialog", "Aliyun mirror — maintained by Alibaba Cloud, good coverage.")
        if (index === 3)
            return qsTranslate("NetworkSettingsDialog", "USTC mirror — maintained by University of Science and Technology of China.")
        return ""
    }

    background: Rectangle {
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.border
        radius: Theme.radiusLg
    }

    contentItem: ColumnLayout {
        spacing: Theme.space3

        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: parent.width
                spacing: Theme.space3

                Text {
                    text: qsTranslate("NetworkSettingsDialog", "Software Updates & Model Downloads — from GitHub")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textPrimary
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                }

                AppComboBox {
                    objectName: "githubPresetCombo"
                    Layout.fillWidth: true
                    Layout.preferredWidth: Theme.comboWidthMedium
                    model: [
                        "Official (GitHub)",
                        "gitclone.com",
                        qsTranslate("NetworkSettingsDialog", "Custom...")
                    ]
                    currentIndex: SettingsModels.networkGithubPreset
                    onActivated: function(index) {
                        SettingsModels.setNetworkGithubPreset(index)
                    }
                }

                Text {
                    visible: SettingsModels.networkGithubPreset < 2
                    text: dialog.githubDescription(SettingsModels.networkGithubPreset)
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }

                AppTextField {
                    visible: SettingsModels.networkGithubPreset === 2
                    Layout.fillWidth: true
                    placeholderText: qsTranslate("NetworkSettingsDialog", "Enter custom mirror URL...")
                    fieldValue: SettingsModels.networkGithubCustom
                    onEdited: function(text) {
                        SettingsModels.setNetworkGithubCustom(text)
                    }
                }

                Text {
                    text: qsTranslate("NetworkSettingsDialog", "Python Package Installation — from PyPI")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textPrimary
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                }

                AppComboBox {
                    objectName: "pipPresetCombo"
                    Layout.preferredWidth: Theme.comboWidthMedium
                    model: [
                        "Official (PyPI)",
                        "Tsinghua",
                        "Aliyun",
                        "USTC",
                        qsTranslate("NetworkSettingsDialog", "Custom...")
                    ]
                    currentIndex: SettingsModels.networkPipPreset
                    onActivated: function(index) {
                        SettingsModels.setNetworkPipPreset(index)
                    }
                }

                Text {
                    visible: SettingsModels.networkPipPreset < 4
                    text: dialog.packageDescription(SettingsModels.networkPipPreset)
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }

                AppTextField {
                    visible: SettingsModels.networkPipPreset === 4
                    Layout.fillWidth: true
                    placeholderText: qsTranslate("NetworkSettingsDialog", "Enter custom mirror URL...")
                    fieldValue: SettingsModels.networkPipCustom
                    onEdited: function(text) {
                        SettingsModels.setNetworkPipCustom(text)
                    }
                }

                AppCheckBox {
                    text: qsTranslate("NetworkSettingsDialog", "Advanced")
                    checked: SettingsModels.networkAdvanced
                    onClicked: SettingsModels.setNetworkAdvanced(checked)
                }

                ColumnLayout {
                    visible: SettingsModels.networkAdvanced
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Text {
                        text: qsTranslate("NetworkSettingsDialog", "Extra pip index (for PyTorch, etc.):")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textSecondary
                    }
                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "https://download.pytorch.org/whl/cu126"
                        fieldValue: SettingsModels.networkPipExtra
                        onEdited: function(text) {
                            SettingsModels.setNetworkPipExtra(text)
                        }
                    }
                    Text {
                        text: qsTranslate("NetworkSettingsDialog", "Custom HuggingFace endpoint (advanced):")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textSecondary
                    }
                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "https://hf-mirror.com"
                        fieldValue: SettingsModels.networkHfEndpoint
                        onEdited: function(text) {
                            SettingsModels.setNetworkHfEndpoint(text)
                        }
                    }
                    Text {
                        text: qsTranslate("NetworkSettingsDialog", "These are only needed if you use a custom Python environment or want to override the HuggingFace download path for the few models hosted there (font detection, LaMa inpainter).")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textSecondary
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }
                }

                Text {
                    text: qsTranslate("NetworkSettingsDialog", "Pick the first option (Official) for each category if you are not experiencing network issues.")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceInline

            AppButton {
                objectName: "networkResetButton"
                text: qsTranslate("NetworkSettingsDialog", "Reset to defaults")
                onClicked: SettingsModels.resetNetworkDefaults()
            }
            AppButton {
                objectName: "networkChinaButton"
                text: qsTranslate("NetworkSettingsDialog", "Quick setup for China")
                onClicked: SettingsModels.quickSetupChina()
            }
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "networkSaveButton"
                variant: "primary"
                text: qsTranslate("NetworkSettingsDialog", "Save")
                onClicked: {
                    SettingsModels.saveNetworkSettings()
                    dialog.close()
                }
            }
            AppButton {
                objectName: "networkCancelButton"
                text: qsTranslate("NetworkSettingsDialog", "Cancel")
                onClicked: dialog.close()
            }
        }
    }
}
