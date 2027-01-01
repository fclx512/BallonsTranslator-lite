pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import Ballons.Theme 1.0

// Exclusive segmented switch: an input-gray track with a raised selected
// pill. Options may be plain strings or objects
// ``{ text, iconSource, tip, objectName, enabled }``.
Rectangle {
    id: root

    property var options: []
    property int currentIndex: 0
    property bool compact: false
    signal activated(int index)

    function optionText(option) {
        return typeof option === "string" ? option : String(option.text !== undefined ? option.text : "")
    }
    function optionIcon(option) {
        return typeof option === "string" ? "" : String(option.iconSource || "")
    }
    function optionTip(option) {
        return typeof option === "string" ? "" : String(option.tip || "")
    }
    function optionObjectName(option) {
        return typeof option === "string" ? "" : String(option.objectName || "")
    }
    function optionEnabled(option) {
        return typeof option === "string" ? true : option.enabled !== false
    }

    readonly property int segmentHeight: compact ? Theme.controlHeightSm : Theme.controlHeight

    implicitHeight: segmentHeight
    implicitWidth: track.implicitWidth + 4
    radius: Theme.radiusMd
    color: Theme.bgInput
    border.width: 1
    border.color: Theme.cardBorder

    RowLayout {
        id: track
        anchors.fill: parent
        anchors.margins: 2
        spacing: 2

        Repeater {
            model: root.options
            delegate: Rectangle {
                id: segment
                required property var modelData
                required property int index
                readonly property bool selected: root.currentIndex === segment.index
                readonly property bool isEnabled: root.optionEnabled(segment.modelData)
                readonly property string tip: root.optionTip(segment.modelData)
                objectName: root.optionObjectName(segment.modelData)

                Layout.fillWidth: true
                Layout.fillHeight: true
                implicitWidth: contentRow.implicitWidth + Theme.space3 * 2
                radius: Theme.radiusSm
                color: segment.selected ? Theme.bgRaised
                     : segmentMouse.containsMouse ? Theme.withAlpha(Theme.bgCard, 0.55)
                     : "transparent"
                border.width: segment.selected ? 1 : 0
                border.color: segment.selected ? Theme.cardBorder : "transparent"
                opacity: segment.isEnabled ? 1.0 : 0.45

                Behavior on color {
                    enabled: Theme.animationEnabled
                    ColorAnimation { duration: Theme.motionFast }
                }

                RowLayout {
                    id: contentRow
                    anchors.centerIn: parent
                    spacing: Theme.spaceIconText

                    Item {
                        visible: root.optionIcon(segment.modelData).length > 0
                        Layout.preferredWidth: Theme.iconSizeSm
                        Layout.preferredHeight: Theme.iconSizeSm

                        Image {
                            id: segmentIcon
                            anchors.centerIn: parent
                            source: root.optionIcon(segment.modelData)
                            sourceSize.width: Theme.iconSizeSm
                            sourceSize.height: Theme.iconSizeSm
                            visible: false
                        }
                        MultiEffect {
                            anchors.fill: segmentIcon
                            source: segmentIcon
                            colorization: 1.0
                            colorizationColor: segment.selected ? Theme.iconActive : Theme.iconNormal
                        }
                    }

                    Text {
                        text: root.optionText(segment.modelData)
                        font.family: Theme.fontFamily
                        font.pixelSize: root.compact ? Theme.fontSizeSmall : Theme.fontSizeBody
                        font.weight: segment.selected ? Font.DemiBold : Font.Normal
                        color: segment.selected ? Theme.textPrimary : Theme.textSecondary
                    }
                }

                MouseArea {
                    id: segmentMouse
                    anchors.fill: parent
                    enabled: segment.isEnabled
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.activated(segment.index)
                }

                ToolTip.visible: segmentMouse.containsMouse && segment.tip.length > 0
                ToolTip.text: segment.tip
                ToolTip.delay: 450
            }
        }
    }
}
