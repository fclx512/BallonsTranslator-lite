import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import "../components"

ColumnLayout {
    id: root
    property string pageTitle: ""

    spacing: Theme.space4
    Layout.fillWidth: true

    SectionCard {
        Layout.fillWidth: true
        title: root.pageTitle

        Text {
            text: qsTr("This page is not migrated to QML yet. Phase 1 covers Interface only.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textMuted
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
    }
}
