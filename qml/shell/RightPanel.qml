import QtQuick
import Ballons.Theme 1.0
import Ballons.Shell 1.0

// Right panel container (legacy rightComicTransStackPanel, fixed 360px):
// index 0 = DrawingPanel, index 1 = TextPanel (driven by bottom-bar modes).
Rectangle {
    id: root

    objectName: "rightPanel"

    property var hostWindow: null
    readonly property var formatGroupItem: typingPanel ? typingPanel.formatGroupItem : null
    readonly property var textListPanel: typingPanel ? typingPanel.textListPanel : null
    readonly property bool fixedControlsPopupOpen: typingPanel
        ? typingPanel.fixedControlsPopupOpen : false

    // Both panels paint their own cards over the window background.
    color: "transparent"
    radius: Theme.radiusMd

    RepairPanel {
        anchors.fill: parent
        visible: MainWindow.rightPanelIndex === 0
    }

    TypingPanel {
        id: typingPanel
        anchors.fill: parent
        visible: MainWindow.rightPanelIndex !== 0
        hostWindow: root.hostWindow
    }
}
