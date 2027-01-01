pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0

// Transient toast card. Auto-dismisses after `timeout` ms (hover pauses the
// timer); emits `dismissed()` after the fade-out so a host can drop it.
Rectangle {
    id: root

    property string text: ""
    property string tone: "neutral" // neutral | info | success | warning | danger
    property string actionText: ""
    property int timeout: 4500
    property bool hovered: false
    property bool closing: false

    signal actionClicked()
    signal dismissed()

    readonly property color toneColor: tone === "success" ? Theme.success
        : tone === "warning" ? Theme.warning
        : tone === "danger" ? Theme.danger
        : tone === "info" ? Theme.accent : Theme.textMuted

    implicitWidth: Math.min(toastRow.implicitWidth + Theme.space3 * 2, 460)
    implicitHeight: toastText.implicitHeight + Theme.space2 * 2
    radius: Theme.radiusLg
    color: Theme.bgCard
    border.width: 1
    border.color: Theme.cardBorder
    opacity: closing ? 0.0 : 1.0

    Behavior on opacity {
        enabled: Theme.animationEnabled
        NumberAnimation { duration: Theme.motionFast }
    }

    function beginClose() {
        if (root.closing)
            return
        root.closing = true
        if (Theme.animationEnabled)
            closeDelay.restart()
        else
            root.dismissed()
    }

    Timer {
        id: autoTimer
        interval: root.timeout
        repeat: false
        onTriggered: root.beginClose()
    }

    Timer {
        id: closeDelay
        interval: Theme.motionFast
        repeat: false
        onTriggered: root.dismissed()
    }

    Component.onCompleted: {
        if (root.timeout > 0)
            autoTimer.start()
    }

    HoverHandler {
        id: hover
        onHoveredChanged: {
            root.hovered = hover.hovered
            if (root.closing)
                return
            if (hover.hovered)
                autoTimer.stop()
            else if (root.timeout > 0)
                autoTimer.restart()
        }
    }

    Rectangle {
        id: toneDot
        visible: root.tone !== "neutral"
        anchors.left: parent.left
        anchors.leftMargin: Theme.space3
        anchors.verticalCenter: parent.verticalCenter
        width: 6
        height: 6
        radius: 3
        color: root.toneColor
    }

    RowLayout {
        id: toastRow
        anchors.fill: parent
        anchors.leftMargin: Theme.space3 + (root.tone !== "neutral" ? Theme.space3 : 0)
        anchors.rightMargin: Theme.space2
        anchors.topMargin: Theme.space2
        anchors.bottomMargin: Theme.space2
        spacing: Theme.space2

        Text {
            id: toastText
            Layout.fillWidth: true
            text: root.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
            wrapMode: Text.Wrap
            maximumLineCount: 3
            elide: Text.ElideRight
        }

        AppButton {
            visible: root.actionText.length > 0
            implicitHeight: Theme.controlHeightSm
            leftPadding: Theme.space2
            rightPadding: Theme.space2
            font.pixelSize: Theme.fontSizeSmall
            text: root.actionText
            variant: "secondary"
            onClicked: {
                root.actionClicked()
                root.beginClose()
            }
        }

        Item {
            Layout.preferredWidth: Theme.iconSizeSm + Theme.space1
            Layout.preferredHeight: Theme.iconSizeSm + Theme.space1

            Text {
                anchors.centerIn: parent
                text: "×"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: closeMouse.containsMouse ? Theme.danger : Theme.textMuted
            }
            MouseArea {
                id: closeMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.beginClose()
            }
        }
    }
}
