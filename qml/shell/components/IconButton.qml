import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

// Compact tool/icon button shared by the title/left/bottom/right shell bars.
// Icons are pure-white SVG masters under qml/shell/assets/ and are tinted at
// runtime with MultiEffect so no icon file is rewritten per theme.
Item {
    id: root

    property string iconSource: ""
    property bool checked: false
    property bool checkable: true
    property bool menuOpen: false
    property bool outlineOnHover: false
    property bool emphasizeIcon: false
    property string tip: ""
    property color normalIconColor: Theme.iconNormal
    property color hoverIconColor: Theme.iconActive
    property color checkedIconColor: Theme.iconActive
    property color checkedBackground: Theme.accentSelected
    property color checkedBorderColor: Theme.accent
    property int iconSize: Theme.space8
    property bool warningHover: false

    signal clicked()

    implicitWidth: Theme.space8
    implicitHeight: Theme.space8
    enabled: true
    opacity: enabled ? 1.0 : 0.5

    Rectangle {
        id: background
        anchors.fill: parent
        radius: Theme.radiusMd
        color: {
            if (root.checked || root.menuOpen)
                return root.checkedBackground
            if (root.hovered && !root.outlineOnHover)
                return root.warningHover ? Theme.danger : Theme.bgHover
            if (root.warningHover)
                return Theme.withAlpha(Theme.danger, 0)
            return Theme.withAlpha(Theme.bgHover, 0)
        }
        border.width: root.hovered && root.outlineOnHover && !(root.checked || root.menuOpen) ? 1 : 0
        border.color: (root.checked || root.menuOpen) ? root.checkedBorderColor : Theme.border

        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    Image {
        id: iconImage
        anchors.centerIn: parent
        width: root.iconSize
        height: root.iconSize
        source: root.iconSource
        sourceSize.width: root.iconSize
        sourceSize.height: root.iconSize
        fillMode: Image.PreserveAspectFit
        visible: false
    }

    MultiEffect {
        anchors.fill: iconImage
        source: iconImage
        colorization: 1.0
        colorizationColor: {
            if (root.warningHover && root.hovered)
                return Theme.inverseText
            if (root.checked || root.menuOpen)
                return root.checkedIconColor
            if (root.hovered || root.emphasizeIcon)
                return root.hoverIconColor
            return root.normalIconColor
        }
    }

    MouseArea {
        id: hoverArea
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }

    property bool hovered: hoverArea.containsMouse

    ToolTip {
        id: tipPopup
        visible: root.tip.length > 0 && hoverArea.containsMouse
        delay: 500
        text: root.tip
        contentItem: Text {
            text: tipPopup.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
        }
        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: (root.checked || root.menuOpen) ? root.checkedBorderColor : Theme.border
            radius: Theme.radiusSm
        }
    }
}
