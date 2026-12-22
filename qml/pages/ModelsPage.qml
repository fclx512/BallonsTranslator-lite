pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "modelsPage"
    spacing: Theme.space4
    Layout.fillWidth: true

    NetworkSettingsDialog {
        id: networkDialog
    }

    ConfirmDialog {
        id: releaseConfirm
        dialogTitle: qsTranslate("ConfigPanel", "Release memory")
        message: qsTranslate("ConfigPanel", "Unload all models and hand the working set back to Windows?\n\nWhat to expect next:\n - the next pipeline run reloads the models, so the first run is a few seconds slower;\n - the first interactions may stutter briefly while Windows pages data back in;\n - keep the app idle while releasing; do not start a run at the same time.")
        confirmText: qsTranslate("ConfigPanel", "Yes")
        cancelText: qsTranslate("ConfigPanel", "No")
        onConfirmed: SettingsModels.releaseMemory()
    }

    ConfirmDialog {
        id: deleteConfirm
        objectName: "modelsDeleteConfirm"
        dialogTitle: SettingsModels.deleteConfirmTitle
        message: SettingsModels.deleteConfirmText
        confirmText: qsTranslate("ModelFilesSection", "Delete")
        cancelText: qsTranslate("ModelFilesSection", "Cancel")
        onConfirmed: SettingsModels.confirmDeleteSelected()
        onCancelled: SettingsModels.cancelDeleteSelected()
    }

    Connections {
        target: SettingsModels
        function onFilesChanged() {
            if (SettingsModels.deleteConfirmText.length > 0)
                deleteConfirm.open()
            else
                deleteConfirm.close()
        }
    }

    SectionCard {
        Layout.fillWidth: true
        title: qsTranslate("ConfigPanel", "Model Loading")

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>When enabled, models are loaded only on <b>first use</b> instead of at startup. Reduces initial memory and launch time. Recommended for systems with limited GPU memory.</p>")

            AppCheckBox {
                objectName: "loadOnDemandCheck"
                text: qsTranslate("ConfigPanel", "Load models on demand to save memory.")
                checked: SettingsModels.loadModelOnDemand
                onClicked: SettingsModels.setLoadModelOnDemand(checked)
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>Clears intermediate inference data after each pipeline run. Frees <b>GPU/CPU memory</b> between runs. Useful when working with large projects or limited hardware.</p>")

            AppCheckBox {
                objectName: "emptyRuncacheCheck"
                text: qsTranslate("ConfigPanel", "Empty cache after RUN to save memory.")
                checked: SettingsModels.emptyRuncache
                onClicked: SettingsModels.setEmptyRuncache(checked)
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        title: qsTranslate("ConfigPanel", "Management")

        SettingRow {
            label: qsTranslate("ConfigPanel", "Unload models")
            note: qsTranslate("ConfigPanel", "<p>Immediately releases all loaded models from memory. Use this to free <b>GPU/CPU resources</b> without restarting the application.</p>")

            AppButton {
                objectName: "unloadModelsButton"
                text: qsTranslate("ConfigPanel", "Unload All Models")
                onClicked: SettingsModels.unloadAllModels()
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Release memory")
            note: qsTranslate("ConfigPanel", "<p>For the memory that stays after a pipeline run: unloads all models and hands the working set back to Windows. The next run reloads models, so it is a few seconds slower.</p>")

            AppButton {
                objectName: "releaseMemoryButton"
                text: qsTranslate("ConfigPanel", "Release memory")
                onClicked: releaseConfirm.open()
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Network")
            note: qsTranslate("ConfigPanel", "<p>Configure network proxies, mirror servers, and download sources. Useful for systems behind <b>firewalls</b> or in restricted environments.</p>")

            AppButton {
                objectName: "networkSettingsButton"
                text: qsTranslate("ConfigPanel", "Network & Mirror Settings...")
                onClicked: {
                    SettingsModels.prepareNetworkDialog()
                    networkDialog.open()
                }
            }
        }

        Text {
            objectName: "operationStatusText"
            visible: SettingsModels.operationStatus.length > 0
            Layout.fillWidth: true
            Layout.leftMargin: Theme.configLabelWidth + Theme.spaceRow
            text: SettingsModels.operationStatus
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.Wrap
        }
    }

    SectionCard {
        Layout.fillWidth: true
        title: qsTranslate("ConfigPanel", "Model Files")

        Text {
            Layout.fillWidth: true
            text: qsTranslate("ModelFilesSection", "Tick a model, then use the buttons below. Downloads run in the background — progress and errors go to the terminal and to logs/.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.Wrap
        }

        ListView {
            id: filesList
            objectName: "modelFilesList"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(contentHeight, (Theme.controlHeight + Theme.space6) * 5 + Theme.space1 * 4)
            clip: true
            interactive: contentHeight > height
            boundsBehavior: Flickable.StopAtBounds
            model: SettingsModels.filesModel
            spacing: Theme.space1
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            delegate: Rectangle {
                id: rowCard
                required property string key
                required property string stage
                required property string displayName
                required property string meta
                required property string badge
                required property string tone
                required property bool checked
                required property string tooltip

                width: ListView.view.width
                height: Theme.controlHeight + Theme.space6
                radius: Theme.radiusLg
                color: rowHover.hovered ? Theme.bgHover : Theme.bgInput
                border.width: 1
                border.color: "transparent"

                HoverHandler { id: rowHover }

                MouseArea {
                    anchors.fill: parent
                    onClicked: SettingsModels.setFileChecked(rowCard.stage, rowCard.key, !rowCard.checked)
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Theme.space2
                    anchors.rightMargin: Theme.space3
                    spacing: Theme.space2

                    AppCheckBox {
                        objectName: "modelFileCheck_" + rowCard.stage + "_" + rowCard.key
                        checked: rowCard.checked
                        onClicked: SettingsModels.setFileChecked(rowCard.stage, rowCard.key, checked)
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0

                        Text {
                            Layout.fillWidth: true
                            text: rowCard.displayName
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                        }
                        Text {
                            Layout.fillWidth: true
                            text: rowCard.meta
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                            elide: Text.ElideRight
                        }
                    }

                    Rectangle {
                        id: badgePill
                        property color toneColor: rowCard.tone === "warning" ? Theme.warning
                                                : rowCard.tone === "accent" ? Theme.accent
                                                : Theme.textMuted
                        Layout.alignment: Qt.AlignVCenter
                        radius: height / 2
                        color: Theme.withAlpha(toneColor, rowCard.tone === "muted" ? 0.08 : 0.12)
                        border.width: 0
                        implicitWidth: badgeText.implicitWidth + Theme.space4
                        implicitHeight: badgeText.implicitHeight + Theme.space1

                        Text {
                            id: badgeText
                            objectName: "modelFileBadge_" + rowCard.stage + "_" + rowCard.key
                            anchors.centerIn: parent
                            text: rowCard.badge
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: badgePill.toneColor
                        }
                    }
                }

                ToolTip.visible: rowHover.hovered && rowCard.tooltip.length > 0
                ToolTip.text: rowCard.tooltip
                ToolTip.delay: 400
            }
        }

        Text {
            visible: filesList.count === 0
            Layout.fillWidth: true
            text: qsTranslate("ModelFilesSection", "No module with downloadable model files is registered.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceInline

            AppButton {
                objectName: "modelFilesRefreshButton"
                text: qsTranslate("ModelFilesSection", "Refresh")
                tip: qsTranslate("ModelFilesSection", "Refresh: rescan which model files are on disk.")
                onClicked: SettingsModels.refreshFiles()
            }
            AppButton {
                objectName: "modelFilesDownloadButton"
                variant: "primary"
                enabled: SettingsModels.canDownload
                text: qsTranslate("ModelFilesSection", "Download")
                tip: SettingsModels.downloadTip
                onClicked: SettingsModels.downloadSelected()
            }
            AppButton {
                objectName: "modelFilesCancelButton"
                visible: SettingsModels.canCancel
                text: qsTranslate("ModelFilesSection", "Cancel")
                tip: SettingsModels.cancelTip
                onClicked: SettingsModels.cancelSelected()
            }
            AppButton {
                objectName: "modelFilesDeleteButton"
                enabled: SettingsModels.canDelete
                text: qsTranslate("ModelFilesSection", "Delete")
                tip: SettingsModels.deleteTip
                onClicked: SettingsModels.deleteSelected()
            }
            AppButton {
                objectName: "modelFilesOpenButton"
                enabled: SettingsModels.canOpenFolder
                text: qsTranslate("ModelFilesSection", "Open folder")
                tip: SettingsModels.openFolderTip
                onClicked: SettingsModels.openSelectedFolder()
            }
            Item { Layout.fillWidth: true }
        }

        Text {
            objectName: "modelFilesStatusText"
            Layout.fillWidth: true
            text: SettingsModels.filesStatus
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
        }
    }
}
