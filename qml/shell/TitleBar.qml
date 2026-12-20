import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import Ballons.Shell 1.0
import "components"

// Custom title bar (32px) mirroring ui/mainwindowbars.py::TitleBar:
// [icon spacer][Edit][View][Tools][Help] ... title ... [min][max][close]
Rectangle {
    id: root

    objectName: "titleBar"
    height: Theme.space8
    color: Theme.bgCard

    // Legacy window-control widths (minBtn/maxBtn/closeBtn QSS padding).
    readonly property int windowButtonWidth: Theme.space10 + Theme.space2
    readonly property bool isMaximized: Window.window ? Window.window.visibility === Window.Maximized : false

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    // Dragging anywhere on the empty title-bar surface starts the native move.
    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton
        onPressed: function(mouse) {
            if (mouse.button === Qt.LeftButton && Window.window) {
                Window.window.startSystemMove()
            }
        }
        onDoubleClicked: root.toggleMaximize()
    }

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 1
        color: Theme.border
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionNormal }
        }
    }

    function toggleMaximize() {
        if (!Window.window)
            return
        if (Window.window.visibility === Window.Maximized)
            Window.window.showNormal()
        else
            Window.window.showMaximized()
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        // Legacy iconLabel spacer (LEFTBAR_WIDTH - 12 = 36).
        Item {
            Layout.preferredWidth: Theme.space8 + Theme.space1
            Layout.fillHeight: true
        }

        TitleBarButton {
            id: editButton
            objectName: "titleEditButton"
            label: qsTranslate("TitleBar", "Edit")
            menuOpen: editMenu.opened
            onClicked: {
                editMenu.x = x
                editMenu.y = root.height
                editMenu.open()
            }
        }

        TitleBarButton {
            id: viewButton
            objectName: "titleViewButton"
            label: qsTranslate("TitleBar", "View")
            menuOpen: viewMenu.opened
            onClicked: {
                viewMenu.x = x
                viewMenu.y = root.height
                viewMenu.open()
            }
        }

        TitleBarButton {
            id: toolsButton
            objectName: "titleToolsButton"
            label: qsTranslate("TitleBar", "Tools")
            menuOpen: toolsMenu.opened
            onClicked: {
                toolsMenu.x = x
                toolsMenu.y = root.height
                toolsMenu.open()
            }
        }

        TitleBarButton {
            id: helpButton
            objectName: "titleHelpButton"
            label: qsTranslate("TitleBar", "Help")
            menuOpen: helpMenu.opened
            onClicked: {
                helpMenu.x = x
                helpMenu.y = root.height
                helpMenu.open()
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
        }

        Text {
            id: titleLabel
            objectName: "titleLabel"
            Layout.maximumWidth: Math.max(Theme.space10, root.width * 0.5)
            text: MainWindow.titleText
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            elide: Text.ElideMiddle
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
        }

        IconButton {
            id: minButton
            objectName: "titleMinButton"
            Layout.preferredWidth: root.windowButtonWidth
            Layout.preferredHeight: root.height
            iconSource: Qt.resolvedUrl("assets/titlebar_min.svg")
            iconSize: Theme.iconSize
            checkable: false
            onClicked: {
                if (Window.window)
                    Window.window.showMinimized()
            }
        }

        IconButton {
            id: maxButton
            objectName: "titleMaxButton"
            Layout.preferredWidth: root.windowButtonWidth
            Layout.preferredHeight: root.height
            iconSource: root.isMaximized ? Qt.resolvedUrl("assets/titlebar_windowmode.svg")
                                         : Qt.resolvedUrl("assets/titlebar_max.svg")
            iconSize: Theme.iconSize
            checkable: false
            onClicked: root.toggleMaximize()
        }

        IconButton {
            id: closeButton
            objectName: "titleCloseButton"
            Layout.preferredWidth: root.windowButtonWidth
            Layout.preferredHeight: root.height
            iconSource: Qt.resolvedUrl("assets/titlebar_close.svg")
            iconSize: Theme.iconSize - Theme.spaceHalf
            checkable: false
            emphasizeIcon: true
            warningHover: true
            onClicked: {
                if (Window.window)
                    Window.window.close()
            }
        }
    }

    // ── Edit menu ────────────────────────────────────────────
    ShellMenu {
        id: editMenu
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Undo")
            onTriggered: MainWindow.triggerAction("undo")
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Redo")
            onTriggered: MainWindow.triggerAction("redo")
        }
        MenuSeparator {
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.border
            }
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Search")
            onTriggered: MainWindow.triggerAction("page_search")
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Global Search")
            onTriggered: {
                MainWindow.triggerAction("global_search")
                if (!MainWindow.searchPanelVisible)
                    MainWindow.toggleSearchPanel()
            }
        }
    }

    // ── View menu ────────────────────────────────────────────
    ShellMenu {
        id: viewMenu
        ShellMenu {
            title: qsTranslate("TitleBar", "Display Language")
            ShellMenuItem {
                text: "English"
                checkable: true
                checked: MainWindow.displayLang === "English"
                onTriggered: MainWindow.setDisplayLang("English")
            }
            ShellMenuItem {
                text: "简体中文"
                checkable: true
                checked: MainWindow.displayLang === "zh_CN"
                onTriggered: MainWindow.setDisplayLang("zh_CN")
            }
        }
        MenuSeparator {
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.border
            }
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Drawing Board")
            checkable: true
            checked: MainWindow.paintMode
            onTriggered: MainWindow.setPaintMode(!MainWindow.paintMode)
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Text Editor")
            checkable: true
            checked: MainWindow.textEditMode
            onTriggered: MainWindow.setTextEditMode(!MainWindow.textEditMode)
        }
        MenuSeparator {
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.border
            }
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Dark Mode")
            checkable: true
            checked: Settings.darkMode
            onTriggered: Settings.setDarkMode(!Settings.darkMode)
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Overflow Mode")
            checkable: true
            checked: MainWindow.overflowMode
            onTriggered: MainWindow.setOverflowMode(!MainWindow.overflowMode)
        }
        MenuSeparator {
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.border
            }
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Sequence Badge")
            checkable: true
            checked: Settings.showSeqBadge
            onTriggered: Settings.setShowSeqBadge(!Settings.showSeqBadge)
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Overflow Clip")
            checkable: true
            checked: Settings.clipTextOverflow
            onTriggered: Settings.setClipTextOverflow(!Settings.clipTextOverflow)
        }
    }

    // ── Tools menu ───────────────────────────────────────────
    ShellMenu {
        id: toolsMenu
        ShellMenu {
            title: qsTranslate("TitleBar", "Batch processing")
            ShellMenuItem {
                text: qsTranslate("TitleBar", "Merge adjacent text blocks…")
                onTriggered: MainWindow.triggerAction("workbench_merge")
            }
            ShellMenuItem {
                text: qsTranslate("TitleBar", "Fill simple backgrounds…")
                onTriggered: MainWindow.triggerAction("workbench_simple_inpaint")
            }
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Translation materials…")
            onTriggered: MainWindow.triggerAction("workbench_translation_prep")
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Colors and speakers…")
            onTriggered: MainWindow.triggerAction("workbench_fg_palette")
        }
        MenuSeparator {
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.border
            }
        }
        ShellMenu {
            title: qsTranslate("TitleBar", "Text and styles")
            ShellMenuItem {
                text: qsTranslate("TitleBar", "Font Style Manager")
                onTriggered: MainWindow.triggerAction("font_style_manager")
            }
            ShellMenuItem {
                text: qsTranslate("TitleBar", "Whole-book Alignment")
                onTriggered: MainWindow.triggerAction("whole_book_align")
            }
            ShellMenuItem {
                text: qsTranslate("TitleBar", "Normalize Breaks…")
                onTriggered: MainWindow.triggerAction("normalize_breaks")
            }
        }
        ShellMenu {
            title: qsTranslate("TitleBar", "Pages and images")
            ShellMenuItem {
                text: qsTranslate("TitleBar", "Path Reorder…")
                onTriggered: MainWindow.triggerAction("path_reorder")
            }
            ShellMenuItem {
                text: qsTranslate("TitleBar", "Pair No-text Images…")
                onTriggered: MainWindow.triggerAction("pair_no_text")
            }
        }
        MenuSeparator {
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.border
            }
        }
        ShellMenuItem {
            text: qsTranslate("TitleBar", "Soft Keyboard")
            checkable: true
            checked: MainWindow.softKeyboardEnabled
            onTriggered: MainWindow.setSoftKeyboardEnabled(!MainWindow.softKeyboardEnabled)
        }
    }

    // ── Help menu ────────────────────────────────────────────
    ShellMenu {
        id: helpMenu
        ShellMenuItem {
            text: qsTranslate("TitleBar", "About BallonsTranslator-lite")
            onTriggered: MainWindow.triggerAction("about")
        }
    }
}
