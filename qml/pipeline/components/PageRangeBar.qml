pragma ComponentBehavior: Bound
import QtQuick
import Ballons.Theme 1.0
import Ballons.Pipeline 1.0

// Page progress track: finished-page segments, draggable closed range handles
// and a hover readout (page name above, page number below).
Item {
    id: root

    implicitHeight: Theme.space10

    readonly property int trackLeft: handleDiameter / 2 + Theme.spaceHalf
    readonly property int trackTop: Theme.space4
    readonly property int trackHeight: Theme.space1
    readonly property int handleDiameter: Theme.iconSize
    readonly property int handleInner: Theme.space2
    readonly property real usableWidth: Math.max(1, width - trackLeft * 2)

    property string activeHandle: ""
    property int hoverIndex: -1
    readonly property string hoverName: (hoverIndex >= 0 && Pipeline.pageCount > 0)
                                        ? Pipeline.pageNameAt(hoverIndex) : ""

    function pageX(pageNumber) {
        var count = Pipeline.pageCount
        if (count <= 1)
            return trackLeft + usableWidth / 2
        return trackLeft + (pageNumber - 1) * usableWidth / (count - 1)
    }

    function pageAtX(x) {
        var count = Pipeline.pageCount
        if (count <= 0)
            return 1
        if (count === 1)
            return 1
        var ratio = (x - trackLeft) / usableWidth
        var index = Math.round(ratio * (count - 1))
        index = Math.max(0, Math.min(count - 1, index))
        return index + 1
    }

    function updateHover(x) {
        if (Pipeline.pageCount <= 0) {
            hoverIndex = -1
            return
        }
        hoverIndex = pageAtX(x) - 1
    }

    function dragTo(x) {
        if (Pipeline.pageCount <= 0)
            return
        var pageNumber = pageAtX(x)
        var start = Pipeline.startPage
        var end = Pipeline.endPage
        if (activeHandle === "overlap") {
            if (pageNumber < start)
                activeHandle = "start"
            else if (pageNumber > end)
                activeHandle = "end"
            else {
                hoverIndex = pageNumber - 1
                return
            }
        }
        if (activeHandle === "start") {
            start = Math.min(pageNumber, end)
        } else if (activeHandle === "end") {
            end = Math.max(pageNumber, start)
        }
        Pipeline.setRange(start, end)
        hoverIndex = pageNumber - 1
    }

    Rectangle {
        id: baseTrack
        x: root.trackLeft
        y: root.trackTop
        width: root.usableWidth
        height: root.trackHeight
        radius: root.trackHeight / 2
        color: Theme.textMuted
        opacity: 0.4
    }

    Rectangle {
        id: selection
        y: root.trackTop
        height: root.trackHeight
        radius: root.trackHeight / 2
        color: Theme.accent
        opacity: 0.16
        x: root.pageX(Pipeline.startPage)
        width: Math.max(0, root.pageX(Pipeline.endPage) - root.pageX(Pipeline.startPage))
        visible: Pipeline.pageCount > 0
    }

    Repeater {
        model: Pipeline.pages
        delegate: Rectangle {
            id: segment
            required property int index
            required property bool finished
            y: root.trackTop
            height: root.trackHeight
            width: Math.max(1, root.usableWidth / Math.max(1, Pipeline.pageCount))
            x: root.trackLeft + segment.index * width
            visible: segment.finished
            color: Theme.accent
        }
    }

    Rectangle {
        id: hoverLine
        visible: root.hoverIndex >= 0
        x: root.hoverIndex >= 0 ? root.pageX(root.hoverIndex + 1) : 0
        y: Theme.space1
        width: 1
        height: Theme.space10 - Theme.space2
        color: Theme.accent
        opacity: 0.75
    }

    Text {
        id: hoverNameText
        visible: root.hoverIndex >= 0 && root.hoverName.length > 0
        x: {
            if (root.hoverIndex < 0)
                return 0
            var center = root.pageX(root.hoverIndex + 1)
            return Math.max(0, Math.min(root.width - width, center - width / 2))
        }
        y: 0
        width: Math.min(implicitWidth, Theme.comboWidthShort)
        height: Theme.iconSize
        text: root.hoverName
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textPrimary
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideMiddle
    }

    Text {
        id: hoverIndexText
        visible: root.hoverIndex >= 0
        x: {
            if (root.hoverIndex < 0)
                return 0
            return root.pageX(root.hoverIndex + 1) - width / 2
        }
        y: root.trackTop + root.trackHeight + Theme.spaceHalf
        text: root.hoverIndex >= 0 ? String(root.hoverIndex + 1) : ""
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textSecondary
    }

    Rectangle {
        id: startHandle
        visible: Pipeline.pageCount > 0
        x: root.pageX(Pipeline.startPage) - width / 2
        y: root.trackTop + root.trackHeight / 2 - height / 2
        width: root.handleDiameter
        height: root.handleDiameter
        radius: width / 2
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.border

        Rectangle {
            anchors.centerIn: parent
            width: root.handleInner
            height: root.handleInner
            radius: width / 2
            color: Theme.accent
        }
    }

    Rectangle {
        id: endHandle
        visible: Pipeline.pageCount > 0
        x: root.pageX(Pipeline.endPage) - width / 2
        y: root.trackTop + root.trackHeight / 2 - height / 2
        width: root.handleDiameter
        height: root.handleDiameter
        radius: width / 2
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.border

        Rectangle {
            anchors.centerIn: parent
            width: root.handleInner
            height: root.handleInner
            radius: width / 2
            color: Theme.accent
        }
    }

    MouseArea {
        id: barMouse
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton
        preventStealing: true
        cursorShape: Pipeline.pageCount > 0 ? Qt.SizeHorCursor : Qt.ArrowCursor

        onPressed: function(mouse) {
            if (Pipeline.pageCount <= 0)
                return
            if (Pipeline.startPage === Pipeline.endPage) {
                root.activeHandle = "overlap"
            } else {
                var startX = root.pageX(Pipeline.startPage)
                var endX = root.pageX(Pipeline.endPage)
                root.activeHandle = Math.abs(mouse.x - startX) <= Math.abs(mouse.x - endX)
                                     ? "start" : "end"
            }
            root.dragTo(mouse.x)
        }
        onPositionChanged: function(mouse) {
            if (pressed)
                root.dragTo(mouse.x)
            else
                root.updateHover(mouse.x)
        }
        onReleased: function(mouse) {
            root.activeHandle = ""
            root.updateHover(mouse.x)
        }
        onCanceled: {
            root.activeHandle = ""
            root.hoverIndex = -1
        }
        onExited: root.hoverIndex = -1
    }
}
