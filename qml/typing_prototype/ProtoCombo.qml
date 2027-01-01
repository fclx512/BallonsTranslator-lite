import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

Item {
    id: root

    property var options: []
    property string displayText: ""
    property string tip: ""
    property bool editable: true
    property int selectedIndex: -1
    property alias popupOpen: popup.opened
    property alias fieldItem: field

    signal submitted(string text)
    signal activated(int index)

    implicitWidth: Theme.space10 * 2
    implicitHeight: Theme.controlHeightSm

    function resetText() {
        field.text = Qt.binding(function() { return root.displayText })
    }

    function commitField() {
        var raw = String(field.text).trim()
        field.text = Qt.binding(function() { return root.displayText })
        if (raw.length > 0)
            root.submitted(raw)
    }

    function openPopup() {
        if (popup.opened)
            popup.close()
        else
            popup.open()
    }

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: root.popupOpen || field.activeFocus
               ? Theme.bgCard
               : root.hovered ? Theme.bgHover : Theme.bgInput
        border.width: root.popupOpen ? 1 : (field.activeFocus ? Theme.focusRingWidth : 0)
        border.color: Theme.accent
    }

    TextField {
        id: field
        visible: root.editable
        anchors.left: parent.left
        anchors.right: arrow.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        leftPadding: Theme.space1
        rightPadding: Theme.space1
        topPadding: 0
        bottomPadding: 0
        verticalAlignment: TextInput.AlignVCenter
        horizontalAlignment: TextInput.AlignHCenter
        background: null
        text: root.displayText
        color: Theme.textPrimary
        selectionColor: Theme.accent
        selectedTextColor: Theme.inverseText
        selectByMouse: true
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        inputMethodHints: Qt.ImhFormattedNumbersOnly
        onEditingFinished: {
            if (root.editable)
                root.commitField()
        }
        Keys.onEscapePressed: function(event) {
            root.resetText()
            field.focus = false
            event.accepted = true
        }
        Keys.onReturnPressed: function(event) {
            root.commitField()
            field.focus = false
            event.accepted = true
        }
    }

    Text {
        id: valueText
        visible: !root.editable
        anchors.left: parent.left
        anchors.leftMargin: Theme.space1
        anchors.right: arrow.left
        anchors.rightMargin: Theme.space1
        anchors.verticalCenter: parent.verticalCenter
        text: root.displayText
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textPrimary
        elide: Text.ElideRight
        maximumLineCount: 1
    }

    Item {
        id: arrow
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: Theme.iconSizeSm + Theme.space2

        Image {
            id: arrowImage
            anchors.centerIn: parent
            width: Theme.iconSizeSm
            height: Theme.iconSizeSm
            source: "../assets/icons/chevron-down.svg"
            sourceSize.width: Theme.iconSizeSm
            sourceSize.height: Theme.iconSizeSm
            visible: false
        }
        MultiEffect {
            anchors.fill: arrowImage
            source: arrowImage
            colorization: 1.0
            colorizationColor: root.enabled ? Theme.iconNormal : Theme.textDisabled
        }
        MouseArea {
            id: arrowMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.openPopup()
        }
    }

    MouseArea {
        visible: !root.editable
        anchors.left: parent.left
        anchors.right: arrow.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.openPopup()
    }

    HoverHandler {
        id: hover
    }

    readonly property bool hovered: hover.hovered

    ToolTip.visible: root.tip.length > 0 && hovered && !root.popupOpen
    ToolTip.text: root.tip
    ToolTip.delay: 450

    Popup {
        id: popup
        objectName: root.objectName + "Popup"
        parent: root
        y: root.height + Theme.spaceHalf
        width: Math.max(root.width, Theme.space10 * 2)
        padding: Theme.space1
        modal: false
        focus: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        implicitHeight: Math.min(
            Math.max(1, root.options.length),
            8
        ) * Theme.space6 + topPadding + bottomPadding

        onOpened: {
            if (root.selectedIndex >= 0)
                optionsList.positionViewAtIndex(root.selectedIndex, ListView.Contain)
        }

        background: Rectangle {
            radius: Theme.radiusSm
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.withAlpha(Theme.border, 0.75)
        }

        contentItem: ListView {
            id: optionsList
            clip: true
            model: root.options
            boundsBehavior: Flickable.StopAtBounds
            delegate: Rectangle {
                id: optionRow
                required property int index
                required property var modelData

                objectName: root.objectName + "Option_" + optionRow.index
                width: ListView.view ? ListView.view.width : 0
                height: Theme.space6
                radius: Theme.radiusSm
                color: optionMouse.containsMouse
                       ? Theme.bgHover
                       : optionRow.index === root.selectedIndex
                         ? Theme.accentSelected : "transparent"

                Text {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: Theme.space2
                    anchors.rightMargin: Theme.space2
                    anchors.verticalCenter: parent.verticalCenter
                    text: String(optionRow.modelData)
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                    maximumLineCount: 1
                }

                MouseArea {
                    id: optionMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        popup.close()
                        root.activated(optionRow.index)
                    }
                }
            }
        }
    }
}
