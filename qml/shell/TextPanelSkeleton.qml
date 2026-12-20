pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components" as Shared
import "components"

// Skeleton for ui/scenetext_manager.py::TextPanel: format frame on top,
// source/translation card list below.  Controls are visual placeholders with
// local QML state; the real FontFormatPanel / TextEditList controllers are
// still in widgets and should be split out next (keep pcfg single-source).
Item {
    id: root

    readonly property int railWidth: Theme.space8 - Theme.space1 // 28px PanelRail
    readonly property int railButton: Theme.controlHeightSm - Theme.spaceHalf // 26px

    // Local skeleton toggles; not yet wired to a selected block's FontFormat.
    property int alignMode: 1
    property bool boldOn: true
    property bool italicOn: false
    property bool underlineOn: false
    property bool strikeOn: false
    property bool verticalOn: false
    property bool tcyOn: false
    property bool romanOn: true
    property bool bubbleOn: false
    property bool showSource: true
    property bool showTranslation: true

    RowLayout {
        anchors.fill: parent
        spacing: 0

        // Panel rail: symbol, convert | annotation, emphasis | transform,
        // bubble, history (same order as TextPanel.__init__).
        Item {
            Layout.preferredWidth: root.railWidth
            Layout.fillHeight: true

            ColumnLayout {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.topMargin: Theme.space1
                spacing: Theme.space1

                IconButton {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: root.railButton
                    Layout.preferredHeight: root.railButton
                    iconSource: Qt.resolvedUrl("assets/rail_symbol.svg")
                    iconSize: Theme.space5
                    checkable: false
                    onClicked: MainWindow.triggerAction("rail_symbol")
                }
                IconButton {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: root.railButton
                    Layout.preferredHeight: root.railButton
                    iconSource: Qt.resolvedUrl("assets/rail_convert.svg")
                    iconSize: Theme.space5
                    checkable: false
                    onClicked: MainWindow.triggerAction("rail_convert")
                }
                Item { Layout.preferredHeight: Theme.space3 }
                IconButton {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: root.railButton
                    Layout.preferredHeight: root.railButton
                    iconSource: Qt.resolvedUrl("assets/rail_annotation.svg")
                    iconSize: Theme.space5
                    checkable: false
                    onClicked: MainWindow.triggerAction("rail_annotation")
                }
                IconButton {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: root.railButton
                    Layout.preferredHeight: root.railButton
                    iconSource: Qt.resolvedUrl("assets/rail_emphasis.svg")
                    iconSize: Theme.space5
                    checkable: false
                    onClicked: MainWindow.triggerAction("rail_emphasis")
                }
                Item { Layout.preferredHeight: Theme.space3 }
                IconButton {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: root.railButton
                    Layout.preferredHeight: root.railButton
                    iconSource: Qt.resolvedUrl("assets/rail_transform.svg")
                    iconSize: Theme.space5
                    checkable: false
                    onClicked: MainWindow.triggerAction("rail_transform")
                }
                IconButton {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: root.railButton
                    Layout.preferredHeight: root.railButton
                    iconSource: Qt.resolvedUrl("assets/rail_bubble.svg")
                    iconSize: Theme.space5
                    checkable: false
                    onClicked: MainWindow.triggerAction("rail_bubble")
                }
                IconButton {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: root.railButton
                    Layout.preferredHeight: root.railButton
                    iconSource: Qt.resolvedUrl("assets/rail_history.svg")
                    iconSize: Theme.space5
                    checkable: false
                    onClicked: MainWindow.triggerAction("rail_history")
                }
                Item { Layout.fillHeight: true }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: Theme.space1
            Layout.bottomMargin: Theme.space1
            Layout.leftMargin: Theme.space1
            Layout.rightMargin: Theme.space1
            spacing: Theme.space2

            // ── Format frame (FontFormatPanel skeleton) ──────────
            Rectangle {
                id: formatFrame
                Layout.fillWidth: true
                Layout.preferredHeight: formatColumn.implicitHeight + 2 * Theme.space1
                implicitHeight: formatColumn.implicitHeight + 2 * Theme.space1
                color: Theme.bgCard
                radius: Theme.radiusMd
                border.width: 1
                border.color: Theme.border

                ColumnLayout {
                    id: formatColumn
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: Theme.space1
                    spacing: Theme.space2

                    // Row 1: color | family | style
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Rectangle {
                            Layout.preferredWidth: Theme.space6
                            Layout.preferredHeight: Theme.space6
                            radius: Theme.radiusSm
                            color: Theme.accent
                            border.width: 1
                            border.color: Theme.border
                        }

                        Rectangle {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space6
                            radius: Theme.radiusSm
                            color: "transparent"
                            border.width: 1
                            border.color: Theme.border

                            Text {
                                anchors.centerIn: parent
                                text: "…"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: Theme.textPrimary
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: MainWindow.triggerAction("colors_and_speakers")
                            }
                        }

                        Shared.AppComboBox {
                            Layout.fillWidth: true
                            Layout.minimumWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
                            model: [Theme.fontFamily]
                            currentIndex: 0
                        }
                        Shared.AppComboBox {
                            Layout.fillWidth: true
                            Layout.minimumWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
                            model: ["Regular", "Bold", "Italic"]
                            currentIndex: 0
                        }
                    }

                    // Row 2: align | B I U S | vertical / tcy / roman
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.spaceHalf

                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_alignl.svg")
                            iconSize: Theme.iconSize
                            checked: root.alignMode === 0
                            onClicked: root.alignMode = 0
                        }
                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_alignc.svg")
                            iconSize: Theme.iconSize
                            checked: root.alignMode === 1
                            onClicked: root.alignMode = 1
                        }
                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_alignr.svg")
                            iconSize: Theme.iconSize
                            checked: root.alignMode === 2
                            onClicked: root.alignMode = 2
                        }
                        Rectangle {
                            Layout.preferredWidth: 1
                            Layout.preferredHeight: Theme.iconSize
                            color: Theme.border
                        }
                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_bold.svg")
                            iconSize: Theme.iconSize
                            checked: root.boldOn
                            onClicked: root.boldOn = !root.boldOn
                        }
                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_italic.svg")
                            iconSize: Theme.iconSize
                            checked: root.italicOn
                            onClicked: root.italicOn = !root.italicOn
                        }
                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_underline.svg")
                            iconSize: Theme.iconSize
                            checked: root.underlineOn
                            onClicked: root.underlineOn = !root.underlineOn
                        }
                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_strikeout.svg")
                            iconSize: Theme.iconSize
                            checked: root.strikeOn
                            onClicked: root.strikeOn = !root.strikeOn
                        }
                        Rectangle {
                            Layout.preferredWidth: 1
                            Layout.preferredHeight: Theme.iconSize
                            color: Theme.border
                        }
                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_vertical.svg")
                            iconSize: Theme.iconSize
                            checked: root.verticalOn
                            onClicked: root.verticalOn = !root.verticalOn
                        }
                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_tate_chu_yoko.svg")
                            iconSize: Theme.iconSize
                            checked: root.tcyOn
                            onClicked: root.tcyOn = !root.tcyOn
                        }
                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_roman_alignment.svg")
                            iconSize: Theme.iconSize
                            checked: root.romanOn
                            onClicked: root.romanOn = !root.romanOn
                        }
                        Item { Layout.fillWidth: true }
                    }

                    // Row 3: font size / line spacing / letter spacing
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Shared.AppComboBox {
                            Layout.fillWidth: true
                            Layout.minimumWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
                            model: ["24", "32", "36", "48"]
                            currentIndex: 2
                        }
                        Shared.AppComboBox {
                            Layout.fillWidth: true
                            Layout.minimumWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
                            model: ["0.8", "1.0", "1.2", "1.5"]
                            currentIndex: 2
                        }
                        Shared.AppComboBox {
                            Layout.fillWidth: true
                            Layout.minimumWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
                            model: ["0.8", "1.0", "1.15", "1.3"]
                            currentIndex: 2
                        }
                    }

                    // Row 4: line-spacing type + bubble constraint
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Text {
                            text: qsTranslate("FontFormatPanel", "Line Spacing Type")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textPrimary
                        }
                        Shared.AppComboBox {
                            Layout.preferredWidth: Theme.space10 * 3
                            Layout.preferredHeight: Theme.controlHeightSm
                            model: [
                                qsTranslate("FontFormatPanel", "Proportional"),
                                qsTranslate("FontFormatPanel", "Distance")
                            ]
                            currentIndex: 0
                        }
                        Item { Layout.fillWidth: true }
                        IconButton {
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_bubble_shape.svg")
                            iconSize: Theme.iconSize
                            checked: root.bubbleOn
                            onClicked: root.bubbleOn = !root.bubbleOn
                        }
                    }
                }
            }

            // Appearance summary row (canvas overlays live in legacy for now)
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("FontFormatPanel", "Text Effects")
                    variant: "secondary"
                    onClicked: MainWindow.triggerAction("text_effects")
                }
                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("FontFormatPanel", "Text Transform")
                    variant: "secondary"
                    onClicked: MainWindow.triggerAction("text_transform")
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            // ── Text edit frame (TextEditList skeleton) ─────────
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: Theme.bgCard
                radius: Theme.radiusMd
                border.width: 1
                border.color: Theme.border

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Theme.space1
                    spacing: Theme.space1

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 0

                        Item {
                            Layout.fillWidth: true
                            Layout.preferredHeight: Theme.controlHeightSm - Theme.spaceHalf

                            Rectangle {
                                anchors.fill: parent
                                color: root.showSource ? Theme.accent : "transparent"
                                radius: Theme.radiusSm
                            }
                            Text {
                                anchors.centerIn: parent
                                text: qsTranslate("TextPanel", "Source")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: root.showSource ? Theme.inverseText : Theme.textPrimary
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.showSource = !root.showSource
                            }
                        }
                        Item {
                            Layout.fillWidth: true
                            Layout.preferredHeight: Theme.controlHeightSm - Theme.spaceHalf

                            Rectangle {
                                anchors.fill: parent
                                color: root.showTranslation ? Theme.accent : "transparent"
                                radius: Theme.radiusSm
                            }
                            Text {
                                anchors.centerIn: parent
                                text: qsTranslate("TextPanel", "Translation")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: root.showTranslation ? Theme.inverseText : Theme.textPrimary
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.showTranslation = !root.showTranslation
                            }
                        }
                    }

                    ListView {
                        id: blockListView
                        objectName: "blockListView"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        model: Blocks
                        spacing: Theme.space1

                        delegate: Rectangle {
                            id: blockCard
                            required property int index
                            required property int blockId
                            required property int order
                            required property string sourceText
                            required property string translationText
                            required property bool selected

                            width: blockListView.width
                            height: cardColumn.implicitHeight + Theme.space2
                            radius: Theme.radiusMd
                            color: blockCard.selected ? Theme.accentSelected
                                                      : (cardMouse.containsMouse ? Theme.bgHover : Theme.bgCard)
                            border.width: 1
                            border.color: blockCard.selected ? Theme.accent : Theme.border

                            Behavior on color {
                                enabled: Theme.animationEnabled
                                ColorAnimation { duration: Theme.motionFast }
                            }

                            Rectangle {
                                visible: blockCard.selected
                                x: 1
                                anchors.top: parent.top
                                anchors.bottom: parent.bottom
                                anchors.topMargin: Theme.radiusSm
                                anchors.bottomMargin: Theme.radiusSm
                                width: 2
                                radius: 1
                                color: Theme.accent
                            }

                            ColumnLayout {
                                id: cardColumn
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.leftMargin: Theme.space2
                                anchors.rightMargin: Theme.space2
                                anchors.topMargin: Theme.space1
                                spacing: Theme.space1

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.space1

                                    Text {
                                        text: String(blockCard.order)
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        font.weight: Font.DemiBold
                                        color: Theme.textSecondary
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        visible: root.showSource
                                        text: blockCard.sourceText
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: Theme.textSecondary
                                        elide: Text.ElideRight
                                        maximumLineCount: 1
                                    }
                                }

                                Text {
                                    Layout.fillWidth: true
                                    visible: root.showTranslation
                                    text: blockCard.translationText
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeBody
                                    color: Theme.textPrimary
                                    wrapMode: Text.Wrap
                                    maximumLineCount: 3
                                    elide: Text.ElideRight
                                }
                            }

                            MouseArea {
                                id: cardMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: MainWindow.clickBlock(blockCard.blockId, false)
                            }
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        visible: blockListView.count === 0
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        text: qsTranslate("MainWindow", "No text blocks on current page")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textMuted
                        wrapMode: Text.Wrap
                    }
                }
            }
        }
    }
}
