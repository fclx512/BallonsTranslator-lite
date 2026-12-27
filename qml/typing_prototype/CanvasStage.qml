import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import Ballons.Prototype 1.0

Item {
    id: root

    property string mode: "text"
    property string columnSide: "right"
    property real columnWidth: 0
    property real columnHeight: 0
    property real columnTop: 0
    // Same overscroll cap as the legacy QtWidgets canvas (ui/canvas.py
    // OVERFLOW_MARGIN_RATIO) so focus can center edge blocks without drifting.
    readonly property real overflowMarginRatio: 0.3
    property bool overflowActive: false
    property bool autoZoom: false
    property real autoZoomRestore: 0
    property bool manualViewport: false
    readonly property bool columnOpen: columnWidth > 0
    readonly property bool viewAnimating: panAnimation.running || viewAnimation.running
    property real zoom: 1.0
    property real panX: 0
    property real panY: 0
    property real fitZoom: 1.0
    property bool fittedOnce: false
    property real lastWidth: 0
    property real lastHeight: 0
    property int selectionRevision: 0
    property var maskStrokes: []
    property int maskStrokeCount: 0
    property bool maskVisible: true

    readonly property real pageW: MainWindow.pageWidth
    readonly property real pageH: MainWindow.pageHeight
    readonly property bool pageReady: pageW > 0 && pageH > 0
    readonly property var selectedRect: {
        root.selectionRevision
        if (MainWindow.selectedBlockId < 0)
            return []
        var rect = MainWindow.blockRect(MainWindow.selectedBlockId)
        return rect && rect.length === 4 ? rect : []
    }
    readonly property real selectedScreenCenterX: selectedRect.length === 4
        ? root.panX + (selectedRect[0] + selectedRect[2] / 2) * root.zoom : -1
    readonly property bool selectedOnRightHalf: selectedScreenCenterX > root.width / 2

    function stopViewAnimation() {
        if (panAnimation.running)
            panAnimation.stop()
        if (viewAnimation.running)
            viewAnimation.stop()
    }

    function panBoundsX(zoomValue, overflowAllowed) {
        var pageWidth = root.pageW * zoomValue
        var ov = overflowAllowed
                ? root.overflowMarginRatio * pageWidth : 0
        var edgeA = root.width - pageWidth - ov
        var edgeB = ov
        return { "min": Math.min(edgeA, edgeB), "max": Math.max(edgeA, edgeB) }
    }

    function panBoundsY(zoomValue, overflowAllowed) {
        var pageHeight = root.pageH * zoomValue
        var ov = overflowAllowed
                ? root.overflowMarginRatio * pageHeight : 0
        var edgeA = root.height - pageHeight - ov
        var edgeB = ov
        return { "min": Math.min(edgeA, edgeB), "max": Math.max(edgeA, edgeB) }
    }

    function clampPanXValue(value, zoomValue, overflowAllowed) {
        var bounds = root.panBoundsX(zoomValue, overflowAllowed)
        return Math.max(bounds.min, Math.min(bounds.max, value))
    }

    function clampPanYValue(value, zoomValue, overflowAllowed) {
        var bounds = root.panBoundsY(zoomValue, overflowAllowed)
        return Math.max(bounds.min, Math.min(bounds.max, value))
    }

    function clampPan() {
        if (!root.pageReady || root.width <= 0 || root.height <= 0)
            return
        root.panX = root.clampPanXValue(root.panX, root.zoom, root.overflowActive)
        root.panY = root.clampPanYValue(root.panY, root.zoom, root.overflowActive)
    }

    function fitPage() {
        if (!root.pageReady || root.width <= 0 || root.height <= 0)
            return
        root.stopViewAnimation()
        root.autoZoom = false
        root.autoZoomRestore = 0
        root.overflowActive = false
        root.manualViewport = false
        var pad = Theme.space4
        var availW = Math.max(40, root.width - pad * 2)
        var availH = Math.max(40, root.height - pad * 2)
        root.fitZoom = Math.min(availW / root.pageW, availH / root.pageH)
        root.zoom = Math.max(0.05, Math.min(3.0, root.fitZoom))
        root.panX = (root.width - root.pageW * root.zoom) / 2
        root.panY = (root.height - root.pageH * root.zoom) / 2
        root.lastWidth = root.width
        root.lastHeight = root.height
        root.fittedOnce = true
        root.focusSelected()
    }

    function setZoomAt(nextZoom, ax, ay) {
        var clamped = Math.max(root.fitZoom * 0.4, Math.min(3.0, nextZoom))
        if (Math.abs(clamped - root.zoom) < 0.0001)
            return
        root.stopViewAnimation()
        root.autoZoom = false
        root.autoZoomRestore = 0
        root.manualViewport = true
        var pageX = (ax - root.panX) / root.zoom
        var pageY = (ay - root.panY) / root.zoom
        root.zoom = clamped
        root.panX = ax - pageX * root.zoom
        root.panY = ay - pageY * root.zoom
        root.clampPan()
    }

    function handleWheel(wheel, ax, ay) {
        if (!root.pageReady || wheel.angleDelta.y === 0)
            return
        var factor = wheel.angleDelta.y > 0 ? 1.1 : 1 / 1.1
        root.setZoomAt(root.zoom * factor, ax, ay)
        wheel.accepted = true
    }

    function blockExpandedRect(panXValue, panYValue, zoomValue) {
        var rect = root.selectedRect
        var margin = Theme.space3
        return {
            "x": panXValue + rect[0] * zoomValue - margin,
            "y": panYValue + rect[1] * zoomValue - margin,
            "width": rect[2] * zoomValue + margin * 2,
            "height": rect[3] * zoomValue + margin * 2
        }
    }

    function columnRectForSide(side) {
        if (root.columnWidth <= 0 || root.columnHeight <= 0)
            return null
        return {
            "x": side === "left" ? Theme.space2 : root.width - root.columnWidth,
            "y": root.columnTop,
            "width": root.columnWidth,
            "height": root.columnHeight
        }
    }

    function freeRectsForSide(side) {
        var margin = Theme.space3
        var left = margin
        var top = margin
        var right = root.width - margin
        var bottom = root.height - margin
        if (right - left <= 0.5 || bottom - top <= 0.5)
            return []
        var column = root.columnRectForSide(side)
        if (!column)
            return [{ "x": left, "y": top, "width": right - left,
                      "height": bottom - top }]
        var ex = column.x - margin
        var ey = column.y - margin
        var ew = column.width + margin * 2
        var eh = column.height + margin * 2
        var rects = []
        if (ex - left > 0.5)
            rects.push({ "x": left, "y": top, "width": ex - left,
                         "height": bottom - top })
        if (right - (ex + ew) > 0.5)
            rects.push({ "x": ex + ew, "y": top,
                         "width": right - (ex + ew), "height": bottom - top })
        if (ey - top > 0.5)
            rects.push({ "x": left, "y": top, "width": right - left,
                         "height": ey - top })
        if (bottom - (ey + eh) > 0.5)
            rects.push({ "x": left, "y": ey + eh, "width": right - left,
                         "height": bottom - (ey + eh) })
        return rects
    }

    function rectFitsFreeArea(rect, side) {
        var margin = Theme.space3
        if (rect.x < margin - 0.5 || rect.y < margin - 0.5
                || rect.x + rect.width > root.width - margin + 0.5
                || rect.y + rect.height > root.height - margin + 0.5)
            return false
        var column = root.columnRectForSide(side)
        if (!column)
            return true
        var ex = column.x - margin
        var ey = column.y - margin
        var ew = column.width + margin * 2
        var eh = column.height + margin * 2
        var eps = 0.5
        return !(rect.x < ex + ew - eps
                 && rect.x + rect.width > ex + eps
                 && rect.y < ey + eh - eps
                 && rect.y + rect.height > ey + eps)
    }

    function largestFreeArea(side) {
        var rects = root.freeRectsForSide(side)
        var best = 0
        for (var i = 0; i < rects.length; ++i)
            best = Math.max(best, rects[i].width * rects[i].height)
        return best
    }

    function widerFreeSide() {
        var rightArea = root.largestFreeArea("right")
        var leftArea = root.largestFreeArea("left")
        if (leftArea > rightArea + 0.5)
            return "left"
        if (rightArea > leftArea + 0.5)
            return "right"
        return root.columnSide
    }

    function evaluateSideAtZoom(side, zoomValue, panX0, panY0, useCurrentPanShortcut) {
        var result = {
            "feasible": false,
            "side": side,
            "overflow": false,
            "panX": panX0,
            "panY": panY0,
            "zoom": zoomValue
        }
        var rect0 = root.blockExpandedRect(panX0, panY0, zoomValue)
        if (root.rectFitsFreeArea(rect0, side)) {
            var normalX = root.clampPanXValue(panX0, zoomValue, false)
            var normalY = root.clampPanYValue(panY0, zoomValue, false)
            if (Math.abs(normalX - panX0) <= 0.5 && Math.abs(normalY - panY0) <= 0.5) {
                result.feasible = true
                return result
            }
            if (useCurrentPanShortcut) {
                var overX = root.clampPanXValue(panX0, zoomValue, true)
                var overY = root.clampPanYValue(panY0, zoomValue, true)
                if (Math.abs(overX - panX0) <= 0.5 && Math.abs(overY - panY0) <= 0.5) {
                    result.feasible = true
                    result.overflow = true
                    return result
                }
            }
        }
        var candidates = []
        var freeRects = root.freeRectsForSide(side)
        for (var i = 0; i < freeRects.length; ++i) {
            var candidate = freeRects[i]
            if (candidate.width + 0.5 >= rect0.width
                    && candidate.height + 0.5 >= rect0.height)
                candidates.push(candidate)
        }
        if (candidates.length === 0)
            return result
        candidates.sort(function(a, b) {
            return b.width * b.height - a.width * a.height
        })
        var centerRect = candidates[0]
        var pageCx = root.selectedRect[0] + root.selectedRect[2] / 2
        var pageCy = root.selectedRect[1] + root.selectedRect[3] / 2
        var centerPanX = centerRect.x + centerRect.width / 2 - pageCx * zoomValue
        var centerPanY = centerRect.y + centerRect.height / 2 - pageCy * zoomValue
        for (var pass = 0; pass < 2; ++pass) {
            var allowOverflow = pass === 1
            var targetX = root.clampPanXValue(centerPanX, zoomValue, allowOverflow)
            var targetY = root.clampPanYValue(centerPanY, zoomValue, allowOverflow)
            var centered = root.blockExpandedRect(targetX, targetY, zoomValue)
            if (root.rectFitsFreeArea(centered, side)) {
                result.feasible = true
                result.overflow = allowOverflow
                result.panX = targetX
                result.panY = targetY
                return result
            }
            var bestX = 0
            var bestY = 0
            var bestDist = Infinity
            for (var j = 0; j < candidates.length; ++j) {
                var area = candidates[j]
                var dx = 0
                if (rect0.x < area.x)
                    dx = area.x - rect0.x
                else if (rect0.x + rect0.width > area.x + area.width)
                    dx = area.x + area.width - (rect0.x + rect0.width)
                var dy = 0
                if (rect0.y < area.y)
                    dy = area.y - rect0.y
                else if (rect0.y + rect0.height > area.y + area.height)
                    dy = area.y + area.height - (rect0.y + rect0.height)
                var revealX = root.clampPanXValue(panX0 + dx, zoomValue, allowOverflow)
                var revealY = root.clampPanYValue(panY0 + dy, zoomValue, allowOverflow)
                var revealed = root.blockExpandedRect(revealX, revealY, zoomValue)
                if (!root.rectFitsFreeArea(revealed, side))
                    continue
                var dist = Math.abs(revealX - panX0) + Math.abs(revealY - panY0)
                if (dist < bestDist) {
                    bestDist = dist
                    bestX = revealX
                    bestY = revealY
                }
            }
            if (bestDist < Infinity) {
                result.feasible = true
                result.overflow = allowOverflow
                result.panX = bestX
                result.panY = bestY
                return result
            }
        }
        return result
    }

    function applyResolved(side, zoomValue, resolved, animateZoom) {
        root.stopViewAnimation()
        root.columnSide = side
        root.overflowActive = resolved.overflow
        var zoomChanged = Math.abs(zoomValue - root.zoom) > 0.0001
        var panChanged = Math.abs(resolved.panX - root.panX) > 0.5
                || Math.abs(resolved.panY - root.panY) > 0.5
        if (!Theme.animationEnabled) {
            root.zoom = zoomValue
            root.panX = resolved.panX
            root.panY = resolved.panY
            return
        }
        if (animateZoom && zoomChanged) {
            zoomAnim.from = root.zoom
            zoomAnim.to = zoomValue
            zoomPanXAnim.from = root.panX
            zoomPanXAnim.to = resolved.panX
            zoomPanYAnim.from = root.panY
            zoomPanYAnim.to = resolved.panY
            viewAnimation.restart()
            return
        }
        root.zoom = zoomValue
        if (!panChanged)
            return
        panXAnim.from = root.panX
        panXAnim.to = resolved.panX
        panYAnim.from = root.panY
        panYAnim.to = resolved.panY
        panAnimation.restart()
    }

    function focusSelected() {
        if (!root.pageReady || root.width <= 0 || root.height <= 0)
            return
        if (root.manualViewport)
            return
        if (root.selectedRect.length !== 4)
            return
        var currentZoom = root.zoom
        if (root.autoZoom && root.autoZoomRestore > 0
                && Math.abs(root.autoZoomRestore - currentZoom) > 0.0001) {
            var savedZoom = root.autoZoomRestore
            var saved = root.evaluateSideAtZoom(
                "right", savedZoom, root.panX, root.panY, true
            )
            if (!saved.feasible)
                saved = root.evaluateSideAtZoom(
                    "left", savedZoom, root.panX, root.panY, true
                )
            if (saved.feasible) {
                root.autoZoom = false
                root.autoZoomRestore = 0
                root.applyResolved(saved.side, savedZoom, saved, true)
                return
            }
        }
        var right = root.evaluateSideAtZoom(
            "right", currentZoom, root.panX, root.panY, true
        )
        if (right.feasible) {
            root.applyResolved("right", currentZoom, right, false)
            return
        }
        var left = root.evaluateSideAtZoom(
            "left", currentZoom, root.panX, root.panY, true
        )
        if (left.feasible) {
            root.applyResolved("left", currentZoom, left, false)
            return
        }
        var shrinkSide = root.widerFreeSide()
        var floorZoom = Math.max(0.05, root.fitZoom * 0.4)
        var testZoom = currentZoom
        var found = null
        while (testZoom > floorZoom + 1e-6) {
            testZoom = Math.max(floorZoom, testZoom * 0.9)
            var shrunk = root.evaluateSideAtZoom(
                shrinkSide, testZoom, root.panX, root.panY, false
            )
            if (!shrunk.feasible) {
                var otherSide = shrinkSide === "right" ? "left" : "right"
                var alternate = root.evaluateSideAtZoom(
                    otherSide, testZoom, root.panX, root.panY, false
                )
                if (alternate.feasible)
                    shrunk = alternate
            }
            if (shrunk.feasible) {
                found = shrunk
                break
            }
            if (testZoom <= floorZoom + 1e-6)
                break
        }
        if (found === null)
            return
        if (!root.autoZoom) {
            root.autoZoom = true
            root.autoZoomRestore = currentZoom
        }
        root.applyResolved(found.side, found.zoom, found, false)
    }

    onColumnWidthChanged: {
        if (root.columnWidth > 0)
            focusTimer.restart()
    }
    onColumnHeightChanged: {
        if (root.columnWidth > 0)
            focusTimer.restart()
    }
    onColumnTopChanged: {
        if (root.columnWidth > 0)
            focusTimer.restart()
    }
    onColumnOpenChanged: {
        root.manualViewport = false
        focusTimer.restart()
    }

    ParallelAnimation {
        id: panAnimation
        NumberAnimation {
            id: panXAnim
            target: root
            property: "panX"
            duration: Theme.motionNormal
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            id: panYAnim
            target: root
            property: "panY"
            duration: Theme.motionNormal
            easing.type: Easing.OutCubic
        }
    }

    ParallelAnimation {
        id: viewAnimation
        NumberAnimation {
            id: zoomAnim
            target: root
            property: "zoom"
            duration: Theme.motionNormal
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            id: zoomPanXAnim
            target: root
            property: "panX"
            duration: Theme.motionNormal
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            id: zoomPanYAnim
            target: root
            property: "panY"
            duration: Theme.motionNormal
            easing.type: Easing.OutCubic
        }
    }

    Timer {
        id: focusTimer
        interval: Theme.motionNormal + 60
        repeat: false
        onTriggered: root.focusSelected()
    }

    function clearMask() {
        root.maskStrokes = []
        root.maskStrokeCount = 0
        maskCanvas.requestPaint()
    }

    onWidthChanged: {
        if (!root.fittedOnce) {
            root.fitPage()
            return
        }
        root.panX += (root.width - root.lastWidth) / 2
        root.panY += (root.height - root.lastHeight) / 2
        root.lastWidth = root.width
        root.lastHeight = root.height
        root.clampPan()
        focusTimer.restart()
    }
    onHeightChanged: {
        if (!root.fittedOnce)
            return
        root.panX += (root.width - root.lastWidth) / 2
        root.panY += (root.height - root.lastHeight) / 2
        root.lastWidth = root.width
        root.lastHeight = root.height
        root.clampPan()
        focusTimer.restart()
    }
    onMaskVisibleChanged: maskCanvas.requestPaint()

    Component.onCompleted: {
        root.lastWidth = root.width
        root.lastHeight = root.height
        root.fitPage()
    }

    Connections {
        target: MainWindow
        function onPageSizeChanged() {
            root.fitPage()
        }
        function onCurrentPageIndexChanged() {
            root.clearMask()
            root.selectionRevision++
            root.fitPage()
        }
        function onBlockVisibilityRequested(blockId) {
            root.selectionRevision++
            Qt.callLater(root.focusSelected)
        }
        function onSelectionChanged() {
            root.selectionRevision++
            root.manualViewport = false
            Qt.callLater(root.focusSelected)
        }
        function onBlocksChanged() {
            root.selectionRevision++
        }
        function onUndoStateChanged() {
            root.selectionRevision++
        }
        function onFitRequested() {
            root.fitPage()
        }
        function onZoomInRequested() {
            root.setZoomAt(
                root.zoom * 1.15,
                root.width / 2,
                root.height / 2
            )
        }
        function onZoomOutRequested() {
            root.setZoomAt(
                root.zoom / 1.15,
                root.width / 2,
                root.height / 2
            )
        }
    }

    Rectangle {
        anchors.fill: parent
        color: Theme.bgRecessed
        radius: Theme.radiusMd
    }

    Item {
        id: stage
        anchors.fill: parent
        clip: true

        MouseArea {
            id: outerPan
            anchors.fill: parent
            acceptedButtons: Qt.LeftButton | Qt.MiddleButton
            property real startX: 0
            property real startY: 0
            property real startPanX: 0
            property real startPanY: 0
            onPressed: function(mouse) {
                root.stopViewAnimation()
                root.manualViewport = true
                startX = mouse.x
                startY = mouse.y
                startPanX = root.panX
                startPanY = root.panY
            }
            onPositionChanged: function(mouse) {
                if (!pressed)
                    return
                root.panX = root.clampPanXValue(
                    startPanX + (mouse.x - startX), root.zoom, root.overflowActive
                )
                root.panY = root.clampPanYValue(
                    startPanY + (mouse.y - startY), root.zoom, root.overflowActive
                )
            }
            onWheel: function(wheel) {
                root.handleWheel(wheel, wheel.x, wheel.y)
            }
        }

        Item {
            id: pageItem
            x: root.panX
            y: root.panY
            width: root.pageW
            height: root.pageH
            scale: root.zoom
            transformOrigin: Item.TopLeft
            visible: root.pageReady

            Rectangle {
                anchors.fill: parent
                color: "#ffffff"
                radius: 2
                border.width: 1
                border.color: Theme.withAlpha(Theme.border, 0.55)
            }

            Image {
                id: pageImage
                anchors.fill: parent
                source: MainWindow.baseImageUrl
                cache: false
                asynchronous: true
                smooth: true
                fillMode: Image.Stretch
            }

            MouseArea {
                id: pagePan
                anchors.fill: parent
                acceptedButtons: Qt.LeftButton | Qt.MiddleButton
                property real startX: 0
                property real startY: 0
                property real startPanX: 0
                property real startPanY: 0
                onPressed: function(mouse) {
                    root.stopViewAnimation()
                    root.manualViewport = true
                    startX = mouse.x
                    startY = mouse.y
                    startPanX = root.panX
                    startPanY = root.panY
                }
                onPositionChanged: function(mouse) {
                    if (!pressed)
                        return
                    root.panX = root.clampPanXValue(
                        startPanX + (mouse.x - startX) * root.zoom,
                        root.zoom, root.overflowActive
                    )
                    root.panY = root.clampPanYValue(
                        startPanY + (mouse.y - startY) * root.zoom,
                        root.zoom, root.overflowActive
                    )
                }
                onWheel: function(wheel) {
                    var p = pagePan.mapToItem(root, wheel.x, wheel.y)
                    root.handleWheel(wheel, p.x, p.y)
                }
            }

            Repeater {
                model: Blocks

                delegate: Item {
                    id: blockDelegate
                    required property int index
                    required property int blockId
                    required property int order
                    required property string sourceText
                    required property string translationText
                    required property bool selected
                    required property bool vertical
                    required property real blockX
                    required property real blockY
                    required property real blockW
                    required property real blockH
                    required property real blockAngle
                    required property string textImageUrl

                    objectName: "canvasBlock_" + blockDelegate.blockId
                    x: blockX
                    y: blockY
                    width: blockW
                    height: blockH
                    rotation: blockAngle
                    transformOrigin: Item.Center

                    Image {
                        anchors.fill: parent
                        source: blockDelegate.translationText.length > 0
                                ? blockDelegate.textImageUrl : ""
                        cache: false
                        asynchronous: true
                        smooth: true
                        fillMode: Image.Stretch
                    }

                    Rectangle {
                        id: blockFrame
                        readonly property bool hoverHighlight:
                            MainWindow.hoveredBlockId === blockDelegate.blockId
                        objectName: "canvasBlockFrame_" + blockDelegate.blockId
                        anchors.fill: parent
                        visible: root.mode === "text"
                        color: "transparent"
                        radius: 2
                        border.width: blockDelegate.selected ? 2 : 1
                        border.color: blockDelegate.selected
                                      ? Theme.accent
                                      : blockMouse.containsMouse
                                        || blockFrame.hoverHighlight
                                        ? Theme.withAlpha(Theme.accent, 0.62)
                                        : Theme.withAlpha(Theme.accent, 0.24)
                    }

                    MouseArea {
                        id: blockMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        enabled: root.mode === "text"
                        acceptedButtons: Qt.LeftButton
                        preventStealing: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: function(mouse) {
                            MainWindow.clickBlock(
                                blockDelegate.blockId,
                                (mouse.modifiers & Qt.ControlModifier) !== 0
                            )
                        }
                    }
                }
            }

            Canvas {
                id: maskCanvas
                objectName: "maskCanvas"
                anchors.fill: parent
                visible: root.mode === "inpaint" && root.maskVisible
                z: 5

                onPaint: {
                    var ctx = getContext("2d")
                    ctx.clearRect(0, 0, width, height)
                    var strokes = root.maskStrokes || []
                    var fillColor = Qt.rgba(
                        Theme.accentInpaint.r,
                        Theme.accentInpaint.g,
                        Theme.accentInpaint.b,
                        0.55
                    )
                    ctx.strokeStyle = fillColor
                    ctx.fillStyle = fillColor
                    ctx.lineWidth = 18
                    ctx.lineCap = "round"
                    ctx.lineJoin = "round"
                    for (var i = 0; i < strokes.length; ++i) {
                        var stroke = strokes[i]
                        if (!stroke || stroke.length < 2)
                            continue
                        ctx.beginPath()
                        ctx.moveTo(stroke[0], stroke[1])
                        if (stroke.length === 2) {
                            ctx.arc(stroke[0], stroke[1], 9, 0, Math.PI * 2)
                            ctx.fill()
                        } else {
                            for (var j = 2; j < stroke.length; j += 2)
                                ctx.lineTo(stroke[j], stroke[j + 1])
                            ctx.stroke()
                        }
                    }
                }

                function beginStroke(x, y) {
                    var strokes = root.maskStrokes.slice()
                    strokes.push([x, y])
                    root.maskStrokes = strokes
                    root.maskStrokeCount = strokes.length
                    requestPaint()
                }

                function addPoint(x, y) {
                    if (root.maskStrokes.length === 0)
                        return
                    var strokes = root.maskStrokes.slice()
                    var index = strokes.length - 1
                    var stroke = strokes[index].slice()
                    stroke.push(x, y)
                    strokes[index] = stroke
                    root.maskStrokes = strokes
                    requestPaint()
                }
            }

            MouseArea {
                id: maskMouse
                anchors.fill: parent
                visible: root.mode === "inpaint"
                enabled: root.mode === "inpaint"
                acceptedButtons: Qt.LeftButton
                preventStealing: true
                z: 6
                onPressed: function(mouse) {
                    maskCanvas.beginStroke(mouse.x, mouse.y)
                }
                onPositionChanged: function(mouse) {
                    if (!pressed)
                        return
                    maskCanvas.addPoint(mouse.x, mouse.y)
                }
            }
        }

        MouseArea {
            id: colorSampleOverlay
            objectName: "colorSampleOverlay"
            anchors.fill: parent
            visible: MainWindow.colorSampleMode
            enabled: MainWindow.colorSampleMode
            acceptedButtons: Qt.LeftButton
            z: 30
            cursorShape: Qt.CrossCursor
            onClicked: function(mouse) {
                var pageX = (mouse.x - root.panX) / Math.max(0.0001, root.zoom)
                var pageY = (mouse.y - root.panY) / Math.max(0.0001, root.zoom)
                MainWindow.samplePaletteAt(pageX, pageY)
            }
        }
    }

    RowLayout {
        id: zoomControls
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.margins: Theme.space3
        spacing: Theme.space2
        z: 20

        Text {
            objectName: "zoomPercentText"
            Layout.alignment: Qt.AlignVCenter
            text: Math.round(root.zoom * 100) + "%"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
        }
        ProtoChip {
            objectName: "clearMaskButton"
            Layout.preferredWidth: Theme.space8
            Layout.preferredHeight: Theme.space8
            visible: root.mode === "inpaint" && root.maskStrokeCount > 0
            icon.source: "trash.svg"
            tip: qsTranslate("DrawingPanel", "Clear Mask")
            onClicked: root.clearMask()
        }
    }
}
