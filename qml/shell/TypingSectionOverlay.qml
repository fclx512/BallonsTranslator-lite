import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../typing_prototype"

// Floating section windows for the formal typing panel.  The column lives in
// the canvas cell (never over the right text-edit panel); its title bars drag
// the whole stack in x/y inside the canvas area.
Item {
    id: root

    objectName: "sectionPopupLayer"

    property var hostWindow: null
    property var popupModel: null
    property Item anchorItem: null
    property var listOps: null
    property bool dragging: false
    property real dragStartPointX: 0
    property real dragStartPointY: 0
    property real dragStartOffsetX: 0
    property real dragStartOffsetY: 0

    readonly property real margin: Theme.space2
    readonly property real gap: Theme.space2
    readonly property real shadowPad: Theme.space1
    readonly property real chromeHeight: Theme.space1 + Theme.space6 + Theme.space1 + Theme.space3
    readonly property real minWidthLimit: 348
    readonly property real maxWidthLimit: 480
    readonly property real minHeight: 160
    readonly property real anchorTop: anchorItem ? anchorItem.mapToItem(root, 0, 0).y : margin
    readonly property int selectionStart: listOps ? listOps.selectionStart : 0
    readonly property int selectionEnd: listOps ? listOps.selectionEnd : 0
    readonly property string selectedText: listOps ? listOps.selectedText : ""

    readonly property var sectionLayout: {
        var keys = hostWindow ? hostWindow.popupKeys : []
        var metrics = hostWindow ? hostWindow.sectionMetrics : ({})
        var count = keys ? keys.length : 0
        var hostW = root.width
        var hostH = root.height
        var margin = root.margin
        var widthCap = Math.max(1, hostW - margin * 2)
        var minW = Math.min(root.minWidthLimit, widthCap)
        var maxW = Math.min(root.maxWidthLimit, widthCap)
        var topBase = Math.max(margin, Math.min(hostH - margin, root.anchorTop))
        var baseX = Math.max(margin, hostW - margin - minW)
        var result = {
            "width": 0,
            "columnX": baseX,
            "columnTop": topBase,
            "columnHeight": 0,
            "totalHeight": 0,
            "scrollable": false,
            "minHeight": root.minHeight,
            "chromeHeight": root.chromeHeight,
            "offsetMinX": 0,
            "offsetMaxX": 0,
            "offsetMinY": 0,
            "offsetMaxY": 0,
            "items": {}
        }
        if (count === 0)
            return result

        var maxNaturalWidth = minW
        var naturals = []
        var widths = []
        var i
        for (i = 0; i < count; ++i) {
            var entry = metrics ? metrics[keys[i]] : null
            var contentWidth = entry && entry.width > 0 ? entry.width : minW
            if (contentWidth > maxNaturalWidth)
                maxNaturalWidth = contentWidth
            widths.push(Math.max(minW, Math.min(maxW, contentWidth)))
            var contentHeight = entry && entry.height > 0 ? entry.height : 0
            var naturalHeight = contentHeight > 0
                ? root.chromeHeight + contentHeight
                : root.minHeight
            naturals.push(Math.max(1, naturalHeight))
        }
        var width = Math.max(minW, Math.min(maxW, maxNaturalWidth))
        var baseRightX = Math.max(margin, hostW - margin - width)
        var offsetX = hostWindow ? Number(hostWindow.sectionPopupOffsetX) || 0 : 0
        var offsetY = hostWindow ? Number(hostWindow.sectionPopupOffsetY) || 0 : 0
        var minX = margin
        var maxX = Math.max(margin, hostW - margin - width)
        var columnX = Math.max(minX, Math.min(maxX, baseRightX + offsetX))

        var viewportBottom = hostH - margin
        var available = Math.max(0, viewportBottom - root.shadowPad - topBase)
        var gapTotal = root.gap * (count - 1)
        var availableForCards = Math.max(0, available - gapTotal)
        var totalNatural = 0
        for (i = 0; i < count; ++i)
            totalNatural += naturals[i]

        var heights = []
        if (totalNatural <= availableForCards) {
            heights = naturals.slice()
        } else {
            var sumMin = 0
            var weightSum = 0
            for (i = 0; i < count; ++i) {
                sumMin += Math.min(naturals[i], root.minHeight)
                weightSum += Math.max(0, naturals[i] - root.minHeight)
            }
            if (sumMin >= availableForCards || weightSum <= 0.001) {
                for (i = 0; i < count; ++i)
                    heights.push(Math.min(naturals[i], root.minHeight))
            } else {
                var ratio = (availableForCards - sumMin) / weightSum
                for (i = 0; i < count; ++i) {
                    var floorHeight = Math.min(naturals[i], root.minHeight)
                    var extra = Math.max(0, naturals[i] - root.minHeight)
                    heights.push(floorHeight + extra * ratio)
                }
            }
        }

        var totalHeight = 0
        for (i = 0; i < count; ++i)
            totalHeight += heights[i]
        totalHeight += gapTotal
        var columnHeight = Math.min(totalHeight, available) + root.shadowPad
        var maxColumnHeight = Math.max(0, hostH - margin * 2)
        if (columnHeight > maxColumnHeight)
            columnHeight = maxColumnHeight
        var minY = margin
        var maxY = Math.max(margin, hostH - margin - columnHeight)
        var columnTop = Math.max(minY, Math.min(maxY, topBase + offsetY))

        var cursorOffsetY = 0
        for (i = 0; i < count; ++i) {
            result.items[keys[i]] = {
                "x": columnX + width - widths[i],
                "y": columnTop + cursorOffsetY,
                "width": widths[i],
                "height": heights[i]
            }
            cursorOffsetY += heights[i] + root.gap
        }
        result.width = width
        result.columnX = columnX
        result.columnTop = columnTop
        result.columnHeight = columnHeight
        result.totalHeight = totalHeight
        result.scrollable = totalHeight > available + 0.5
        result.offsetMinX = minX - baseRightX
        result.offsetMaxX = maxX - baseRightX
        result.offsetMinY = minY - topBase
        result.offsetMaxY = maxY - topBase
        return result
    }

    function beginColumnDrag(point) {
        if (!root.hostWindow)
            return
        root.dragging = true
        root.dragStartPointX = point.x
        root.dragStartPointY = point.y
        root.dragStartOffsetX = Number(root.hostWindow.sectionPopupOffsetX) || 0
        root.dragStartOffsetY = Number(root.hostWindow.sectionPopupOffsetY) || 0
    }

    function dragColumn(point) {
        if (!root.dragging || !root.hostWindow)
            return
        var layout = root.sectionLayout
        var dx = point.x - root.dragStartPointX
        var dy = point.y - root.dragStartPointY
        var ox = root.dragStartOffsetX + dx
        var oy = root.dragStartOffsetY + dy
        ox = Math.max(layout.offsetMinX, Math.min(layout.offsetMaxX, ox))
        oy = Math.max(layout.offsetMinY, Math.min(layout.offsetMaxY, oy))
        root.hostWindow.setSectionPopupOffset(ox, oy)
    }

    function endColumnDrag() {
        root.dragging = false
    }

    Flickable {
        id: sectionColumn
        objectName: "sectionPopupColumn"
        x: root.sectionLayout.columnX
        y: root.sectionLayout.columnTop
        width: root.sectionLayout.width + Theme.space2
        height: root.sectionLayout.columnHeight
        visible: root.popupModel && root.popupModel.count > 0
        contentWidth: root.sectionLayout.width
        contentHeight: root.sectionLayout.totalHeight
        clip: root.sectionLayout.scrollable
        interactive: root.sectionLayout.scrollable
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick

        Behavior on x {
            enabled: Theme.animationEnabled && !root.dragging
            NumberAnimation {
                duration: Theme.motionNormal
                easing.type: Easing.OutCubic
            }
        }
        Behavior on y {
            enabled: Theme.animationEnabled && !root.dragging
            NumberAnimation {
                duration: Theme.motionNormal
                easing.type: Easing.OutCubic
            }
        }
        Behavior on width {
            enabled: Theme.animationEnabled && !root.dragging
            NumberAnimation {
                duration: Theme.motionNormal
                easing.type: Easing.OutCubic
            }
        }
        Behavior on height {
            enabled: Theme.animationEnabled && !root.dragging
            NumberAnimation {
                duration: Theme.motionNormal
                easing.type: Easing.OutCubic
            }
        }

        Repeater {
            id: popupRepeater
            model: root.popupModel

            delegate: Item {
                id: popupRoot
                required property string sectionKey
                required property bool closing

                objectName: "sectionPopup_" + popupRoot.sectionKey
                readonly property var layoutItem: root.sectionLayout.items[popupRoot.sectionKey] || null
                readonly property string iconSource: root.hostWindow
                    ? root.hostWindow.sectionIconSource(popupRoot.sectionKey) : ""
                property bool entered: false
                property bool animated: false
                property bool reportPending: false

                visible: popupRoot.layoutItem !== null
                readonly property real slideOffset: popupRoot.entered
                    ? (popupRoot.closing ? Theme.space4 : 0) : Theme.space4
                x: (popupRoot.layoutItem
                    ? popupRoot.layoutItem.x - root.sectionLayout.columnX : 0)
                   + popupRoot.slideOffset
                y: popupRoot.layoutItem
                   ? popupRoot.layoutItem.y - root.sectionLayout.columnTop
                   : 0
                width: popupRoot.layoutItem ? popupRoot.layoutItem.width : 348
                height: popupRoot.layoutItem ? popupRoot.layoutItem.height : 160
                opacity: popupRoot.entered ? (popupRoot.closing ? 0 : 1) : 0

                Behavior on opacity {
                    enabled: Theme.animationEnabled
                    NumberAnimation {
                        duration: popupRoot.closing
                            ? Theme.motionFast : Theme.motionNormal
                        easing.type: popupRoot.closing
                            ? Easing.InCubic : Easing.OutCubic
                    }
                }
                Behavior on x {
                    enabled: Theme.animationEnabled && !root.dragging
                    NumberAnimation {
                        duration: popupRoot.closing
                            ? Theme.motionFast : Theme.motionNormal
                        easing.type: popupRoot.closing
                            ? Easing.InCubic : Easing.OutCubic
                    }
                }
                Behavior on y {
                    enabled: Theme.animationEnabled && popupRoot.animated && !root.dragging
                    NumberAnimation {
                        duration: Theme.motionNormal
                        easing.type: Easing.OutCubic
                    }
                }
                Behavior on width {
                    enabled: Theme.animationEnabled && popupRoot.animated
                    NumberAnimation {
                        duration: Theme.motionNormal
                        easing.type: Easing.OutCubic
                    }
                }
                Behavior on height {
                    enabled: Theme.animationEnabled && popupRoot.animated
                    NumberAnimation {
                        duration: Theme.motionNormal
                        easing.type: Easing.OutCubic
                    }
                }

                function reportMetrics() {
                    if (popupRoot.reportPending)
                        return
                    popupRoot.reportPending = true
                    Qt.callLater(popupRoot.flushMetrics)
                }

                function flushMetrics() {
                    popupRoot.reportPending = false
                    if (root.hostWindow)
                        root.hostWindow.reportSectionMetrics(
                            popupRoot.sectionKey,
                            popupContent.implicitWidth,
                            popupContent.implicitHeight
                        )
                }

                onClosingChanged: {
                    if (popupRoot.closing)
                        closeTimer.restart()
                    else
                        closeTimer.stop()
                }

                Component.onCompleted: {
                    popupRoot.reportMetrics()
                    popupRoot.entered = true
                    Qt.callLater(function() {
                        popupRoot.animated = true
                    })
                }

                Timer {
                    id: closeTimer
                    interval: Theme.animationEnabled ? Theme.motionFast + 48 : 0
                    onTriggered: {
                        if (root.hostWindow)
                            root.hostWindow.removeClosedSection(popupRoot.sectionKey)
                    }
                }

                ProtoCard {
                    id: popupCard
                    objectName: "sectionPopupCard_" + popupRoot.sectionKey
                    anchors.fill: parent

                    MouseArea {
                        anchors.fill: parent
                        acceptedButtons: Qt.AllButtons
                        onPressed: function(event) {
                            event.accepted = true
                        }
                    }

                    Item {
                        id: popupHeader
                        objectName: "sectionPopupHeader_" + popupRoot.sectionKey
                        x: Theme.space3
                        y: Theme.space1
                        width: parent.width - Theme.space3 - Theme.space1
                        height: Theme.space6

                        MouseArea {
                            anchors.fill: parent
                            acceptedButtons: Qt.LeftButton
                            preventStealing: true
                            cursorShape: Qt.SizeAllCursor
                            onPressed: function(mouse) {
                                var p = mapToItem(root, mouse.x, mouse.y)
                                root.beginColumnDrag(p)
                                mouse.accepted = true
                            }
                            onPositionChanged: function(mouse) {
                                if (!pressed)
                                    return
                                root.dragColumn(mapToItem(root, mouse.x, mouse.y))
                            }
                            onReleased: root.endColumnDrag()
                            onCanceled: root.endColumnDrag()
                        }

                        Image {
                            id: headerIcon
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            width: Theme.iconSize
                            height: Theme.iconSize
                            source: popupRoot.iconSource
                            sourceSize.width: Theme.iconSize
                            sourceSize.height: Theme.iconSize
                            visible: false
                        }
                        MultiEffect {
                            anchors.fill: headerIcon
                            visible: popupRoot.iconSource.length > 0
                            source: headerIcon
                            colorization: 1.0
                            colorizationColor: Theme.iconActive
                        }
                        Text {
                            objectName: "sectionPopupTitle_" + popupRoot.sectionKey
                            anchors.left: headerIcon.right
                            anchors.leftMargin: Theme.space1
                            anchors.right: closeButton.left
                            anchors.rightMargin: Theme.space1
                            anchors.verticalCenter: parent.verticalCenter
                            text: root.hostWindow ? root.hostWindow.sectionTitle(popupRoot.sectionKey) : ""
                            elide: Text.ElideRight
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            font.weight: Font.DemiBold
                        }
                        IconCell {
                            id: closeButton
                            objectName: "sectionPopupClose_" + popupRoot.sectionKey
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            iconSource: "../shell/assets/titlebar_close.svg"
                            onClicked: {
                                if (root.hostWindow)
                                    root.hostWindow.closeSection(popupRoot.sectionKey)
                            }
                        }
                    }

                    Flickable {
                        id: sectionPopupScroll
                        objectName: "sectionPopupScroll_" + popupRoot.sectionKey
                        x: Theme.space3
                        y: Theme.space1 + Theme.space6 + Theme.space1
                        width: parent.width - Theme.space3 * 2
                        height: parent.height - y - Theme.space3
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        contentWidth: width
                        contentHeight: popupContent.height
                        interactive: contentHeight > height

                        SectionContent {
                            id: popupContent
                            objectName: "sectionPopupContent_" + popupRoot.sectionKey
                            x: 0
                            y: 0
                            width: sectionPopupScroll.width
                            section: popupRoot.sectionKey
                            selectionStart: root.selectionStart
                            selectionEnd: root.selectionEnd
                            selectedText: root.selectedText
                            listOps: root.listOps
                            onImplicitWidthChanged: popupRoot.reportMetrics()
                            onImplicitHeightChanged: popupRoot.reportMetrics()
                        }
                    }
                }
            }
        }
    }
}
