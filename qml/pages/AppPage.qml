import QtQuick
import QtQuick.Layouts
import QtQuick.Dialogs
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "appPage"
    spacing: Theme.space4
    Layout.fillWidth: true

    FileDialog {
        id: photoshopDialog
        title: qsTranslate("ConfigPanel", "Select Photoshop Executable")
        fileMode: FileDialog.OpenFile
        nameFilters: [
            qsTranslate("ConfigPanel", "Executables (*.exe)"),
            qsTranslate("ConfigPanel", "All Files (*)")
        ]
        currentFolder: SettingsApp.dialogFolderUrl
        onAccepted: SettingsApp.setPhotoshopPath(selectedFile)
    }

    FileDialog {
        id: exportConfigDialog
        title: qsTranslate("ConfigPanel", "Export Config")
        fileMode: FileDialog.SaveFile
        nameFilters: ["JSON (*.json)"]
        defaultSuffix: "json"
        currentFolder: SettingsApp.dialogFolderUrl
        onAccepted: SettingsApp.exportConfig(selectedFile)
    }

    FileDialog {
        id: importConfigDialog
        title: qsTranslate("ConfigPanel", "Import Config")
        fileMode: FileDialog.OpenFile
        nameFilters: ["JSON (*.json)"]
        currentFolder: SettingsApp.dialogFolderUrl
        onAccepted: SettingsApp.importConfig(selectedFile)
    }

    ConfirmDialog {
        id: commitUpdateConfirm
        dialogTitle: qsTranslate("CommitUpdateDialog", "Update Now")
        message: qsTranslate("CommitUpdateDialog", "Local changes will be overwritten")
                 + "\n\n"
                 + qsTranslate("ConfigPanel", "Updates from the latest commit are unverified developer changes and are not guaranteed to work on every device.")
        confirmText: qsTranslate("CommitUpdateDialog", "Update Now")
        cancelText: qsTranslate("CommitUpdateDialog", "Cancel")
        onConfirmed: SettingsApp.applyCommitUpdate()
    }

    ConfirmDialog {
        id: regenConfirm
        dialogTitle: qsTranslate("ConfigPanel", "Regenerate demo animations")
        message: qsTranslate("ConfigPanel", "Regenerate the {count} note demo animations now?").replace("{count}", String(SettingsApp.helpAnimTotal))
                 + "\n\n"
                 + qsTranslate("ConfigPanel", "<p>The {count} animations will be re-rendered in the background using this machine's screen scaling and system fonts and written to the local override folder, which takes priority for display. It takes a few dozen seconds and progress is printed to the terminal; note popups opened afterwards use the new animations.</p>").replace("{count}", String(SettingsApp.helpAnimTotal))
        confirmText: qsTranslate("ConfigPanel", "Run")
        onConfirmed: SettingsApp.startRegenHelpAnim()
    }

    ConfirmDialog {
        id: restoreConfirm
        dialogTitle: qsTranslate("ConfigPanel", "Restore default animations")
        message: qsTranslate("ConfigPanel", "Delete the locally generated demo animations?")
                 + "\n\n"
                 + qsTranslate("ConfigPanel", "<p>All animation files in the local override folder will be deleted and note popups fall back to the repository default animations. The repository defaults themselves are not touched.</p>")
        confirmText: qsTranslate("ConfigPanel", "Delete")
        onConfirmed: SettingsApp.restoreHelpAnim()
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Updates")

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>Automatically check for a newer release when the application starts. You will only be notified when a new version is available.</p>")

            AppCheckBox {
                objectName: "checkUpdateStartupCheck"
                text: qsTranslate("ConfigPanel", "Check update on startup")
                checked: SettingsApp.checkUpdateOnStartup
                onClicked: SettingsApp.setCheckUpdateOnStartup(checked)
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Update status:")
            note: qsTranslate("ConfigPanel", "<p>Manually trigger a version check and view the current and latest release numbers.</p>")

            RowLayout {
                spacing: Theme.space3

                AppButton {
                    objectName: "checkUpdateButton"
                    enabled: !SettingsApp.updateChecking
                    text: qsTranslate("ConfigPanel", "Check update")
                    onClicked: SettingsApp.checkUpdate()
                }
                Text {
                    text: qsTranslate("ConfigPanel", "Current version: ") + SettingsApp.currentVersion
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textSecondary
                }
                Text {
                    objectName: "latestVersionLabel"
                    text: qsTranslate("ConfigPanel", "Latest version: ") + SettingsApp.latestVersion
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textSecondary
                }
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Developer channel:")

            RowLayout {
                spacing: Theme.spaceInline

                AppButton {
                    objectName: "checkCommitButton"
                    enabled: !SettingsApp.commitChecking
                    text: qsTranslate("ConfigPanel", "Check commit updates")
                    onClicked: SettingsApp.checkCommitUpdates()
                }
                AppButton {
                    objectName: "commitApplyButton"
                    variant: "primary"
                    visible: SettingsApp.commitUpdateAvailable && !SettingsApp.commitChecking
                    text: qsTranslate("CommitUpdateDialog", "Update Now")
                    onClicked: commitUpdateConfirm.open()
                }
                AppButton {
                    objectName: "commitRestartButton"
                    visible: SettingsApp.commitRestartRequired
                    text: qsTranslate("CommitUpdateDialog", "Restart Now")
                    onClicked: SettingsApp.requestRestart()
                }
            }
        }

        Text {
            Layout.fillWidth: true
            Layout.leftMargin: Theme.configLabelWidth + Theme.spaceRow
            text: "⚠ " + qsTranslate("ConfigPanel", "Updates from the latest commit are unverified developer changes and are not guaranteed to work on every device.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.warning
            wrapMode: Text.Wrap
        }

        Text {
            objectName: "commitStatusText"
            visible: SettingsApp.commitStatus.length > 0
            Layout.fillWidth: true
            Layout.leftMargin: Theme.configLabelWidth + Theme.spaceRow
            text: SettingsApp.commitStatus
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
        }

        Text {
            objectName: "commitChangelogText"
            visible: SettingsApp.commitChangelog.length > 0
            Layout.fillWidth: true
            Layout.leftMargin: Theme.configLabelWidth + Theme.spaceRow
            text: SettingsApp.commitChangelog
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "External Editor")

        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.space1

            RowLayout {
                spacing: Theme.space1
                Text {
                    text: qsTranslate("ConfigPanel", "Photoshop Path")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textPrimary
                }
                HelpBadge {
                    note: qsTranslate("ConfigPanel", "<p>Path to <b>Photoshop.exe</b> for editing inpainted images externally. If empty, the application will attempt to locate Photoshop via the Windows Registry automatically.</p>")
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.spaceInline

                AppTextField {
                    objectName: "photoshopPathField"
                    Layout.fillWidth: true
                    placeholderText: qsTranslate("ConfigPanel", "Photoshop.exe path (leave empty to auto-detect)")
                    fieldValue: SettingsApp.photoshopPath
                    onEdited: function(text) {
                        SettingsApp.setPhotoshopPath(text)
                    }
                }
                AppButton {
                    objectName: "photoshopBrowseButton"
                    text: qsTranslate("ConfigPanel", "Browse…")
                    onClicked: photoshopDialog.open()
                }
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Workbench Prompts")

        SettingRow {
            label: ""

            AppCheckBox {
                objectName: "confirmCostlyCheck"
                text: qsTranslate("ConfigPanel", "Confirm Costly Workbench Actions")
                tip: qsTranslate("ConfigPanel", "Ask for confirmation before workbench actions that call the AI (e.g. Prepare for translation).")
                checked: SettingsApp.workbenchConfirmCostly
                onClicked: SettingsApp.setWorkbenchConfirmCostly(checked)
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Import / Export")

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>API profiles will be exported without <b>api_key</b> and <b>proxy</b> fields. Structure and all other settings remain intact. Uncheck to include credentials (not recommended for sharing).</p>")

            AppCheckBox {
                objectName: "excludeKeysCheck"
                text: qsTranslate("ConfigPanel", "Exclude API keys when exporting")
                checked: SettingsApp.exportExcludeApiKeys
                onClicked: SettingsApp.setExportExcludeApiKeys(checked)
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Export file:")
            note: qsTranslate("ConfigPanel", "<p>Save current settings to a <b>.json</b> file. Useful for backups or transferring configurations between machines.</p>")

            AppButton {
                objectName: "exportConfigButton"
                text: qsTranslate("ConfigPanel", "Export Config...")
                onClicked: exportConfigDialog.open()
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Import file:")
            note: qsTranslate("ConfigPanel", "<p>Load settings from a previously exported <b>.json</b> file. A compatibility summary will be shown before applying.</p>")

            AppButton {
                objectName: "importConfigButton"
                text: qsTranslate("ConfigPanel", "Import Config...")
                onClicked: importConfigDialog.open()
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Note Animations")

        SettingRow {
            label: qsTranslate("ConfigPanel", "Note animations:")
            note: qsTranslate("ConfigPanel", "<p>The popup demo animations are rendered with the screen scaling and system fonts of the machine that generated them. The repository ships default animations for distribution; regenerating writes a local override that takes priority for display, and the restore button deletes the override to fall back to the defaults.</p>")

            RowLayout {
                spacing: Theme.space3

                AppButton {
                    objectName: "regenAnimButton"
                    enabled: !SettingsApp.helpAnimBusy
                    text: qsTranslate("ConfigPanel", "Regenerate demo animations")
                    onClicked: regenConfirm.open()
                }
                AppButton {
                    objectName: "restoreAnimButton"
                    enabled: SettingsApp.helpAnimRestoreEnabled
                    text: qsTranslate("ConfigPanel", "Restore default animations")
                    onClicked: restoreConfirm.open()
                }
                Text {
                    text: SettingsApp.helpAnimStatus
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
            }
        }

        Text {
            visible: SettingsApp.helpAnimError.length > 0
            Layout.fillWidth: true
            text: SettingsApp.helpAnimError
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.danger
            wrapMode: Text.Wrap
        }
    }

    Text {
        visible: SettingsApp.statusMessage.length > 0
        Layout.fillWidth: true
        objectName: "appStatusText"
        text: SettingsApp.statusMessage
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textSecondary
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
    }
}
