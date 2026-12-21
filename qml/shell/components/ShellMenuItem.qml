import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

// Styled MenuItem: 28px row, 180px minimum width, hover strip accentSelected.
MenuItem {
    id: control

    property string shortcut: ""

    implicitWidth: Math.max(Theme.comboWidthShort, contentItem.implicitWidth + leftPadding + rightPadding)
    implicitHeight: Theme.space8 - Theme.space1
    leftPadding: Theme.space2
    rightPadding: Theme.space6 + Theme.space1
                  + (control.shortcut.length > 0 ? Theme.space10 * 2 : 0)
    topPadding: 0
    bottomPadding: 0

    contentItem: Text {
        leftPadding: Theme.space2
        text: control.text
        textFormat: Text.PlainText
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeBody
        color: control.enabled ? Theme.textPrimary : Theme.textDisabled
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    Text {
        anchors.right: control.right
        anchors.rightMargin: control.subMenu || control.checkable
                             ? Theme.space6 + Theme.space1 : Theme.space2
        anchors.verticalCenter: control.verticalCenter
        text: control.shortcut
        visible: control.shortcut.length > 0
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: control.enabled ? Theme.textSecondary : Theme.textDisabled
    }

    indicator: Item {
        x: control.width - width - Theme.space2
        y: (control.height - height) / 2
        width: Theme.iconSize
        height: Theme.iconSize
        visible: control.checkable

        Image {
            id: checkIcon
            anchors.centerIn: parent
            width: Theme.iconSize
            height: Theme.iconSize
            source: "../../assets/icons/checkbox_checked.svg"
            sourceSize.width: Theme.iconSize
            sourceSize.height: Theme.iconSize
            visible: false
        }
        MultiEffect {
            anchors.fill: checkIcon
            source: checkIcon
            visible: control.checked
            colorization: 1.0
            colorizationColor: Theme.iconActive
        }
    }

    arrow: Item {
        x: control.width - width - Theme.space2
        y: (control.height - height) / 2
        width: Theme.iconSize
        height: Theme.iconSize
        visible: control.subMenu

        Image {
            id: arrowIcon
            anchors.centerIn: parent
            width: Theme.iconSizeSm
            height: Theme.iconSizeSm
            source: "../assets/chevron-right.svg"
            sourceSize.width: Theme.iconSizeSm
            sourceSize.height: Theme.iconSizeSm
            visible: false
        }
        MultiEffect {
            anchors.fill: arrowIcon
            source: arrowIcon
            colorization: 1.0
            colorizationColor: Theme.textSecondary
        }
    }

    background: Rectangle {
        radius: Theme.radiusSm
        color: control.highlighted && control.enabled ? Theme.accentSelected : Theme.withAlpha(Theme.accentSelected, 0)
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }
}
