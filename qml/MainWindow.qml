import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "shell"
import "canvas"

// Main window shell POC: frameless window with custom title bar, left rail
// (page list / global search panels), central canvas, right panel (drawing /
// text skeletons) and bottom toolbar.  Mirrors the visible layout of
// ui/mainwindow.py without importing legacy widgets into this process.
ApplicationWindow {
    id: window

    objectName: "mainWindow"
    width: 1280
    height: 820
    minimumWidth: 900
    minimumHeight: 600
    visible: true
    title: MainWindow.titleText
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody
    flags: Qt.Window | Qt.FramelessWindowHint

    readonly property int edgeResizeThickness: Theme.space1
    // Legacy MainWindow.PAGE_LIST_WIDTH / SEARCH_WIDTH and right panel 360px;
    // local constants until Theme gains panel tokens.
    readonly property int pageListWidth: Theme.space10 * 6 + Theme.space2
    readonly property int searchPanelWidth: Theme.space10 * 7 + Theme.space5
    readonly property int rightPanelWidth: Theme.space10 * 9

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    Item {
        id: contentRoot
        anchors.fill: parent

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            TitleBar {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.space8
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 0

                LeftBar {}

                // Legacy leftStackWidget / global_search_widget are embedded in
                // the main row (push the canvas right rather than overlaying it).
                Item {
                    Layout.preferredWidth: MainWindow.pageListVisible ? window.pageListWidth : 0
                    Layout.fillHeight: true
                    clip: true
                    PageListPanel {
                        anchors.fill: parent
                        visible: MainWindow.pageListVisible
                    }
                }

                Item {
                    Layout.preferredWidth: MainWindow.searchPanelVisible ? window.searchPanelWidth : 0
                    Layout.fillHeight: true
                    clip: true
                    SearchPanel {
                        anchors.fill: parent
                        visible: MainWindow.searchPanelVisible
                    }
                }

                // Legacy mainHLayout.addSpacing(SPACE_1) before centralStack.
                Item {
                    Layout.preferredWidth: Theme.space1
                    Layout.fillHeight: true
                }

                // Legacy right panel container: canvas | 4px | right panel | 4px margin.
                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: Theme.space1

                    CanvasView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                    }

                    Item {
                        Layout.preferredWidth: MainWindow.rightPanelVisible ? window.rightPanelWidth : 0
                        Layout.fillHeight: true
                        clip: true
                        RightPanel {
                            anchors.fill: parent
                            visible: MainWindow.rightPanelVisible
                        }
                    }

                    Item {
                        Layout.preferredWidth: Theme.space1
                        Layout.fillHeight: true
                    }
                }
            }

            BottomBar {}
        }

        // ── frameless edge resize handles ────────────────────
        MouseArea {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            height: window.edgeResizeThickness
            z: 100
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeVerCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.TopEdge)
            }
        }
        MouseArea {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: window.edgeResizeThickness
            z: 100
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeVerCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.BottomEdge)
            }
        }
        MouseArea {
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: window.edgeResizeThickness
            z: 100
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeHorCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.LeftEdge)
            }
        }
        MouseArea {
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: window.edgeResizeThickness
            z: 100
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeHorCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.RightEdge)
            }
        }
        MouseArea {
            anchors.left: parent.left
            anchors.top: parent.top
            width: window.edgeResizeThickness
            height: window.edgeResizeThickness
            z: 101
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeFDiagCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.LeftEdge | Qt.TopEdge)
            }
        }
        MouseArea {
            anchors.right: parent.right
            anchors.top: parent.top
            width: window.edgeResizeThickness
            height: window.edgeResizeThickness
            z: 101
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeBDiagCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.RightEdge | Qt.TopEdge)
            }
        }
        MouseArea {
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            width: window.edgeResizeThickness
            height: window.edgeResizeThickness
            z: 101
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeBDiagCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.LeftEdge | Qt.BottomEdge)
            }
        }
        MouseArea {
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            width: window.edgeResizeThickness
            height: window.edgeResizeThickness
            z: 101
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeFDiagCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.RightEdge | Qt.BottomEdge)
            }
        }
    }

    // ── shortcuts mirroring the legacy defaults used by the POC ──
    Shortcut {
        sequences: ["Ctrl++", "Ctrl+="]
        onActivated: MainWindow.requestZoomIn()
    }
    Shortcut {
        sequence: "Ctrl+-"
        onActivated: MainWindow.requestZoomOut()
    }
    Shortcut {
        sequence: "Ctrl+0"
        onActivated: MainWindow.requestFitToWindow()
    }
    Shortcut {
        sequence: "A"
        enabled: MainWindow.pageCount > 1
        onActivated: {
            if (MainWindow.currentPageIndex > 0)
                MainWindow.selectPage(MainWindow.currentPageIndex - 1)
            else
                MainWindow.selectPage(MainWindow.pageCount - 1)
        }
    }
    Shortcut {
        sequence: "D"
        enabled: MainWindow.pageCount > 1
        onActivated: {
            if (MainWindow.currentPageIndex + 1 < MainWindow.pageCount)
                MainWindow.selectPage(MainWindow.currentPageIndex + 1)
            else
                MainWindow.selectPage(0)
        }
    }
    Shortcut {
        sequence: "PgUp"
        enabled: MainWindow.pageCount > 1
        onActivated: {
            if (MainWindow.currentPageIndex > 0)
                MainWindow.selectPage(MainWindow.currentPageIndex - 1)
            else
                MainWindow.selectPage(MainWindow.pageCount - 1)
        }
    }
    Shortcut {
        sequence: "PgDown"
        enabled: MainWindow.pageCount > 1
        onActivated: {
            if (MainWindow.currentPageIndex + 1 < MainWindow.pageCount)
                MainWindow.selectPage(MainWindow.currentPageIndex + 1)
            else
                MainWindow.selectPage(0)
        }
    }
    Shortcut {
        sequence: "T"
        onActivated: MainWindow.setTextEditMode(!MainWindow.textEditMode)
    }
    Shortcut {
        sequence: "P"
        onActivated: MainWindow.setPaintMode(!MainWindow.paintMode)
    }
    Shortcut {
        sequence: "Ctrl+A"
        enabled: MainWindow.textEditMode
        onActivated: MainWindow.selectAllBlocks()
    }
}
