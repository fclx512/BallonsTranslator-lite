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

    // Menu content is a ListView whose implicitWidth stays 0; without an
    // explicit width derived from item implicit widths the popup collapses to
    // its horizontal padding and renders as an empty sliver.
    function _maxItemWidth() {
        var maxWidth = 0
        for (var i = 0; i < root.count; ++i) {
            var item = root.itemAt(i)
            if (item && item.visible)
                maxWidth = Math.max(maxWidth, item.implicitWidth)
        }
        return maxWidth
    }

    implicitWidth: Math.max(
        implicitBackgroundWidth + leftInset + rightInset,
        Math.max(Theme.comboWidthShort, _maxItemWidth()) + leftPadding + rightPadding
    )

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
