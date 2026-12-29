import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "components"

// Left vertical bar (48px) matching ui/mainwindowbars.py::LeftBar:
// Open menu, Page List, Global Search, spacer, Settings, Run.
Rectangle {
    id: root

    objectName: "leftBar"
    Layout.preferredWidth: Theme.space10 + Theme.space2
    Layout.fillHeight: true
    color: Theme.bgCard

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: Theme.space1
        anchors.rightMargin: Theme.space1
        anchors.topMargin: Theme.space4
        anchors.bottomMargin: Theme.space4
        spacing: Theme.space5

        // Open menu button: click pops the menu; hover is a 1px outline (not a
        // toggle), active tint only while the menu is open (legacy OpenBtn).
        IconButton {
            id: openButton
            objectName: "leftOpenButton"
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: Theme.space8
            Layout.preferredHeight: Theme.space8
            iconSource: Qt.resolvedUrl("assets/openbtn.svg")
            iconSize: Theme.space8 - Theme.space1
            checkable: false
            outlineOnHover: true
            menuOpen: openMenu.opened
            onClicked: {
                openMenu.x = openButton.width
                openMenu.y = 0
                openMenu.open()
            }
        }

        IconButton {
            id: pageListButton
            objectName: "leftPageListButton"
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: Theme.space8
            Layout.preferredHeight: Theme.space8
            iconSource: Qt.resolvedUrl("assets/showpagelist.svg")
            iconSize: Theme.space8 - Theme.space1
            checked: MainWindow.pageListVisible
            onClicked: MainWindow.togglePageList()
        }

        IconButton {
            id: searchButton
            objectName: "leftSearchButton"
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: Theme.space8
            Layout.preferredHeight: Theme.space8
            iconSource: Qt.resolvedUrl("assets/search.svg")
            iconSize: Theme.space8 - Theme.space1
            checked: MainWindow.searchPanelVisible
            tip: qsTranslate("LeftBar", "Global Search (Ctrl+G)")
            onClicked: MainWindow.toggleSearchPanel()
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
        }

        IconButton {
            id: configButton
            objectName: "leftConfigButton"
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: Theme.space8
            Layout.preferredHeight: Theme.space8
            iconSource: Qt.resolvedUrl("assets/leftbar_config.svg")
            iconSize: Theme.space8 - Theme.space1
            checked: MainWindow.configPanelOpen
            onClicked: MainWindow.toggleConfigPanel()
        }

        Rectangle {
            id: runButton
            objectName: "leftRunButton"
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: Theme.space8
            Layout.preferredHeight: Theme.controlHeightSm
            radius: Theme.radiusMd
            color: runMouse.pressed ? Theme.bgPressed
                 : runMouse.containsMouse ? Theme.bgHover
                 : Theme.bgButton
            border.width: 1
            border.color: runMouse.containsMouse ? Theme.accent : Theme.border

            Behavior on color {
                enabled: Theme.animationEnabled
                ColorAnimation { duration: Theme.motionFast }
            }

            Text {
                anchors.centerIn: parent
                text: qsTranslate("LeftBar", "Run")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall - Theme.spaceHalf
                color: Theme.textPrimary
            }

            MouseArea {
                id: runMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: MainWindow.triggerAction("run")
            }
        }
    }

    ShellMenu {
        id: openMenu
        ShellMenuItem {
            text: qsTranslate("LeftBar", "Open Folder ...")
            shortcut: "Ctrl+O"
            onTriggered: folderDialog.open()
        }
        ShellMenuItem {
            text: qsTranslate("LeftBar", "Open Project ... *.json")
            onTriggered: projectDialog.open()
        }
        ShellMenuItem {
            text: qsTranslate("LeftBar", "Open AI Draft ...")
            onTriggered: aiDraftDialog.open()
        }
        ShellMenuItem {
            text: qsTranslate("LeftBar", "Open Image ...")
            onTriggered: MainWindow.triggerAction("open_image")
        }
        ShellMenu {
            id: recentMenu
            title: qsTranslate("LeftBar", "Open Recent")
            enabled: MainWindow.recentProjectCount > 0
            Repeater {
                model: {
                    MainWindow.recentProjectCount
                    return recentMenu.opened ? MainWindow.recentProjects() : []
                }
                ShellMenuItem {
                    required property string modelData
                    text: modelData
                    onTriggered: MainWindow.loadProject(modelData)
                }
            }
            MenuSeparator {
                visible: MainWindow.recentProjectCount > 0
                contentItem: Rectangle {
                    implicitHeight: 1
                    color: Theme.border
                }
            }
            ShellMenuItem {
                text: qsTranslate("LeftBar", "Clear History")
                visible: MainWindow.recentProjectCount > 0
                onTriggered: MainWindow.clearRecentProjects()
            }
        }
        MenuSeparator {
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.border
            }
        }
        ShellMenuItem {
            text: qsTranslate("LeftBar", "Save Project")
            shortcut: "Ctrl+S"
            onTriggered: MainWindow.triggerAction("save_project")
        }
        ShellMenuItem {
            text: qsTranslate("LeftBar", "Save Project As ...")
            shortcut: "Ctrl+Shift+S"
            onTriggered: saveProjectDialog.open()
        }
        ShellMenuItem {
            text: qsTranslate("LeftBar", "Export source text as TXT")
            onTriggered: exportSrcDialog.open()
        }
        ShellMenuItem {
            text: qsTranslate("LeftBar", "Export translation as TXT")
            onTriggered: exportTransDialog.open()
        }
        ShellMenuItem {
            text: qsTranslate("LeftBar", "Import translation from TXT")
            onTriggered: MainWindow.triggerAction("import_trans_txt")
        }
    }

    Shortcut {
        sequence: "Ctrl+O"
        onActivated: folderDialog.open()
    }
    Shortcut {
        sequence: "Ctrl+S"
        onActivated: MainWindow.triggerAction("save_project")
    }
    Shortcut {
        sequence: "Ctrl+Shift+S"
        onActivated: saveProjectDialog.open()
    }

    FolderDialog {
        id: folderDialog
        title: qsTranslate("LeftBar", "Select Directory")
        onAccepted: MainWindow.loadProject(selectedFolder)
    }

    FolderDialog {
        id: aiDraftDialog
        title: qsTranslate("LeftBar", "Open AI Draft ...")
        onAccepted: MainWindow.openAiDraft(selectedFolder)
    }

    FileDialog {
        id: projectDialog
        title: qsTranslate("LeftBar", "Open Project ... *.json")
        nameFilters: ["Project files (*.json)"]
        onAccepted: MainWindow.loadProject(selectedFile)
    }

    FileDialog {
        id: saveProjectDialog
        title: qsTranslate("LeftBar", "Save Project As ...")
        fileMode: FileDialog.SaveFile
        nameFilters: ["Project files (*.json)"]
        onAccepted: MainWindow.saveProjectAs(selectedFile)
    }

    FileDialog {
        id: exportSrcDialog
        title: qsTranslate("LeftBar", "Export source text as TXT")
        fileMode: FileDialog.SaveFile
        nameFilters: ["Text files (*.txt)"]
        onAccepted: MainWindow.exportSourceTxtTo(selectedFile)
    }

    FileDialog {
        id: exportTransDialog
        title: qsTranslate("LeftBar", "Export translation as TXT")
        fileMode: FileDialog.SaveFile
        nameFilters: ["Text files (*.txt)"]
        onAccepted: MainWindow.exportTranslationTxtTo(selectedFile)
    }

    FileDialog {
        id: openImageDialog
        title: qsTranslate("LeftBar", "Open Image ...")
        nameFilters: ["Images (*.bmp *.jpg *.jpeg *.png *.webp *.jxl)", "All files (*)"]
        onAccepted: MainWindow.openImageFile(selectedFile)
    }

    FileDialog {
        id: importTransDialog
        title: qsTranslate("LeftBar", "Import translation from TXT")
        nameFilters: ["Text files (*.txt *.md)", "All files (*)"]
        onAccepted: MainWindow.importTranslationTxt(selectedFile)
    }

    Connections {
        target: MainWindow
        function onActionRequested(actionId) {
            if (actionId === "open_image")
                openImageDialog.open()
            else if (actionId === "import_trans_txt")
                importTransDialog.open()
        }
    }
}
