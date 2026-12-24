pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

ComboBox {
    id: control

    implicitWidth: Theme.comboWidthMedium
    implicitHeight: Theme.controlHeight
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody
    hoverEnabled: true
    property string tip: ""
    // Optional per-item metadata (same index space as model; flat models keep
    // working unchanged): tooltip text and separator line boundaries.
    property var itemTooltips: []
    property var separatorIndexes: []
    property int textLeftPadding: Theme.space3
    property int textRightPadding: Theme.space3
    property int indicatorSize: Theme.iconSize
    property int indicatorRightMargin: Theme.space3

    ToolTip.visible: control.tip.length > 0 && control.hovered
    ToolTip.text: control.tip
    ToolTip.delay: 400

    background: Rectangle {
        radius: Theme.radiusMd
        color: control.popup.visible ? Theme.bgCard
             : control.hovered ? Theme.bgHover
             : Theme.bgInput
        border.width: 1
        border.color: control.activeFocus || control.popup.visible
                      ? Theme.accent
                      : Theme.border
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
        Behavior on border.color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    contentItem: Text {
        leftPadding: control.textLeftPadding
        rightPadding: control.indicator.width + control.textRightPadding
        text: control.displayText
        font: control.font
        color: control.enabled ? Theme.textPrimary : Theme.textDisabled
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    indicator: Item {
        x: control.width - width - control.indicatorRightMargin
        y: (control.height - height) / 2
        width: control.indicatorSize
        height: control.indicatorSize

        Image {
            id: arrowImage
            anchors.centerIn: parent
            source: "../assets/icons/chevron-down.svg"
            sourceSize.width: Theme.iconSizeSm
            sourceSize.height: Theme.iconSizeSm
            visible: false
        }
        MultiEffect {
            anchors.fill: arrowImage
            source: arrowImage
            colorization: 1.0
            colorizationColor: control.enabled ? Theme.iconNormal : Theme.textDisabled
        }
    }

    delegate: ItemDelegate {
        id: delegateItem
        required property int index
        required property var modelData

        readonly property bool showSeparator: control.separatorIndexes.indexOf(index) >= 0
        readonly property string itemTip: {
            var tips = control.itemTooltips || []
            return delegateItem.index < tips.length
                    ? String(tips[delegateItem.index] || "") : ""
        }

        width: control.popup.availableWidth
        height: Theme.controlHeight + (showSeparator ? Theme.space2 : 0)
        highlighted: control.highlightedIndex === index
        hoverEnabled: true

        contentItem: Text {
            leftPadding: Theme.space3
            rightPadding: Theme.space3
            topPadding: delegateItem.showSeparator ? Theme.space2 : 0
            text: delegateItem.modelData
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: Theme.radiusSm
            color: delegateItem.highlighted ? Theme.bgHover : "transparent"
            Rectangle {
                visible: delegateItem.showSeparator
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
            id: itemHover
        }
        ToolTip {
            visible: itemHover.hovered && delegateItem.itemTip.length > 0
            delay: 300
            padding: Theme.space3
            text: delegateItem.itemTip

            contentItem: Text {
                width: Math.min(implicitWidth, Theme.comboWidthMedium)
                text: delegateItem.itemTip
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
            control.popup.close()
            control.activated(delegateItem.index)
        }
    }

    popup: Popup {
        y: control.height + Theme.space1
        width: control.width
        implicitHeight: Math.min(Math.max(control.count, 1), 10) * Theme.controlHeight
                        + (control.separatorIndexes ? control.separatorIndexes.length : 0)
                          * Theme.space2
                        + topPadding + bottomPadding
        padding: Theme.space1

        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusMd
        }
        contentItem: ListView {
            clip: true
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds
            spacing: 0
        }
    }
}
