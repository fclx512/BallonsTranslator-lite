import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

// Menu matching config/stylesheet.css QMenu: 1px radius-md popup on the
// recessed card color, 28px items with a 4px rounded hover strip.
Menu {
    id: root

    padding: Theme.space1
    overlap: 1
    delegate: ShellMenuItem { }

    background: Rectangle {
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.border
        radius: Theme.radiusMd

        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }
}
