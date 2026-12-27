pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0
import Ballons.Shell 1.0

// Bottom-bar module selector (ModuleSelectionWidget equivalent): icon + label
// with a dropdown menu.  Menu choices are placeholder module names for the POC
// (real module enumeration stays in the legacy module manager).
Item {
    id: root

    property string kind: "textdetector"
    property string fallbackLabel: ""
    property string iconSource: ""
    property string currentValue: ""
    property string tip: ""
    property int optionsRevision: 0

    readonly property var optionRows: {
        root.currentValue
        root.optionsRevision
        return MainWindow.moduleOptionRows(root.kind)
    }
    readonly property var languageMenu: {
        root.currentValue
        root.optionsRevision
        return root.kind === "translator" ? MainWindow.translatorLanguageMenu() : ({})
    }
    readonly property var modelMenu: {
        root.currentValue
        root.optionsRevision
        return root.kind === "translator" ? MainWindow.translatorModelMenu() : ({})
    }

    readonly property int _iconPx: Theme.iconSize + Theme.spaceHalf

    implicitWidth: moduleRow.implicitWidth + 2 * Theme.space2 + Theme.space5
    implicitHeight: Theme.space8

    Connections {
        target: MainWindow
        function onModulesChanged() {
            root.optionsRevision += 1
        }
    }

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: (moduleMenu.opened || hoverArea.containsMouse) ? Theme.accentSelected : Theme.withAlpha(Theme.accentSelected, 0)
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    Row {
        id: moduleRow
        anchors.verticalCenter: parent.verticalCenter
        x: Theme.space2
        spacing: Theme.space1

        Item {
            width: root._iconPx
            height: root._iconPx

            Image {
                id: moduleIcon
                anchors.fill: parent
                source: root.iconSource
                sourceSize.width: root._iconPx
                sourceSize.height: root._iconPx
                fillMode: Image.PreserveAspectFit
                visible: false
            }
            MultiEffect {
                anchors.fill: moduleIcon
                source: moduleIcon
                colorization: 1.0
                colorizationColor: Theme.iconActive
            }
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: root.currentValue.length > 0 ? root.currentValue : root.fallbackLabel
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            elide: Text.ElideRight
            maximumLineCount: 1
        }
        Item {
            width: Theme.iconSize
            height: Theme.iconSize
            anchors.verticalCenter: parent.verticalCenter

            Image {
                id: chevronImage
                anchors.centerIn: parent
                source: "../../assets/icons/chevron-down.svg"
                sourceSize.width: Theme.iconSizeSm
                sourceSize.height: Theme.iconSizeSm
                visible: false
            }
            MultiEffect {
                anchors.fill: chevronImage
                source: chevronImage
                colorization: 1.0
                colorizationColor: Theme.iconNormal
            }
        }
    }

    Item {
        id: configButton
        objectName: "moduleConfigButton"
        anchors.right: parent.right
        anchors.rightMargin: Theme.space1
        anchors.verticalCenter: parent.verticalCenter
        width: Theme.space6
        height: Theme.space6
        visible: hoverArea.containsMouse || moduleMenu.opened
        z: 2

        Rectangle {
            anchors.fill: parent
            radius: Theme.radiusSm
            color: configMouse.containsMouse ? Theme.bgHover : "transparent"
        }
        Image {
            id: configIcon
            anchors.centerIn: parent
            width: Theme.iconSizeSm
            height: Theme.iconSizeSm
            source: "../assets/leftbar_config.svg"
            sourceSize.width: Theme.iconSizeSm
            sourceSize.height: Theme.iconSizeSm
            visible: false
        }
        MultiEffect {
            anchors.fill: configIcon
            source: configIcon
            colorization: 1.0
            colorizationColor: configMouse.containsMouse
                               ? Theme.iconActive : Theme.iconNormal
        }
        MouseArea {
            id: configMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: MainWindow.openModuleSettings(root.kind)
        }
        ToolTip.visible: configMouse.containsMouse
        ToolTip.delay: 500
        ToolTip.text: qsTranslate("ConfigPanel", "Settings")
    }

    MouseArea {
        id: hoverArea
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            moduleMenu.x = 0
            moduleMenu.y = root.height
            moduleMenu.open()
        }
    }

    ToolTip {
        id: tipPopup
        visible: root.tip.length > 0 && hoverArea.containsMouse && !moduleMenu.opened
        delay: 500
        text: root.tip
        contentItem: Text {
            text: tipPopup.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
        }
        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusSm
        }
    }

    Menu {
        id: moduleMenu
        width: Math.max(root.width, Theme.comboWidthMedium)
        padding: Theme.space1
        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusMd
        }

        Repeater {
            model: root.optionRows

            ItemDelegate {
                id: optionDelegate
                required property var modelData

                readonly property string optionName: optionDelegate.modelData
                                                   ? String(optionDelegate.modelData.name || "")
                                                   : ""
                readonly property string optionTip: optionDelegate.modelData
                                                  ? String(optionDelegate.modelData.tooltip || "")
                                                  : ""
                readonly property bool showSeparator: optionDelegate.modelData
                                                      ? Boolean(optionDelegate.modelData.separatorBefore)
                                                      : false
                readonly property bool optionChecked: optionDelegate.modelData
                                                      ? Boolean(optionDelegate.modelData.checked)
                                                      : false

                width: moduleMenu.availableWidth
                implicitHeight: Theme.controlHeightSm + (showSeparator ? Theme.space2 : 0)
                padding: 0
                hoverEnabled: true

                contentItem: Item {
                    Image {
                        id: optionCheck
                        visible: optionDelegate.optionChecked
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.space1
                        anchors.verticalCenter: parent.verticalCenter
                        width: Theme.iconSizeSm - Theme.spaceHalf
                        height: width
                        source: "../../assets/icons/checkbox_checked.svg"
                        sourceSize.width: width
                        sourceSize.height: width
                    }
                    Text {
                        anchors.left: optionCheck.visible ? optionCheck.right : parent.left
                        anchors.leftMargin: optionDelegate.optionChecked
                                        ? Theme.space1 : Theme.space2
                        anchors.right: parent.right
                        anchors.rightMargin: Theme.space2
                        anchors.top: parent.top
                        anchors.topMargin: optionDelegate.showSeparator
                                        ? Theme.space2 : 0
                        anchors.bottom: parent.bottom
                        text: optionDelegate.optionName
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeBody
                        font.weight: optionDelegate.optionChecked
                                     ? Font.DemiBold : Font.Normal
                        color: optionDelegate.optionChecked
                               ? Theme.accent : Theme.textPrimary
                        verticalAlignment: Text.AlignVCenter
                        elide: Text.ElideRight
                    }
                }
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: optionDelegate.highlighted ? Theme.bgHover : "transparent"
                    Rectangle {
                        visible: optionDelegate.showSeparator
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.leftMargin: Theme.space2
                        anchors.rightMargin: Theme.space2
                        height: 1
                        color: Theme.border
                    }
                }
                HoverHandler {
                    id: optionHover
                }
                ToolTip {
                    visible: optionHover.hovered && optionDelegate.optionTip.length > 0
                    delay: 300
                    padding: Theme.space3
                    text: optionDelegate.optionTip

                    contentItem: Text {
                        width: Math.min(implicitWidth, Theme.comboWidthMedium)
                        text: optionDelegate.optionTip
                        wrapMode: Text.Wrap
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                    }
                    background: Rectangle {
                        color: Theme.bgCard
                        border.width: 1
                        border.color: Theme.border
                        radius: Theme.radiusMd
                    }
                }
                onClicked: {
                    MainWindow.setModuleChoice(root.kind, optionDelegate.optionName)
                    moduleMenu.close()
                }
            }
        }

        Menu {
            id: sourceLanguageMenu
            objectName: "sourceLanguageMenu"
            visible: root.kind === "translator"
                     && (root.languageMenu.sourceOptions || []).length > 0
            title: qsTranslate("GlobalSearchWidget", "Source")
                   + " - " + String(root.languageMenu.source || "")

            Repeater {
                model: root.languageMenu.sourceOptions || []
                delegate: ItemDelegate {
                    id: srcOpt
                    required property string modelData
                    width: sourceLanguageMenu.availableWidth
                    implicitHeight: Theme.controlHeightSm
                    padding: 0
                    hoverEnabled: true
                    contentItem: Item {
                        Image {
                            visible: String(root.languageMenu.source || "")
                                     === srcOpt.modelData
                            anchors.left: parent.left
                            anchors.leftMargin: Theme.space1
                            anchors.verticalCenter: parent.verticalCenter
                            width: Theme.iconSizeSm - Theme.spaceHalf
                            height: width
                            source: "../../assets/icons/checkbox_checked.svg"
                            sourceSize.width: width
                            sourceSize.height: width
                        }
                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: Theme.space2 + Theme.space4
                            anchors.right: parent.right
                            anchors.rightMargin: Theme.space2
                            anchors.verticalCenter: parent.verticalCenter
                            text: srcOpt.modelData
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                        }
                    }
                    background: Rectangle {
                        radius: Theme.radiusSm
                        color: srcOpt.highlighted ? Theme.bgHover : "transparent"
                    }
                    onClicked: {
                        MainWindow.setTranslateLanguage("source", srcOpt.modelData)
                        moduleMenu.close()
                    }
                }
            }
        }

        Menu {
            id: targetLanguageMenu
            objectName: "targetLanguageMenu"
            visible: root.kind === "translator"
                     && (root.languageMenu.targetOptions || []).length > 0
            title: qsTranslate("GlobalSearchWidget", "Translation")
                   + " - " + String(root.languageMenu.target || "")

            Repeater {
                model: root.languageMenu.targetOptions || []
                delegate: ItemDelegate {
                    id: tgtOpt
                    required property string modelData
                    width: targetLanguageMenu.availableWidth
                    implicitHeight: Theme.controlHeightSm
                    padding: 0
                    hoverEnabled: true
                    contentItem: Item {
                        Image {
                            visible: String(root.languageMenu.target || "")
                                     === tgtOpt.modelData
                            anchors.left: parent.left
                            anchors.leftMargin: Theme.space1
                            anchors.verticalCenter: parent.verticalCenter
                            width: Theme.iconSizeSm - Theme.spaceHalf
                            height: width
                            source: "../../assets/icons/checkbox_checked.svg"
                            sourceSize.width: width
                            sourceSize.height: width
                        }
                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: Theme.space2 + Theme.space4
                            anchors.right: parent.right
                            anchors.rightMargin: Theme.space2
                            anchors.verticalCenter: parent.verticalCenter
                            text: tgtOpt.modelData
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                        }
                    }
                    background: Rectangle {
                        radius: Theme.radiusSm
                        color: tgtOpt.highlighted ? Theme.bgHover : "transparent"
                    }
                    onClicked: {
                        MainWindow.setTranslateLanguage("target", tgtOpt.modelData)
                        moduleMenu.close()
                    }
                }
            }
        }

        Menu {
            id: modelMenu
            objectName: "translatorModelMenu"
            visible: root.kind === "translator"
                     && (root.modelMenu.options || []).length > 0
            title: qsTranslate("ModuleSelectionWidget", "Model")

            Repeater {
                model: root.modelMenu.options || []
                delegate: ItemDelegate {
                    id: modelOpt
                    required property string modelData
                    width: modelMenu.availableWidth
                    implicitHeight: Theme.controlHeightSm
                    padding: 0
                    hoverEnabled: true
                    contentItem: Item {
                        Image {
                            visible: String(root.modelMenu.current || "")
                                     === modelOpt.modelData
                            anchors.left: parent.left
                            anchors.leftMargin: Theme.space1
                            anchors.verticalCenter: parent.verticalCenter
                            width: Theme.iconSizeSm - Theme.spaceHalf
                            height: width
                            source: "../../assets/icons/checkbox_checked.svg"
                            sourceSize.width: width
                            sourceSize.height: width
                        }
                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: Theme.space2 + Theme.space4
                            anchors.right: parent.right
                            anchors.rightMargin: Theme.space2
                            anchors.verticalCenter: parent.verticalCenter
                            text: modelOpt.modelData
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                        }
                    }
                    background: Rectangle {
                        radius: Theme.radiusSm
                        color: modelOpt.highlighted ? Theme.bgHover : "transparent"
                    }
                    onClicked: {
                        MainWindow.setTranslatorModel(modelOpt.modelData)
                        moduleMenu.close()
                    }
                }
            }
        }
    }
}
