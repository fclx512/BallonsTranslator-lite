import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "projectPage"
    spacing: Theme.space4
    Layout.fillWidth: true

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Startup")

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>Reopen the last project automatically when the application starts. Saves time when continuing work on the same project.</p>")

            AppCheckBox {
                objectName: "openStartupCheck"
                text: qsTranslate("ConfigPanel", "Reopen last project on startup")
                checked: SettingsProject.openRecentOnStartup
                onClicked: SettingsProject.setOpenRecentOnStartup(checked)
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Output")

        SettingRow {
            label: qsTranslate("ConfigPanel", "Result image format")
            note: qsTranslate("ConfigPanel", "<p>Choose the output format for translated images:</p><p><b>PNG</b> — lossless quality<br/><b>JPG / WEBP</b> — smaller files, some quality loss<br/><b>JXL</b> — high compression efficiency with lossless option</p>")

            AppComboBox {
                objectName: "formatCombo"
                Layout.preferredWidth: Theme.comboWidthShort
                enabled: !SettingsProject.imgsaveAutoFormat
                model: ["PNG", "JPG", "WEBP", "JXL"]
                currentIndex: SettingsProject.imgsaveFormat
                onActivated: function(index) {
                    SettingsProject.setImgsaveFormat(index)
                }
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Quality")
            note: qsTranslate("ConfigPanel", "<p>Output image quality (<code>0-100</code>). Higher values give better quality but larger file sizes. Applies to <b>JPG</b> and <b>WEBP</b> only. Also used when <b>Auto detect source format</b> matches a lossy source.</p>")

            AppNumberField {
                objectName: "qualityField"
                enabled: SettingsProject.qualityEditable
                minimum: 0
                maximum: 100
                fieldValue: SettingsProject.imgsaveQuality
                onValueEdited: function(newValue) {
                    SettingsProject.setImgsaveQuality(newValue)
                }
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>When enabled, the output format automatically matches the <b>source image format</b>. Overrides the format selected above. If the source uses a lossy format (<b>JPG</b>, <b>WEBP</b>), the <b>Quality</b> setting above is used.</p>")

            AppCheckBox {
                objectName: "autoFormatCheck"
                text: qsTranslate("ConfigPanel", "Auto detect source format")
                checked: SettingsProject.imgsaveAutoFormat
                onClicked: SettingsProject.setImgsaveAutoFormat(checked)
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Intermediate image format")
            note: qsTranslate("ConfigPanel", "<p>Format used for intermediate processing data:</p><p><b>PNG</b> — default lossless option<br/><b>JXL</b> — better compression for mask and inpainted images</p>")

            AppComboBox {
                objectName: "intermediateFormatCombo"
                Layout.preferredWidth: Theme.comboWidthShort
                model: ["PNG", "JXL"]
                currentIndex: SettingsProject.intermediateFormat
                onActivated: function(index) {
                    SettingsProject.setIntermediateFormat(index)
                }
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Backup")

        SettingRow {
            label: qsTranslate("ConfigPanel", "Backup Versions")
            note: qsTranslate("ConfigPanel", "<p>How many <b>batch operations</b> stay undoable. A batch operation is <b>Replace All</b> in the search panel or a batch task in the workbench: each one writes a backup version into a <code>.bt_batch_backup</code> folder inside the project directory before it runs (the project data, plus the affected image regions for workbench tasks). <b>Undo</b> takes the newest version back and consumes it, so <b>1</b> means only the most recent batch operation can be undone; the oldest version is dropped once the limit is exceeded. Versions live in the project folder, so they travel with the project and outlive a restart.</p>")

            AppNumberField {
                objectName: "backupVersionsField"
                minimum: 1
                maximum: 5
                fieldValue: SettingsProject.batchBackupVersions
                onValueEdited: function(newValue) {
                    SettingsProject.setBatchBackupVersions(newValue)
                }
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Temporary Projects")

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>When enabled, projects created by importing individual images (via drag-drop or <b>Open Image…</b>) will be <b>automatically deleted</b> when the application closes.</p><p>Use <b>Save Project As…</b> to keep a project permanently.</p>")

            AppCheckBox {
                objectName: "cleanTempCheck"
                text: qsTranslate("ConfigPanel", "Clean up imported image projects on exit")
                checked: SettingsProject.autoCleanTempProjects
                onClicked: SettingsProject.setAutoCleanTempProjects(checked)
            }
        }
    }
}
