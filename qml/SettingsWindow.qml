pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "pages"

ApplicationWindow {
    id: window
    objectName: "settingsWindow"
    width: 1040
    height: 720
    minimumWidth: 880
    minimumHeight: 560
    visible: true
    title: qsTranslate("ConfigPanel", "Settings")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property string currentPage: "interface"
    readonly property string currentPageTitle: NavModel.titleFor(currentPage)

    function selectPage(key) {
        if (window.currentPage === "llm_profile" && key !== "llm_profile")
            SettingsLlm.flush()
        window.currentPage = key
    }

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        // ── Navigation rail ──────────────────────────────────
        Rectangle {
            Layout.preferredWidth: Theme.sidebarWidth
            Layout.fillHeight: true
            color: Theme.bgSidebar

            Behavior on color {
                enabled: Theme.animationEnabled
                ColorAnimation { duration: Theme.motionNormal }
            }

            Rectangle {
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: 1
                color: Theme.border

                Behavior on color {
                    enabled: Theme.animationEnabled
                    ColorAnimation { duration: Theme.motionNormal }
                }
            }

            ColumnLayout {
                anchors.fill: parent
                anchors.rightMargin: 1
                spacing: 0

                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.space10 + Theme.space2

                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.space4
                        anchors.verticalCenter: parent.verticalCenter
                        text: qsTranslate("ConfigPanel", "Settings")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizePageTitle
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }
                }

                ListView {
                    id: navList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: NavModel
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds

                    delegate: Item {
                        id: navDelegate
                        required property string key
                        required property string title
                        required property string kind

                        width: ListView.view.width
                        height: kind === "header"
                                ? Theme.space8
                                : Theme.navItemHeight + Theme.space1

                        Text {
                            visible: navDelegate.kind === "header"
                            x: Theme.space4
                            anchors.verticalCenter: parent.verticalCenter
                            text: navDelegate.title
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            font.weight: Font.DemiBold
                            color: Theme.textMuted
                        }

                        Rectangle {
                            visible: navDelegate.kind === "item"
                            x: Theme.space2
                            y: Theme.spaceHalf
                            width: parent.width - 2 * Theme.space2
                            height: Theme.navItemHeight
                            radius: Theme.radiusMd
                            color: navDelegate.key === window.currentPage
                                   ? Theme.accentSelected
                                   : navMouse.containsMouse ? Theme.bgHover : Theme.withAlpha(Theme.bgHover, 0)

                            Behavior on color {
                                enabled: Theme.animationEnabled
                                ColorAnimation { duration: Theme.motionFast }
                            }

                            Text {
                                anchors.left: parent.left
                                anchors.leftMargin: Theme.space3
                                anchors.right: parent.right
                                anchors.rightMargin: Theme.space3
                                anchors.verticalCenter: parent.verticalCenter
                                text: navDelegate.title
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                font.weight: navDelegate.key === window.currentPage
                                             ? Font.DemiBold : Font.Normal
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                            }

                            MouseArea {
                                id: navMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: window.selectPage(navDelegate.key)
                            }
                        }
                    }
                }
            }
        }

        // ── Page content ─────────────────────────────────────
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: Theme.bgWindow

            Behavior on color {
                enabled: Theme.animationEnabled
                ColorAnimation { duration: Theme.motionNormal }
            }

            ColumnLayout {
                anchors.fill: parent
                spacing: 0

                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: pageTitleText.implicitHeight
                                            + Theme.space6 + Theme.space4

                    Text {
                        id: pageTitleText
                        x: Theme.space6
                        y: Theme.space6
                        text: window.currentPageTitle
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizePageTitle
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }
                }

                ScrollView {
                    id: pageScroll
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentWidth: availableWidth

                    ColumnLayout {
                        width: pageScroll.availableWidth
                        spacing: 0

                        ColumnLayout {
                            Layout.leftMargin: Theme.space6
                            Layout.rightMargin: Theme.space6
                            Layout.bottomMargin: Theme.space6
                            Layout.fillWidth: true
                            spacing: Theme.space4

                            InterfacePage {
                                visible: window.currentPage === "interface"
                            }
                            ProjectPage {
                                visible: window.currentPage === "project"
                            }
                            TypesettingPage {
                                visible: window.currentPage === "typesetting"
                            }
                            AppPage {
                                visible: window.currentPage === "config_mgmt"
                            }
                            WorkbenchPage {
                                visible: window.currentPage === "workbench_temp"
                            }
                            ModelsPage {
                                visible: window.currentPage === "models"
                            }
                            PipelinePage {
                                visible: window.currentPage === "pipeline"
                            }
                            LlmProfilePage {
                                visible: window.currentPage === "llm_profile"
                            }
                            ShortcutsPage {
                                visible: window.currentPage === "shortcuts"
                            }
                            QuickMenusPage {
                                visible: window.currentPage === "quick_menus"
                            }
                        }
                    }
                }
            }
        }
    }
}
