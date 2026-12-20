import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0

RowLayout {
    id: row
    property string label: ""
    property string note: ""

    spacing: Theme.spaceRow
    Layout.fillWidth: true

    Item {
        Layout.preferredWidth: Theme.configLabelWidth
        Layout.fillHeight: true
        Layout.minimumHeight: Theme.controlHeightSm

        Text {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: Theme.configLabelWidth
            text: row.label
            visible: row.label.length > 0
            horizontalAlignment: Text.AlignRight
            verticalAlignment: Text.AlignVCenter
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
        }
    }

    RowLayout {
        id: controlSlot
        Layout.fillWidth: false
        Layout.alignment: Qt.AlignVCenter
        spacing: Theme.spaceInline
    }

    HelpBadge {
        visible: row.note.length > 0
        note: row.note
        Layout.alignment: Qt.AlignVCenter
    }

    Item {
        Layout.fillWidth: true
        Layout.preferredHeight: 1
    }

    default property alias content: controlSlot.data
}
