pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Window
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../typing_prototype"

// Right panel container (legacy rightComicTransStackPanel, fixed 360px):
// index 0 = drawing panel card, index 1 = typing panel (format + text cards).
Item {
    id: root

    objectName: "rightPanel"
    property var openSections: []
    property alias typingPanel: typingPanel
    readonly property bool textMode: MainWindow.rightPanelIndex !== 0

    RepairPanel {
        anchors.fill: parent
        visible: !root.textMode
    }

    TypingPanel {
        id: typingPanel
        anchors.fill: parent
        visible: root.textMode
        hostWindow: Window.window
        openSections: root.openSections
    }
}
