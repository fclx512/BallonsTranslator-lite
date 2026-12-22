import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "workbenchPage"
    spacing: Theme.space4
    Layout.fillWidth: true

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Batch Tasks")

        SettingRow {
            label: qsTranslate("ConfigPanel", "False grouping threshold")
            note: qsTranslate("ConfigPanel", "<p>Groups covering more than this share of the page start unchecked in <b>Merge adjacent blocks</b>.</p>")

            AppNumberField {
                objectName: "mergeOversizeField"
                minimum: 10
                maximum: 100
                suffix: "%"
                fieldValue: SettingsWorkbench.mergeOversizePercent
                onValueEdited: function(newValue) {
                    SettingsWorkbench.setMergeOversizePercent(newValue)
                }
            }
        }
    }
}
