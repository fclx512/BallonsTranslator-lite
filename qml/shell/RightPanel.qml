import QtQuick
import Ballons.Theme 1.0
import Ballons.Shell 1.0

// Right panel container (legacy rightComicTransStackPanel, fixed 360px):
// index 0 = DrawingPanel, index 1 = TextPanel (driven by bottom-bar modes).
Rectangle {
    id: root

    objectName: "rightPanel"
    color: Theme.bgCard
    radius: Theme.radiusMd

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    DrawingPanelSkeleton {
        anchors.fill: parent
        visible: MainWindow.rightPanelIndex === 0
    }

    TextPanelSkeleton {
        anchors.fill: parent
        visible: MainWindow.rightPanelIndex !== 0
    }
}
