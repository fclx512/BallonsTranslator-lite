import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0

// Bottom-bar PaintQSlider equivalent: 4px groove, accent progress, 22px
// circular handle with an accent core (see ui/custom_widget/slider.py).
Slider {
    id: control

    property string caption: ""
    property int valueWidth: 150
    property real displayValue: -1
    property bool showPercent: true

    // Emitted when a drag/click finishes so callers can flush coalesced saves.
    signal committed()

    Layout.preferredWidth: valueWidth
    Layout.fillWidth: false
    from: 0
    to: 100
    stepSize: 1
    hoverEnabled: true

    onPressedChanged: {
        if (!pressed)
            committed()
    }

    background: Item {
        Rectangle {
            x: control.handle ? control.handle.width / 2 : 0
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(0, parent.width - (control.handle ? control.handle.width : 0))
            height: Theme.space1
            radius: Theme.radiusSm
            color: Theme.border
        }
        Rectangle {
            x: control.handle ? control.handle.width / 2 : 0
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(0, (parent.width - (control.handle ? control.handle.width : 0)) * control.visualPosition)
            height: Theme.space1
            radius: Theme.radiusSm
            color: Theme.accent
        }
    }

    handle: Rectangle {
        x: control.visualPosition * (control.width - width)
        y: (control.height - height) / 2
        width: Theme.space5 + Theme.spaceHalf
        height: width
        radius: width / 2
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.border

        Rectangle {
            anchors.centerIn: parent
            width: Theme.space2 + Theme.spaceHalf
            height: width
            radius: width / 2
            color: Theme.accent
        }
    }

    ToolTip {
        id: tipPopup
        visible: control.hovered || control.pressed
        delay: 200
        text: {
            const base = control.caption.length > 0 ? control.caption + "  " : ""
            const shown = control.displayValue >= 0 ? control.displayValue : control.value
            return base + (control.showPercent
                           ? Math.round(shown) + "%"
                           : String(Math.round(shown)))
        }
        contentItem: Text {
            text: tipPopup.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
        }
        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusSm
        }
    }
}
