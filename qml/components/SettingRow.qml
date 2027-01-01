import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0

// Legacy ConfigFormRow: the inner row is vertically padded by 13px top/bottom
// (4px widget margin + Qt's default 9px layout margin).  Keeping that outer
// rhythm lets rows land on the same y positions as the widget panel.
Item {
    id: row
    property string label: ""
    property string note: ""
    readonly property alias contentItem: controlSlot

    implicitHeight: innerRow.implicitHeight + 26
    Layout.fillWidth: true

    RowLayout {
        id: innerRow
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.spaceRow

        Item {
            Layout.preferredWidth: Theme.configLabelWidth
            Layout.fillHeight: true
            implicitHeight: labelText.visible ? labelText.implicitHeight : 0

            Text {
                id: labelText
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
                font.pixelSize: Theme.fontSizeLeading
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
    }

    default property alias content: controlSlot.data
}
