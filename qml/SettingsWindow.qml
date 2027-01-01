pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "pages"

ApplicationWindow {
    id: window

    onClosing: function(close) {
        Settings.flushPendingConfigSave()
    }
    objectName: "settingsWindow"
    width: 1040
    height: 720
    minimumWidth: 880
    minimumHeight: 560
    visible: true
    title: qsTranslate("ConfigPanel", "Settings")
    color: Theme.bgRecessed
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property string currentPage: "interface"
    readonly property string currentPageTitle: NavModel.titleFor(currentPage)

    function selectPage(key) {
        if (window.currentPage === "llm_profile" && key !== "llm_profile")
            SettingsLlm.flush()
        window.currentPage = key
    }

    function applyRequestedTarget() {
        const target = Settings.settingsTargetPage
        if (!target)
            return
        window.selectPage(target)
        if (target === "pipeline" && Settings.settingsPipelineTab >= 0)
            pipelinePage.selectTab(Settings.settingsPipelineTab)
        Settings.clearSettingsTarget()
    }

    Component.onCompleted: window.applyRequestedTarget()

    Connections {
        target: Settings
        function onSettingsTargetChanged() {
            window.applyRequestedTarget()
        }
    }

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    Shortcut {
        sequence: "Escape"
        onActivated: window.close()
    }

    RowLayout {
        anchors.fill: parent
        spacing: Theme.space1

        // ── Navigation rail ──────────────────────────────────
        // Legacy ConfigNavRail is 180px wide, body inset 8px, group title
        // 30px, items 32px (+4px gap) with 16px between groups.
        Rectangle {
            Layout.preferredWidth: 180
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

            ListView {
                id: navList
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                anchors.topMargin: Theme.space2
                model: NavModel
                clip: true
                boundsBehavior: Flickable.StopAtBounds

                delegate: Item {
                    id: navDelegate
                    required property int index
                    required property string key
                    required property string title
                    required property string kind

                    width: ListView.view.width
                    height: kind === "header"
                            ? (index === 0 ? 34 : 54)
                            : 36

                    Text {
                        visible: navDelegate.kind === "header"
                        x: Theme.space6
                        y: navDelegate.index === 0 ? Theme.space2 : Theme.space2 + 20
                        width: parent.width - 2 * Theme.space6
                        text: navDelegate.title
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        font.weight: Font.DemiBold
                        color: Theme.textMuted
                    }

                    Rectangle {
                        visible: navDelegate.kind === "item"
                        x: Theme.space4
                        width: parent.width - 2 * Theme.space4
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
                            anchors.leftMargin: Theme.space2
                            anchors.right: parent.right
                            anchors.rightMargin: Theme.space2
                            anchors.verticalCenter: parent.verticalCenter
                            text: navDelegate.title
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            font.weight: navDelegate.key === window.currentPage
                                         ? Font.Bold : Font.Normal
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

        // ── Page content ─────────────────────────────────────
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: Theme.bgRecessed

            Behavior on color {
                enabled: Theme.animationEnabled
                ColorAnimation { duration: Theme.motionNormal }
            }

            // Sticky page header: the title stays visible while the page scrolls.
            Item {
                id: pageHeader
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                height: Theme.space6 + 47

                Text {
                    id: pageTitleText
                    x: Theme.space6 + 4
                    y: Theme.space6 + 6
                    text: window.currentPageTitle
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizePageTitle
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                }
            }

            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: pageHeader.bottom
                height: 1
                color: Theme.cardBorder
            }

            ScrollView {
                id: pageScroll
                objectName: "pageScroll"
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: pageHeader.bottom
                anchors.bottom: parent.bottom
                clip: true
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                ScrollBar.vertical: ScrollBar {
                    id: pageScrollBar
                    policy: ScrollBar.AsNeeded
                    width: 8
                    height: pageScroll.availableHeight
                    x: pageScroll.width - width
                    y: 0
                    z: 2
                    padding: 0

                    contentItem: Rectangle {
                        implicitWidth: 8
                        radius: Theme.radiusSm
                        color: Theme.isDark ? "#ffffff" : "#000000"
                    }
                    background: Rectangle { color: "transparent" }
                }

                ColumnLayout {
                    width: pageScroll.width - 8
                    spacing: 0

                    ColumnLayout {
                        Layout.topMargin: Theme.space4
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
                                id: pipelinePage
                                visible: window.currentPage === "pipeline"
                            }
                            LlmProfilePage {
                                visible: window.currentPage === "llm_profile"
                            }
                            ShortcutsPage {
                                visible: window.currentPage === "shortcuts"
                            }
                        }
                    }
                }
        }
    }
}
