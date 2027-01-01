pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

// Two-part action button: main area fires `clicked()`, the arrow fires
// `menuRequested()` so the caller can open a menu anchored below the button.
Rectangle {
    id: root

    property string text: ""
    property bool primary: false
    property string tip: ""
    property bool menuOpen: false
    signal clicked()
    signal menuRequested()

    implicitHeight: Theme.controlHeight
    implicitWidth: mainLabel.implicitWidth + Theme.space4 * 2 + divider.width + arrowArea.width
    radius: Theme.radiusMd
    color: {
        if (!root.enabled)
            return Theme.bgButton
        if (root.primary)
            return (mainMouse.pressed || arrowMouse.pressed) ? Theme.withAlpha(Theme.accent, 0.82)
                 : (mainMouse.containsMouse || arrowMouse.containsMouse) ? Theme.withAlpha(Theme.accent, 0.88)
                 : Theme.accent
        return (mainMouse.pressed || arrowMouse.pressed) ? Theme.bgPressed
             : (mainMouse.containsMouse || arrowMouse.containsMouse) ? Theme.bgHover
             : Theme.bgButton
    }
    border.width: 1
    border.color: root.primary ? root.color
                : root.menuOpen ? Theme.accent : Theme.border
    opacity: root.enabled ? 1.0 : 0.6

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionFast }
    }

    Row {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            id: mainArea
            width: parent.width - divider.width - arrowArea.width
            height: parent.height
            color: "transparent"

            Text {
                id: mainLabel
                anchors.centerIn: parent
                text: root.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: root.primary ? Theme.inverseText : Theme.textPrimary
            }

            MouseArea {
                id: mainMouse
                anchors.fill: parent
                hoverEnabled: true
                enabled: root.enabled
                cursorShape: Qt.PointingHandCursor
                onClicked: root.clicked()
            }
        }

        Rectangle {
            id: divider
            width: 1
            height: parent.height - Theme.space2 * 2
            y: Theme.space2
            color: root.primary ? Theme.withAlpha(Theme.inverseText, 0.35) : Theme.border
        }

        Rectangle {
            id: arrowArea
            width: Theme.space6
            height: parent.height
            radius: Theme.radiusMd
            color: root.menuOpen
                   ? (root.primary ? Theme.withAlpha(Theme.accent, 0.8) : Theme.bgPressed)
                   : "transparent"

            Image {
                id: arrowImage
                anchors.centerIn: parent
                source: "assets/chevron-right.svg"
                rotation: 90
                sourceSize.width: Theme.iconSizeSm
                sourceSize.height: Theme.iconSizeSm
                visible: false
            }
            MultiEffect {
                anchors.fill: arrowImage
                source: arrowImage
                colorization: 1.0
                colorizationColor: root.primary ? Theme.inverseText : Theme.iconNormal
            }

            MouseArea {
                id: arrowMouse
                anchors.fill: parent
                hoverEnabled: true
                enabled: root.enabled
                cursorShape: Qt.PointingHandCursor
                onClicked: root.menuRequested()
            }
        }
    }

    ToolTip.visible: root.tip.length > 0 && (mainMouse.containsMouse || arrowMouse.containsMouse)
    ToolTip.text: root.tip
    ToolTip.delay: 450
}
