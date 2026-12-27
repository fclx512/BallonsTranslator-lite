import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0
import Ballons.Prototype 1.0
import Ballons.Shell 1.0

Item {
    id: root

    property string iconSource: ""
    property string tip: ""
    property string adjustLabel: ""
    property real value: 0
    property int decimals: 1
    property real dragScale: 0.1
    property real minimum: -Number.MAX_VALUE
    property real maximum: Number.MAX_VALUE
    property bool wrap360: false
    property string suffix: ""
    property int minimumWidth: Theme.space10 + Theme.space1

    signal valueEdited(real value)

    implicitWidth: Math.max(
        minimumWidth,
        Theme.space4 + Theme.space1 + measure.implicitWidth + Theme.space2
    )
    implicitHeight: Theme.space6
    opacity: enabled ? 1 : 0.4

    property bool editing: false
    property bool dragged: false
    property real startValue: 0
    property real startX: 0

    function roundTo(value, digits) {
        var factor = Math.pow(10, Math.max(0, digits))
        return Math.round(value * factor) / factor
    }

    function formatNumber(v) {
        var n = Number(v)
        if (!isFinite(n))
            n = 0
        return String(root.roundTo(n, root.decimals))
    }

    function clampValue(v) {
        var next = Number(v)
        if (!isFinite(next))
            return root.value
        if (root.wrap360)
            next = ((next % 360) + 360) % 360
        next = Math.max(root.minimum, Math.min(root.maximum, next))
        return root.roundTo(next, root.decimals)
    }

    function beginEditing() {
        field.text = root.formatNumber(root.value)
        root.editing = true
        field.forceActiveFocus()
        field.selectAll()
    }

    function commitField() {
        var parsed = parseFloat(String(field.text).replace(",", "."))
        if (isFinite(parsed))
            root.valueEdited(root.clampValue(parsed))
        root.editing = false
        field.focus = false
    }

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: root.editing ? Theme.bgCard
             : mouse.containsMouse || mouse.pressed ? Theme.bgHover : Theme.bgInput
        border.width: root.editing ? 1 : 0
        border.color: Theme.accent
    }

    Image {
        id: icon
        anchors.left: parent.left
        anchors.leftMargin: Theme.space1
        anchors.verticalCenter: parent.verticalCenter
        width: Theme.iconSize
        height: Theme.iconSize
        source: root.iconSource
        sourceSize.width: Theme.iconSize
        sourceSize.height: Theme.iconSize
        visible: false
    }

    MultiEffect {
        anchors.fill: icon
        source: icon
        colorization: 1.0
        colorizationColor: Theme.iconActive
    }

    Text {
        id: valueText
        visible: !root.editing
        anchors.left: icon.right
        anchors.leftMargin: Theme.space1
        anchors.right: parent.right
        anchors.rightMargin: Theme.space1
        anchors.verticalCenter: parent.verticalCenter
        text: root.formatNumber(root.value) + root.suffix
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textPrimary
        elide: Text.ElideRight
        maximumLineCount: 1
    }

    Text {
        id: measure
        visible: false
        text: root.formatNumber(root.value) + root.suffix
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
    }

    TextField {
        id: field
        visible: root.editing
        anchors.left: icon.right
        anchors.leftMargin: Theme.space1
        anchors.right: parent.right
        anchors.rightMargin: Theme.space1
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        padding: 0
        verticalAlignment: TextInput.AlignVCenter
        background: null
        color: Theme.textPrimary
        selectionColor: Theme.accent
        selectedTextColor: Theme.inverseText
        selectByMouse: true
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        inputMethodHints: Qt.ImhFormattedNumbersOnly
        onEditingFinished: {
            if (root.editing)
                root.commitField()
        }
        Keys.onReturnPressed: function(event) {
            root.commitField()
            event.accepted = true
        }
        Keys.onEnterPressed: function(event) {
            root.commitField()
            event.accepted = true
        }
        Keys.onEscapePressed: function(event) {
            root.editing = false
            field.focus = false
            event.accepted = true
        }
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled && !root.editing
        hoverEnabled: true
        preventStealing: true
        cursorShape: Qt.SizeHorCursor
        onPressed: function(event) {
            root.startValue = Number(root.value)
            root.startX = event.x
            root.dragged = false
        }
        onPositionChanged: function(event) {
            if (!pressed)
                return
            var dx = event.x - root.startX
            if (!root.dragged && Math.abs(dx) < 3)
                return
            if (!root.dragged) {
                root.dragged = true
                Prototype.beginAdjust(root.adjustLabel)
            }
            var next = root.startValue + dx * root.dragScale
            root.valueEdited(root.clampValue(next))
        }
        onReleased: function(event) {
            if (root.dragged) {
                if (Prototype.isAdjusting)
                    Prototype.commitAdjust()
                root.dragged = false
            } else {
                root.beginEditing()
            }
        }
        onCanceled: {
            if (root.dragged && Prototype.isAdjusting)
                Prototype.cancelAdjust()
            root.dragged = false
        }
    }

    ToolTip.visible: root.tip.length > 0 && mouse.containsMouse && !mouse.pressed
        && !root.editing
    ToolTip.text: root.tip
    ToolTip.delay: 450
}
