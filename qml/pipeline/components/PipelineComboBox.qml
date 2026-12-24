pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

// Compact model-backed selector used throughout the run dialog. Models expose
// name / value / missing / tooltip roles (ChoiceListModel).
ComboBox {
    id: control

    property bool currentMissing: false
    property string currentTooltip: ""

    textRole: "name"
    implicitWidth: Theme.comboWidthShort
    implicitHeight: Theme.controlHeightSm + 2
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeSmall
    hoverEnabled: true

    background: Rectangle {
        radius: Theme.radiusMd
        color: control.popup.visible ? Theme.bgCard
             : control.hovered && control.enabled ? Theme.bgHover
             : Theme.bgInput
        border.width: 1
        border.color: control.activeFocus || control.popup.visible
                      ? Theme.accent
                      : Theme.border
        opacity: control.enabled ? 1.0 : 0.65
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
        leftPadding: Theme.space2
        rightPadding: control.indicator.width + Theme.space2
        text: control.displayText
        font: control.font
        color: !control.enabled
               ? Theme.textDisabled
               : control.currentMissing ? Theme.warning : Theme.textPrimary
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    indicator: GlyphIcon {
        x: control.width - width - Theme.space2
        y: (control.height - height) / 2
        iconName: "chevron-down"
        iconSize: Theme.iconSizeSm
        iconColor: control.enabled ? Theme.iconNormal : Theme.textDisabled
    }

    delegate: ItemDelegate {
        id: delegateItem
        required property int index
        required property string name
        required property bool missing
        required property string tooltip
        required property bool separatorBefore

        width: control.popup.availableWidth
        height: Theme.controlHeightSm + (separatorBefore ? Theme.space2 : 0)
        highlighted: control.highlightedIndex === delegateItem.index

        contentItem: Text {
            leftPadding: Theme.space3
            rightPadding: Theme.space3
            topPadding: delegateItem.separatorBefore ? Theme.space2 : 0
            text: delegateItem.name
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: delegateItem.missing ? Theme.warning : Theme.textPrimary
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }

        background: Rectangle {
            radius: Theme.radiusSm
            color: delegateItem.highlighted ? Theme.bgHover : "transparent"
            Rectangle {
                visible: delegateItem.separatorBefore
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
            visible: itemHover.hovered && delegateItem.tooltip.length > 0
            delay: 300
            padding: Theme.space3
            text: delegateItem.tooltip

            contentItem: Text {
                width: Math.min(implicitWidth, Theme.comboWidthMedium)
                text: delegateItem.tooltip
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
            control.currentIndex = delegateItem.index
            control.activated(delegateItem.index)
            control.popup.close()
        }
    }

    popup: Popup {
        y: control.height + Theme.space1
        width: control.width
        implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
        padding: Theme.space1

        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusMd
        }
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds
            spacing: 0
        }
    }
}
