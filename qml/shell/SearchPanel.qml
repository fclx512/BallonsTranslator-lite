import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0

// Global search panel skeleton (legacy width 300).  The full search tree /
// replace controls stay in the legacy widget until their controller is split.
Rectangle {
    id: root

    objectName: "searchPanel"
    color: Theme.bgRecessed
    radius: Theme.radiusMd
    border.width: 1
    border.color: Theme.border
    clip: true

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space3
        spacing: Theme.space2

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.controlHeightSm
            radius: Theme.radiusMd
            color: Theme.bgInput
            border.width: 1
            border.color: Theme.border

            TextInput {
                anchors.fill: parent
                anchors.leftMargin: Theme.space2
                anchors.rightMargin: Theme.space2
                verticalAlignment: TextInput.AlignVCenter
                clip: true
                selectByMouse: true
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                selectedTextColor: Theme.inverseText
                selectionColor: Theme.accent
            }
        }

        Text {
            Layout.fillWidth: true
            Layout.topMargin: Theme.space2
            text: qsTranslate("TitleBar", "Global Search")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
            wrapMode: Text.Wrap
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
        }
    }
}
