pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0

// Small selectable / removable chip (pill). Optional right-side remove button.
Rectangle {
    id: root

    property string text: ""
    property bool selected: false
    property bool removable: false
    property string tone: "neutral" // neutral | info | success | warning | danger
    signal clicked()
    signal removed()

    readonly property color toneColor: tone === "success" ? Theme.success
        : tone === "warning" ? Theme.warning
        : tone === "danger" ? Theme.danger
        : tone === "info" ? Theme.accent : Theme.textMuted
    readonly property color fillColor: selected
        ? (tone === "success" ? Theme.successSoft
           : tone === "warning" ? Theme.warningSoft
           : tone === "danger" ? Theme.dangerSoft
           : tone === "info" ? Theme.infoSoft : Theme.accentSelected)
        : Theme.bgInput
    readonly property color inkColor: selected
        ? (tone === "success" ? Theme.successInk
           : tone === "warning" ? Theme.warningInk
           : tone === "danger" ? Theme.dangerInk
           : tone === "info" ? Theme.infoInk : Theme.textPrimary)
        : Theme.textSecondary

    implicitHeight: Theme.space6
    implicitWidth: chipRow.implicitWidth + Theme.space3 * 2
    radius: height / 2
    color: fillColor
    border.width: 1
    border.color: selected && tone !== "neutral"
                  ? Theme.withAlpha(toneColor, 0.35)
                  : Theme.cardBorder
    opacity: enabled ? 1.0 : 0.45

    MouseArea {
        id: bodyMouse
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }

    RowLayout {
        id: chipRow
        anchors.centerIn: parent
        spacing: Theme.space1

        Text {
            text: root.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            font.weight: root.selected ? Font.DemiBold : Font.Normal
            color: root.inkColor
            elide: Text.ElideRight
        }

        Item {
            visible: root.removable
            Layout.preferredWidth: Theme.iconSizeSm
            Layout.preferredHeight: Theme.iconSizeSm
            z: 2

            Text {
                anchors.centerIn: parent
                text: "×"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: removeMouse.containsMouse ? Theme.danger : Theme.textMuted
            }
            MouseArea {
                id: removeMouse
                anchors.fill: parent
                anchors.margins: -Theme.spaceHalf
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.removed()
            }
        }
    }
}
