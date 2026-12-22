import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import "../components"

// Shared recent-activity footer used by the tool dialogs.  Mirrors the legacy
// workbench bottom bar: an Activity toggle plus the latest status line and a
// collapsible plain-text log capped at 200 lines.
ColumnLayout {
    id: root

    property string toggleObjectName: ""
    property alias latestText: latestLabel.text
    property bool expanded: false
    property var entries: []
    readonly property string defaultText: qsTranslate("GlossaryAgentPanel", "No recent activity for this task.")

    function push(line) {
        var text = String(line || "")
        if (text.length === 0)
            return
        var copy = root.entries.slice()
        copy.push(text)
        if (copy.length > 200)
            copy = copy.slice(copy.length - 200)
        root.entries = copy
        root.latestText = text
    }

    function clear() {
        root.entries = []
    }

    spacing: Theme.space2

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 1
        color: Theme.border
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space2

        AppButton {
            objectName: root.toggleObjectName
            selected: root.expanded
            text: qsTranslate("GlossaryAgentPanel", "Activity")
            tip: qsTranslate("GlossaryAgentPanel", "Show or hide recent activity (up to 200 lines).")
            onClicked: root.expanded = !root.expanded
        }
        Text {
            id: latestLabel
            Layout.fillWidth: true
            text: root.defaultText
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textSecondary
            elide: Text.ElideRight
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 140
        visible: root.expanded
        color: Theme.bgRecessed
        radius: Theme.radiusMd
        border.width: 1
        border.color: Theme.border
        clip: true

        ScrollView {
            anchors.fill: parent
            anchors.margins: Theme.space2
            clip: true

            TextArea {
                readOnly: true
                text: root.entries.join("\n")
                wrapMode: TextEdit.Wrap
                textFormat: TextEdit.PlainText
                selectByMouse: true
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
                background: null
            }
        }
    }
}
