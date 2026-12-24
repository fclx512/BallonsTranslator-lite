pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import Ballons.Pipeline 1.0
import Ballons.Shell 1.0
import "../shell/components"

// Canvas POC: large image via QQuickImageProvider (loaded on a worker thread,
// cached in Python), native Image texture scaling for zoom/pan, and a
// QQuickPaintedItem overlay for block boxes / placeholder text / handles.
// All drag/zoom/pan state stays local in QML; only release commits geometry.
Rectangle {
    id: root

    objectName: "canvasView"
    Layout.fillWidth: true
    Layout.fillHeight: true
    color: Theme.bgRecessed
    radius: Theme.radiusMd
    border.width: 1
    border.color: Theme.border
    clip: true

    readonly property real minZoom: 0.01
    readonly property real maxZoom: 10.0
    readonly property real dragThreshold: Theme.space1
    readonly property int pageWidth: MainWindow.pageWidth
    readonly property int pageHeight: MainWindow.pageHeight
    readonly property int pageIndex: MainWindow.currentPageIndex
    readonly property int pageCount: MainWindow.pageCount
    readonly property real originalOpacity: MainWindow.originalCompare / 100.0
    readonly property real textOpacity: MainWindow.textLayerOpacity / 100.0
    readonly property string baseImageUrl: MainWindow.baseImageUrl
    readonly property string originalImageUrl: MainWindow.originalImageUrl
    readonly property bool paintMode: MainWindow.paintMode
    readonly property string drawingTool: MainWindow.drawingTool
    readonly property bool drawingActive: paintMode && pageWidth > 0 && drawingTool !== "hand" && !MainWindow.inpaintBusy
    readonly property bool strokeTool: drawingActive && (drawingTool === "inpaint" || drawingTool === "ai" || drawingTool === "eraser")
    readonly property string maskColor: MainWindow.maskColor
    readonly property real brushSize: MainWindow.brushSize
    readonly property string brushShape: MainWindow.brushShape
    readonly property bool maskOverlayVisible: pageWidth > 0 && MainWindow.maskImageUrl !== "" && !MainWindow.textEditMode && MainWindow.maskOpacity > 0
    readonly property bool redetectMode: MainWindow.redetectMode && MainWindow.textEditMode
    readonly property bool gridEditActive: MainWindow.textEditMode && !root.redetectMode
        && MainWindow.selectedBlockCount === 1
        && MainWindow.selectedGridTransformIndex >= 0
        && MainWindow.selectedGridControlPoints.length > 0
    readonly property bool alignModeActive: MainWindow.alignModeActive
    readonly property bool bubbleEditActive: MainWindow.textEditMode && !root.paintMode
        && !root.redetectMode && !root.alignModeActive && !root.gridEditActive
        && !MainWindow.colorSampleMode && root.inlineEditBlockId < 0
        && MainWindow.selectedBlockCount === 1
        && MainWindow.selectedBubbleLayout
        && MainWindow.selectedBubbleShapeData !== null
        && !MainWindow.inpaintBusy && !Pipeline.isRunning
        && root.pageWidth > 0
    readonly property var bubbleEditData: root.bubbleEditActive
        ? MainWindow.selectedBubbleEditData : null
    readonly property int bubbleBlockId: root.bubbleEditData
        ? Number(root.bubbleEditData.blockId) : -1
    readonly property real bubbleAnchorSize: Theme.space2
    readonly property real bubbleTangentSize: Theme.space2 - Theme.spaceHalf
    readonly property real bubbleHandleBorder: Theme.spaceHalf * 0.5
    readonly property real bubbleRotationSize: Theme.space5
    readonly property real bubbleRotationBorder: Theme.spaceHalf * 0.75
    readonly property real bubbleStemLength: Theme.space6
    readonly property real bubbleLinkWidth: Theme.spaceHalf * 0.5
    readonly property real bubbleCurveHitTolerance: Theme.space2
    property real bubbleMenuPageX: 0.0
    property real bubbleMenuPageY: 0.0
    property var rotationStemFreeze: null
    property bool contextMenuPressHandled: false
    readonly property string alignAxis: MainWindow.alignAxis
    readonly property real alignTarget: MainWindow.alignTarget
    readonly property var alignGhosts: MainWindow.alignGhosts
    readonly property real alignGrabPx: 10.0
    property bool alignDragging: false

    property bool redetectDragActive: false
    property real redetectStartX: 0.0
    property real redetectStartY: 0.0
    property real redetectEndX: 0.0
    property real redetectEndY: 0.0

    property real zoom: 1.0
    property real panX: 0.0
    property real panY: 0.0
    property real dragDx: 0.0
    property real dragDy: 0.0
    property bool panning: false
    property bool draggingBlock: false
    property bool dragMoved: false
    property int pressBlockId: -1
    property real pressX: 0.0
    property real pressY: 0.0
    property real startPanX: 0.0
    property real startPanY: 0.0
    property bool rubberBandActive: false
    property real rubberStartX: 0.0
    property real rubberStartY: 0.0
    property real rubberEndX: 0.0
    property real rubberEndY: 0.0
    property bool rubberAdditive: false
    property bool resizingBlock: false
    property int resizeBlockId: -1
    property int resizeHandle: -1
    property real resizeStartX: 0.0
    property real resizeStartY: 0.0
    property real resizeStartW: 0.0
    property real resizeStartH: 0.0
    property real previewX: 0.0
    property real previewY: 0.0
    property real previewW: 0.0
    property real previewH: 0.0
    property bool resizePreviewActive: false
    readonly property real resizeMinSize: Theme.space4
    property bool viewInitialized: false
    property bool needInitialView: false
    property bool fitPending: false
    property string lastProjectPath: ""
    property bool maskPreviewActive: false
    property bool maskPreviewRect: false
    property bool maskPreviewErase: false
    property var maskPreviewPoints: []
    property real maskRectStartX: 0.0
    property real maskRectStartY: 0.0
    property real maskRectEndX: 0.0
    property real maskRectEndY: 0.0
    property bool maskHover: false
    property real maskHoverX: 0.0
    property real maskHoverY: 0.0
    property var gridPreviewPoints: []
    property int gridDragIndex: -1
    property int gridRefreshToken: 0
    property int inlineEditBlockId: -1
    property string inlineEditText: ""
    property real inlineEditBlockX: 0.0
    property real inlineEditBlockY: 0.0
    property real inlineEditBlockW: 0.0
    property real inlineEditBlockH: 0.0
    readonly property var gridDisplayPoints: {
        root.gridRefreshToken
        root.gridDragIndex
        root.gridPreviewPoints
        if (root.gridDragIndex >= 0 && root.gridPreviewPoints.length > 0)
            return MainWindow.gridDisplayPointsForPoints(root.gridPreviewPoints)
        return MainWindow.selectedGridDisplayPoints
    }
    readonly property var gridMeshLines: {
        root.gridRefreshToken
        root.gridDragIndex
        root.gridPreviewPoints
        if (root.gridDragIndex >= 0 && root.gridPreviewPoints.length > 0)
            return MainWindow.gridMeshLinesForPoints(root.gridPreviewPoints)
        return MainWindow.selectedGridMeshLines
    }

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    // ── page image layers ─────────────────────────────────────
    Image {
        id: baseImage
        x: root.panX
        y: root.panY
        width: root.pageWidth * root.zoom
        height: root.pageHeight * root.zoom
        source: root.baseImageUrl
        asynchronous: true
        cache: false
        mipmap: true
        smooth: true
        fillMode: Image.Stretch
        visible: root.pageWidth > 0 && source !== ""
    }

    // Original compare overlay: opacity comes from BottomBar originalSlider.
    Image {
        id: originalImage
        x: root.panX
        y: root.panY
        width: root.pageWidth * root.zoom
        height: root.pageHeight * root.zoom
        source: root.originalImageUrl
        opacity: root.originalOpacity
        asynchronous: true
        cache: false
        mipmap: true
        smooth: true
        fillMode: Image.Stretch
        visible: root.pageWidth > 0 && source !== "" && opacity > 0.0
    }

    // Mask overlay: tinted image://mask provider, opacity from mask slider.
    Image {
        id: maskImage
        objectName: "maskImage"
        x: root.panX
        y: root.panY
        width: root.pageWidth * root.zoom
        height: root.pageHeight * root.zoom
        source: root.maskOverlayVisible ? MainWindow.maskImageUrl : ""
        opacity: MainWindow.maskOpacity / 100.0
        asynchronous: true
        cache: false
        smooth: true
        fillMode: Image.Stretch
        visible: root.maskOverlayVisible
    }

    // Interactive inpaint busy badge (worker runs outside the QML process).
    Rectangle {
        id: inpaintBusyBanner
        objectName: "inpaintBusyBanner"
        visible: MainWindow.inpaintBusy
        anchors.top: parent.top
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.topMargin: Theme.space3
        width: inpaintBusyText.implicitWidth + 2 * Theme.space3
        height: inpaintBusyText.implicitHeight + 2 * Theme.space1
        radius: Theme.radiusMd
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.accent
        opacity: 0.95
        z: 60

        Text {
            id: inpaintBusyText
            anchors.centerIn: parent
            text: qsTranslate("DrawingPanel", "Inpainting...")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
        }
    }

    BlockOverlay {
        id: overlay
        anchors.fill: parent
        zoom: root.zoom
        panX: root.panX
        panY: root.panY
        imageWidth: root.pageWidth
        imageHeight: root.pageHeight
        dragDx: root.dragDx
        dragDy: root.dragDy
        textOpacity: root.textOpacity
        showContent: MainWindow.showBlocks
        showOutlines: MainWindow.textBlockMode
        previewActive: root.resizingBlock && root.resizePreviewActive
        previewBlockId: root.resizeBlockId
        previewX: root.previewX
        previewY: root.previewY
        previewW: root.previewW
        previewH: root.previewH
        editingBlockId: root.inlineEditBlockId
        bubbleEditBlockId: root.bubbleEditActive ? MainWindow.singleSelectedBlockId : -1
    }

    // Live paint preview (stroke / rectangle / brush cursor outline).
    Canvas {
        id: maskPreviewCanvas
        objectName: "maskPreviewCanvas"
        anchors.fill: parent
        visible: root.maskPreviewActive || (root.strokeTool && root.maskHover && !root.panning)
        antialiasing: true

        onPaint: {
            var ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            var alpha = Math.max(0.35, MainWindow.maskOpacity / 100.0)
            if (root.maskPreviewActive) {
                ctx.globalAlpha = alpha
                ctx.fillStyle = root.maskColor
                ctx.strokeStyle = root.maskColor
                if (root.maskPreviewRect) {
                    var rx = Math.min(root.maskRectStartX, root.maskRectEndX)
                    var ry = Math.min(root.maskRectStartY, root.maskRectEndY)
                    var rw = Math.abs(root.maskRectEndX - root.maskRectStartX)
                    var rh = Math.abs(root.maskRectEndY - root.maskRectStartY)
                    ctx.fillRect(
                        root.panX + rx * root.zoom,
                        root.panY + ry * root.zoom,
                        rw * root.zoom,
                        rh * root.zoom
                    )
                } else if (root.maskPreviewPoints.length > 0) {
                    var pts = root.maskPreviewPoints
                    var lw = Math.max(1.0, root.brushSize * root.zoom)
                    ctx.lineWidth = lw
                    ctx.lineCap = root.brushShape === "rect" ? "square" : "round"
                    ctx.lineJoin = root.brushShape === "rect" ? "miter" : "round"
                    if (pts.length === 1) {
                        var sx0 = root.panX + pts[0][0] * root.zoom
                        var sy0 = root.panY + pts[0][1] * root.zoom
                        if (root.brushShape === "rect") {
                            ctx.fillRect(sx0 - lw / 2.0, sy0 - lw / 2.0, lw, lw)
                        } else {
                            ctx.beginPath()
                            ctx.arc(sx0, sy0, lw / 2.0, 0, Math.PI * 2.0)
                            ctx.fill()
                        }
                    } else {
                        ctx.beginPath()
                        ctx.moveTo(
                            root.panX + pts[0][0] * root.zoom,
                            root.panY + pts[0][1] * root.zoom
                        )
                        for (var i = 1; i < pts.length; ++i) {
                            ctx.lineTo(
                                root.panX + pts[i][0] * root.zoom,
                                root.panY + pts[i][1] * root.zoom
                            )
                        }
                        ctx.stroke()
                    }
                }
            }
            if ((root.strokeTool || (root.drawingActive && root.drawingTool === "rect"))
                    && root.maskHover && !root.panning) {
                var radius = Math.max(2.0, root.brushSize * root.zoom / 2.0)
                ctx.globalAlpha = 0.9
                ctx.strokeStyle = root.maskColor
                ctx.lineWidth = 1.0
                ctx.beginPath()
                if (root.brushShape === "rect" && root.drawingTool !== "rect") {
                    ctx.rect(root.maskHoverX - radius, root.maskHoverY - radius, radius * 2.0, radius * 2.0)
                } else {
                    ctx.arc(root.maskHoverX, root.maskHoverY, radius, 0, Math.PI * 2.0)
                }
                ctx.stroke()
            }
            ctx.globalAlpha = 1.0
        }
    }

    // Rubber-band box selection rectangle (screen coordinates).
    Rectangle {
        x: Math.min(root.rubberStartX, root.rubberEndX) * root.zoom + root.panX
        y: Math.min(root.rubberStartY, root.rubberEndY) * root.zoom + root.panY
        width: Math.abs(root.rubberEndX - root.rubberStartX) * root.zoom
        height: Math.abs(root.rubberEndY - root.rubberStartY) * root.zoom
        color: Theme.accentSoft
        border.width: 1
        border.color: Theme.accent
        visible: root.rubberBandActive && root.rubberMoved
    }

    // Region re-detect drag rectangle (page coordinates, screen transform).
    Rectangle {
        objectName: "redetectRect"
        x: Math.min(root.redetectStartX, root.redetectEndX) * root.zoom + root.panX
        y: Math.min(root.redetectStartY, root.redetectEndY) * root.zoom + root.panY
        width: Math.abs(root.redetectEndX - root.redetectStartX) * root.zoom
        height: Math.abs(root.redetectEndY - root.redetectStartY) * root.zoom
        color: Theme.accentSoft
        border.width: 1
        border.color: Theme.accent
        visible: root.redetectDragActive
        z: 3
    }

    // Whole-book align overlay: ghost previews below the draggable guide line.
    Item {
        id: alignOverlay
        objectName: "alignOverlay"
        anchors.fill: parent
        visible: root.alignModeActive
        z: 6

        Repeater {
            model: root.alignModeActive ? root.alignGhosts : []

            delegate: Rectangle {
                required property var modelData
                x: root.panX + Number(modelData[0]) * root.zoom
                y: root.panY + Number(modelData[1]) * root.zoom
                width: Number(modelData[2]) * root.zoom
                height: Number(modelData[3]) * root.zoom
                color: Theme.withAlpha(Theme.accent, 0.18)
                border.width: Theme.spaceHalf * 0.5
                border.color: Theme.withAlpha(Theme.accent, 0.55)
            }
        }

        Shape {
            id: alignGuide
            objectName: "alignGuide"
            anchors.fill: parent
            visible: root.alignModeActive && root.pageWidth > 0 && root.pageHeight > 0
            z: 1

            ShapePath {
                strokeColor: Theme.accent
                strokeWidth: Theme.spaceHalf * 0.5
                strokeStyle: ShapePath.DashLine
                dashPattern: [4.0, 2.0]
                fillColor: "transparent"
                startX: root.alignAxis === "y"
                        ? 0
                        : root.panX + root.alignTarget * root.zoom
                startY: root.alignAxis === "y"
                        ? root.panY + root.alignTarget * root.zoom
                        : 0
                PathLine {
                    x: root.alignAxis === "y"
                       ? root.width
                       : root.panX + root.alignTarget * root.zoom
                    y: root.alignAxis === "y"
                       ? root.panY + root.alignTarget * root.zoom
                       : root.height
                }
            }
        }
    }

    readonly property bool rubberMoved: {
        if (!root.rubberBandActive)
            return false
        const dx = Math.abs(root.rubberEndX - root.rubberStartX) * root.zoom
        const dy = Math.abs(root.rubberEndY - root.rubberStartY) * root.zoom
        return Math.sqrt(dx * dx + dy * dy) >= root.dragThreshold
    }

    Text {
        anchors.centerIn: parent
        visible: root.pageCount === 0
        width: Math.min(parent.width - Theme.space8, Theme.comboWidthMedium)
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        text: qsTranslate("Canvas", "Drop images here or open a folder to start")
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeBody
        color: Theme.textMuted
    }

    // Overflow-mode overlay (legacy Canvas.drawForeground): dims everything
    // outside the page rect and marks the page boundary in red.
    Item {
        id: overflowOverlay
        objectName: "overflowOverlay"
        anchors.fill: parent
        visible: MainWindow.overflowMode && root.pageWidth > 0 && root.pageHeight > 0
        z: 4

        readonly property real imgX: root.panX
        readonly property real imgY: root.panY
        readonly property real imgW: root.pageWidth * root.zoom
        readonly property real imgH: root.pageHeight * root.zoom
        readonly property real clampedLeft: Math.max(0, Math.min(root.width, imgX))
        readonly property real clampedRight: Math.max(0, Math.min(root.width, imgX + imgW))
        readonly property real clampedTop: Math.max(0, Math.min(root.height, imgY))
        readonly property real clampedBottom: Math.max(0, Math.min(root.height, imgY + imgH))

        Rectangle {
            x: 0
            y: 0
            width: overflowOverlay.width
            height: overflowOverlay.clampedTop
            color: "#3c000000"
        }
        Rectangle {
            x: 0
            y: overflowOverlay.clampedBottom
            width: overflowOverlay.width
            height: Math.max(0, overflowOverlay.height - overflowOverlay.clampedBottom)
            color: "#3c000000"
        }
        Rectangle {
            x: 0
            y: overflowOverlay.clampedTop
            width: overflowOverlay.clampedLeft
            height: Math.max(0, overflowOverlay.clampedBottom - overflowOverlay.clampedTop)
            color: "#3c000000"
        }
        Rectangle {
            x: overflowOverlay.clampedRight
            y: overflowOverlay.clampedTop
            width: Math.max(0, overflowOverlay.width - overflowOverlay.clampedRight)
            height: Math.max(0, overflowOverlay.clampedBottom - overflowOverlay.clampedTop)
            color: "#3c000000"
        }
        Rectangle {
            x: overflowOverlay.imgX
            y: overflowOverlay.imgY
            width: overflowOverlay.imgW
            height: overflowOverlay.imgH
            color: "transparent"
            border.width: 1
            border.color: "#c8ff3c3c"
        }
    }

    // Transient zoom toast (legacy Canvas.onScaleFactorChanged -> toast
    // "69%" bottom-center, 1200ms, key="scale-factor").
    Rectangle {
        id: zoomToast
        objectName: "canvasZoomToast"
        property bool active: false
        visible: opacity > 0.0
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 16
        height: zoomToastText.implicitHeight + 14
        width: zoomToastText.implicitWidth + 36
        radius: 8
        color: "#be141414"
        opacity: active ? 1.0 : 0.0
        z: 70

        Behavior on opacity {
            enabled: Theme.animationEnabled
            NumberAnimation {
                duration: zoomToast.active ? 150 : 300
                easing.type: Easing.InOutQuad
            }
        }

        Text {
            id: zoomToastText
            anchors.centerIn: parent
            text: Math.round(root.zoom * 100) + "%"
            font.family: Theme.fontFamily
            font.pixelSize: 15
            color: "#ffffff"
        }
    }

    Timer {
        id: zoomToastTimer
        interval: 1200
        repeat: false
        onTriggered: zoomToast.active = false
    }

    onZoomChanged: {
        if (!(root.pageWidth > 0 && root.pageHeight > 0))
            return
        zoomToast.active = true
        zoomToastTimer.restart()
    }

    // ── mouse / wheel interaction ─────────────────────────────
    MouseArea {
        id: canvasMouse
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.MiddleButton | Qt.RightButton
        cursorShape: root.panning ? Qt.ClosedHandCursor
                   : (root.alignModeActive || root.drawingActive || root.redetectMode)
                     ? Qt.CrossCursor
                   : Qt.ArrowCursor

        onPressed: function(mouse) {
            root.cancelPendingFit()
            if (mouse.button === Qt.RightButton)
                root.contextMenuPressHandled = false
            if (root.pageWidth > 0 && MainWindow.textEditMode && !root.paintMode) {
                MainWindow.setCanvasCursorPos(
                    (mouse.x - root.panX) / root.zoom,
                    (mouse.y - root.panY) / root.zoom)
            }
            if (root.inlineEditBlockId >= 0)
                root.endInlineEdit()
            if (root.alignModeActive) {
                if (mouse.button === Qt.LeftButton && root.pageWidth > 0) {
                    const alignX = (mouse.x - root.panX) / root.zoom
                    const alignY = (mouse.y - root.panY) / root.zoom
                    if (root.alignHitGuide(alignX, alignY)) {
                        root.alignDragging = true
                        mouse.accepted = true
                        return
                    }
                    const picked = MainWindow.hitTestBlock(alignX, alignY)
                    if (picked >= 0) {
                        MainWindow.pickAlignBlock(picked)
                        mouse.accepted = true
                        return
                    }
                    const value = Math.round(
                        root.alignAxis === "y" ? alignY : alignX)
                    MainWindow.updateAlignTarget(value)
                    root.alignDragging = true
                }
                mouse.accepted = true
                return
            }
            if (mouse.button === Qt.MiddleButton) {
                root.panning = true
                root.pressX = mouse.x
                root.pressY = mouse.y
                root.startPanX = root.panX
                root.startPanY = root.panY
                mouse.accepted = true
                return
            }
            if (root.pageWidth <= 0)
                return
            if (mouse.button === Qt.LeftButton && MainWindow.colorSampleMode) {
                const sampleX = (mouse.x - root.panX) / root.zoom
                const sampleY = (mouse.y - root.panY) / root.zoom
                MainWindow.samplePaletteAt(sampleX, sampleY)
                mouse.accepted = true
                return
            }
            if (root.bubbleEditActive && mouse.button === Qt.RightButton) {
                const menuX = (mouse.x - root.panX) / root.zoom
                const menuY = (mouse.y - root.panY) / root.zoom
                const tolerance = root.bubbleCurveHitTolerance
                    / Math.max(0.0001, root.zoom)
                if (!root.bubbleHitHandle(mouse.x, mouse.y)
                        && MainWindow.bubbleEditCurveHit(menuX, menuY, tolerance)) {
                    root.bubbleMenuPageX = menuX
                    root.bubbleMenuPageY = menuY
                    root.contextMenuPressHandled = true
                    bubbleContextMenu.popup(root, mouse.x, mouse.y)
                    mouse.accepted = true
                    return
                }
            }
            if (root.paintMode) {
                if (root.drawingTool === "hand") {
                    if (mouse.button === Qt.LeftButton) {
                        root.panning = true
                        root.pressX = mouse.x
                        root.pressY = mouse.y
                        root.startPanX = root.panX
                        root.startPanY = root.panY
                        mouse.accepted = true
                    }
                    return
                }
                if (!root.drawingActive)
                    return
                if (mouse.button === Qt.LeftButton || mouse.button === Qt.RightButton) {
                    const erase = mouse.button === Qt.RightButton || root.drawingTool === "eraser"
                    if (root.drawingTool === "rect") {
                        root.beginMaskRect(mouse, erase)
                    } else if (root.strokeTool) {
                        root.beginMaskStroke(mouse, erase)
                    }
                    mouse.accepted = true
                }
                return
            }
            if (mouse.button !== Qt.LeftButton)
                return
            if (!MainWindow.textEditMode)
                return

            if (root.redetectMode) {
                const startPoint = root.clampedPagePoint(mouse.x, mouse.y)
                root.redetectDragActive = true
                root.redetectStartX = startPoint[0]
                root.redetectStartY = startPoint[1]
                root.redetectEndX = startPoint[0]
                root.redetectEndY = startPoint[1]
                root.pressX = mouse.x
                root.pressY = mouse.y
                mouse.accepted = true
                return
            }

            const px = (mouse.x - root.panX) / root.zoom
            const py = (mouse.y - root.panY) / root.zoom
            if (root.bubbleEditActive && !root.bubbleHitHandle(mouse.x, mouse.y)) {
                const tolerance = root.bubbleCurveHitTolerance
                    / Math.max(0.0001, root.zoom)
                if (MainWindow.bubbleEditCurveHit(px, py, tolerance)) {
                    MainWindow.bubbleEditClearSelection()
                    mouse.accepted = true
                    return
                }
            }
            const additive = (mouse.modifiers & Qt.ControlModifier) !== 0

            root.pressX = mouse.x
            root.pressY = mouse.y
            root.pressBlockId = -1
            root.draggingBlock = false
            root.dragMoved = false
            root.dragDx = 0
            root.dragDy = 0
            root.rubberBandActive = false
            root.resizingBlock = false
            root.resizePreviewActive = false

            // Resize handles of the single selected block take priority.
            const handle = root.handleAt(mouse.x, mouse.y)
            if (handle >= 0) {
                const id = MainWindow.singleSelectedBlockId
                const rect = MainWindow.blockRect(id)
                if (rect && rect.length >= 4) {
                    if ((mouse.modifiers & Qt.ControlModifier) !== 0) {
                        MainWindow.clickBlock(id, true)
                        mouse.accepted = true
                        return
                    }
                    root.resizingBlock = true
                    root.resizeBlockId = id
                    root.resizeHandle = handle
                    root.resizeStartX = rect[0]
                    root.resizeStartY = rect[1]
                    root.resizeStartW = rect[2]
                    root.resizeStartH = rect[3]
                    root.previewX = rect[0]
                    root.previewY = rect[1]
                    root.previewW = rect[2]
                    root.previewH = rect[3]
                    root.pressBlockId = id
                    mouse.accepted = true
                    return
                }
            }

            const hit = MainWindow.hitTestBlock(px, py)
            root.pressBlockId = hit

            if (hit >= 0) {
                root.draggingBlock = MainWindow.clickBlock(hit, additive)
            } else {
                if (!additive)
                    MainWindow.clearBlockSelection()
                root.rubberBandActive = true
                root.rubberAdditive = additive
                root.rubberStartX = px
                root.rubberStartY = py
                root.rubberEndX = px
                root.rubberEndY = py
            }
            mouse.accepted = true
        }

        onPositionChanged: function(mouse) {
            if (root.alignModeActive) {
                if (root.alignDragging && (mouse.buttons & Qt.LeftButton)) {
                    const alignX = (mouse.x - root.panX) / root.zoom
                    const alignY = (mouse.y - root.panY) / root.zoom
                    MainWindow.updateAlignTarget(Math.round(
                        root.alignAxis === "y" ? alignY : alignX))
                }
                return
            }
            if (root.pageWidth > 0 && MainWindow.textEditMode && !root.paintMode) {
                MainWindow.setCanvasCursorPos(
                    (mouse.x - root.panX) / root.zoom,
                    (mouse.y - root.panY) / root.zoom)
            }
            if (root.panning) {
                root.panX = root.startPanX + (mouse.x - root.pressX)
                root.panY = root.startPanY + (mouse.y - root.pressY)
                return
            }
            if (root.redetectDragActive) {
                if (mouse.buttons & Qt.LeftButton) {
                    const point = root.clampedPagePoint(mouse.x, mouse.y)
                    root.redetectEndX = point[0]
                    root.redetectEndY = point[1]
                }
                return
            }
            if (root.drawingActive) {
                root.maskHover = true
                root.maskHoverX = mouse.x
                root.maskHoverY = mouse.y
                if (root.maskPreviewActive) {
                    if (root.maskPreviewRect) {
                        const endPoint = root.clampedPagePoint(mouse.x, mouse.y)
                        root.maskRectEndX = endPoint[0]
                        root.maskRectEndY = endPoint[1]
                    } else {
                        const point = root.clampedPagePoint(mouse.x, mouse.y)
                        const pts = root.maskPreviewPoints.slice()
                        const last = pts.length > 0 ? pts[pts.length - 1] : null
                        const minStep = Math.max(0.5, 1.0 / Math.max(0.01, root.zoom))
                        if (!last || Math.abs(point[0] - last[0]) >= minStep
                                || Math.abs(point[1] - last[1]) >= minStep) {
                            pts.push(point)
                            root.maskPreviewPoints = pts
                        }
                    }
                    maskPreviewCanvas.requestPaint()
                } else {
                    maskPreviewCanvas.requestPaint()
                }
                return
            }
            if (root.resizingBlock && (mouse.buttons & Qt.LeftButton)) {
                const sdx = mouse.x - root.pressX
                const sdy = mouse.y - root.pressY
                const moved = Math.sqrt(sdx * sdx + sdy * sdy) >= root.dragThreshold
                const dx = sdx / root.zoom
                const dy = sdy / root.zoom
                const handle = root.resizeHandle
                const left = handle === 0 || handle === 6 || handle === 7
                const right = handle === 2 || handle === 3 || handle === 4
                const top = handle === 0 || handle === 1 || handle === 2
                const bottom = handle === 4 || handle === 5 || handle === 6
                let nx = root.resizeStartX
                let ny = root.resizeStartY
                let nw = root.resizeStartW
                let nh = root.resizeStartH
                if (left) {
                    nx = Math.min(root.resizeStartX + dx, root.resizeStartX + root.resizeStartW - root.resizeMinSize)
                    nw = root.resizeStartX + root.resizeStartW - nx
                }
                if (right)
                    nw = Math.max(root.resizeMinSize, root.resizeStartW + dx)
                if (top) {
                    ny = Math.min(root.resizeStartY + dy, root.resizeStartY + root.resizeStartH - root.resizeMinSize)
                    nh = root.resizeStartY + root.resizeStartH - ny
                }
                if (bottom)
                    nh = Math.max(root.resizeMinSize, root.resizeStartH + dy)
                root.previewX = nx
                root.previewY = ny
                root.previewW = nw
                root.previewH = nh
                root.resizePreviewActive = moved
                return
            }
            if (mouse.buttons & Qt.LeftButton) {
                const dx = mouse.x - root.pressX
                const dy = mouse.y - root.pressY
                const moved = Math.sqrt(dx * dx + dy * dy) >= root.dragThreshold
                if (root.draggingBlock && root.pressBlockId >= 0) {
                    if (moved)
                        root.dragMoved = true
                    if (root.dragMoved) {
                        root.dragDx = dx / root.zoom
                        root.dragDy = dy / root.zoom
                    }
                } else if (root.rubberBandActive) {
                    root.rubberEndX = (mouse.x - root.panX) / root.zoom
                    root.rubberEndY = (mouse.y - root.panY) / root.zoom
                }
            }
        }

        onReleased: function(mouse) {
            if (root.alignModeActive) {
                if (mouse.button === Qt.LeftButton)
                    root.alignDragging = false
                return
            }
            if (mouse.button === Qt.MiddleButton) {
                root.panning = false
                return
            }
            if (root.panning) {
                root.panning = false
                return
            }
            if (root.maskPreviewActive) {
                root.commitMaskPreview()
                return
            }
            if (root.redetectDragActive) {
                const dx = Math.abs(root.redetectEndX - root.redetectStartX) * root.zoom
                const dy = Math.abs(root.redetectEndY - root.redetectStartY) * root.zoom
                const moved = Math.sqrt(dx * dx + dy * dy) >= root.dragThreshold
                root.redetectDragActive = false
                if (moved) {
                    MainWindow.requestRegionRedetect(
                        root.redetectStartX,
                        root.redetectStartY,
                        root.redetectEndX,
                        root.redetectEndY
                    )
                }
                return
            }
            if (mouse.button === Qt.RightButton) {
                if (!root.contextMenuPressHandled && !root.paintMode
                        && !root.redetectMode && !root.alignModeActive
                        && !Pipeline.isRunning
                        && MainWindow.textEditMode && root.pageWidth > 0) {
                    root.openCanvasContextMenu(mouse.x, mouse.y)
                }
                root.contextMenuPressHandled = false
                return
            }
            if (mouse.button !== Qt.LeftButton)
                return
            if (root.resizingBlock) {
                if (root.resizePreviewActive) {
                    // Single commit point for resize (undo-stack hook).
                    MainWindow.resizeBlock(root.resizeBlockId, root.previewX, root.previewY, root.previewW, root.previewH)
                }
                root.resizingBlock = false
                root.resizePreviewActive = false
                root.resizeHandle = -1
                root.pressBlockId = -1
                return
            }
            if (root.draggingBlock && root.dragMoved) {
                const dx = root.dragDx
                const dy = root.dragDy
                // Single commit point for the future undo stack (one slot call).
                MainWindow.commitBlockMove(dx, dy)
                root.dragDx = 0
                root.dragDy = 0
            } else if (root.rubberBandActive && root.rubberMoved) {
                MainWindow.selectBlocksInRect(
                    root.rubberStartX, root.rubberStartY,
                    root.rubberEndX, root.rubberEndY,
                    root.rubberAdditive)
            }
            root.draggingBlock = false
            root.dragMoved = false
            root.pressBlockId = -1
            root.rubberBandActive = false
        }

        onDoubleClicked: function(mouse) {
            if (mouse.button !== Qt.LeftButton)
                return
            if (root.alignModeActive || root.paintMode || root.redetectMode
                    || !MainWindow.textEditMode)
                return
            const px = (mouse.x - root.panX) / root.zoom
            const py = (mouse.y - root.panY) / root.zoom
            if (root.bubbleEditActive && !root.bubbleHitHandle(mouse.x, mouse.y)) {
                const tolerance = root.bubbleCurveHitTolerance
                    / Math.max(0.0001, root.zoom)
                if (MainWindow.bubbleEditDoubleClickCurve(px, py, tolerance)) {
                    mouse.accepted = true
                    return
                }
            }
            const hit = MainWindow.hitTestBlock(px, py)
            if (hit >= 0) {
                root.beginInlineEdit(hit)
                mouse.accepted = true
            }
        }

        onWheel: function(wheel) {
            root.handleWheel(wheel)
        }

        onExited: {
            root.maskHover = false
            maskPreviewCanvas.requestPaint()
        }

        onCanceled: {
            root.panning = false
            root.draggingBlock = false
            root.dragMoved = false
            root.dragDx = 0
            root.dragDy = 0
            root.rubberBandActive = false
            root.redetectDragActive = false
            root.resizingBlock = false
            root.resizePreviewActive = false
            root.resizeHandle = -1
            root.pressBlockId = -1
            root.clearMaskPreview()
            root.alignDragging = false
        }
    }

    function alignHitGuide(pageX, pageY) {
        if (!root.alignModeActive || root.pageWidth <= 0)
            return false
        const tolerance = root.alignGrabPx / Math.max(0.0001, root.zoom)
        if (root.alignAxis === "y")
            return Math.abs(pageY - root.alignTarget) <= tolerance
        return Math.abs(pageX - root.alignTarget) <= tolerance
    }

    // Inline text editing overlay (legacy TextBlkItem double-click editing).
    Rectangle {
        id: inlineEditFrame
        objectName: "inlineTextEditFrame"
        visible: root.inlineEditBlockId >= 0
        z: 20
        x: root.panX + root.inlineEditBlockX * root.zoom
        y: root.panY + root.inlineEditBlockY * root.zoom
        width: Math.max(Theme.space10, root.inlineEditBlockW * root.zoom)
        height: Math.max(Theme.space10, root.inlineEditBlockH * root.zoom)
        color: Theme.bgCard
        radius: Theme.radiusSm
        border.width: 2
        border.color: Theme.accent

        TextEdit {
            id: inlineEditor
            objectName: "inlineTextEditor"
            anchors.fill: parent
            anchors.margins: Theme.space1
            visible: root.inlineEditBlockId >= 0
            text: root.inlineEditText
            selectByMouse: true
            persistentSelection: false
            clip: true
            wrapMode: TextEdit.Wrap
            textFormat: TextEdit.PlainText
            color: Theme.textPrimary
            selectionColor: Theme.accent
            selectedTextColor: Theme.inverseText
            font.family: MainWindow.selectedFontFamily.length > 0
                         ? MainWindow.selectedFontFamily : Theme.fontFamily
            font.pixelSize: Math.max(8, Math.round(MainWindow.selectedFontSize * root.zoom))
            font.bold: MainWindow.selectedBold
            font.italic: MainWindow.selectedItalic
            horizontalAlignment: MainWindow.selectedAlignment === 1 ? TextEdit.AlignHCenter
                               : MainWindow.selectedAlignment === 2 ? TextEdit.AlignRight
                               : TextEdit.AlignLeft

            onTextChanged: {
                if (root.inlineEditBlockId >= 0
                        && text !== MainWindow.selectedTranslationText) {
                    MainWindow.setSelectedTranslationText(text)
                }
            }
            onActiveFocusChanged: {
                if (!activeFocus && root.inlineEditBlockId >= 0)
                    root.endInlineEdit()
            }
            Keys.onEscapePressed: function(event) {
                root.endInlineEdit()
                event.accepted = true
            }
        }
    }

    // Selected block grid-transform control points (drag commits one undo).
    Item {
        id: gridEditOverlay
        anchors.fill: parent
        z: 5
        visible: root.gridEditActive
        onVisibleChanged: {
            if (visible)
                gridMeshCanvas.requestPaint()
        }

        Canvas {
            id: gridMeshCanvas
            objectName: "gridMeshCanvas"
            anchors.fill: parent
            onMeshLinesChanged: requestPaint()
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            property var meshLines: root.gridMeshLines

            Connections {
                target: root
                function onZoomChanged() { gridMeshCanvas.requestPaint() }
                function onPanXChanged() { gridMeshCanvas.requestPaint() }
                function onPanYChanged() { gridMeshCanvas.requestPaint() }
                function onGridRefreshTokenChanged() { gridMeshCanvas.requestPaint() }
            }

            onPaint: {
                const ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)
                if (!root.gridEditActive || !root.gridMeshLines)
                    return
                const lines = root.gridMeshLines
                ctx.lineWidth = 1.25
                ctx.strokeStyle = "rgba(30,147,229,0.75)"
                for (let l = 0; l < lines.length; ++l) {
                    const line = lines[l]
                    if (!line || line.length < 2)
                        continue
                    ctx.beginPath()
                    for (let i = 0; i < line.length; ++i) {
                        const s = root.gridScreenPosition(line[i])
                        if (i === 0)
                            ctx.moveTo(s[0], s[1])
                        else
                            ctx.lineTo(s[0], s[1])
                    }
                    ctx.stroke()
                }
            }
        }

        Repeater {
            model: MainWindow.selectedGridControlPoints

            delegate: Rectangle {
                id: gridHandle
                required property var modelData
                required property int index
                readonly property var displayPoint: {
                    root.gridRefreshToken
                    root.gridDragIndex
                    root.gridPreviewPoints
                    const points = root.gridDisplayPoints
                    if (points && index < points.length)
                        return points[index]
                    return modelData
                }
                readonly property var screenPos: {
                    root.gridRefreshToken
                    root.zoom
                    root.panX
                    root.panY
                    return root.gridScreenPosition(displayPoint)
                }
                objectName: "gridControlHandle_" + index
                x: screenPos[0] - width / 2
                y: screenPos[1] - height / 2
                width: 11
                height: 11
                radius: width / 2
                color: root.gridDragIndex === index ? Theme.accent : Theme.bgCard
                border.width: 1.5
                border.color: Theme.accent
                z: root.gridDragIndex === index ? 2 : 1

                MouseArea {
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    cursorShape: Qt.SizeAllCursor
                    onPressed: function(mouse) {
                        mouse.accepted = true
                        if (mouse.button === Qt.RightButton) {
                            root.finishGridDrag(false)
                            return
                        }
                        const p = gridHandle.mapToItem(gridEditOverlay, mouse.x, mouse.y)
                        if (!root.beginGridDrag(gridHandle.index, p.x, p.y))
                            return
                        root.updateGridDrag(p.x, p.y)
                    }
                    onPositionChanged: function(mouse) {
                        if (root.gridDragIndex < 0)
                            return
                        const p = gridHandle.mapToItem(gridEditOverlay, mouse.x, mouse.y)
                        root.updateGridDrag(p.x, p.y)
                    }
                    onReleased: function(mouse) {
                        mouse.accepted = true
                        if (mouse.button === Qt.LeftButton)
                            root.finishGridDrag(true)
                    }
                    onCanceled: root.finishGridDrag(false)
                }
            }
        }
    }

    // Bubble anchor / tangent handles and rotation grip for a constrained
    // block (legacy ui/text_engine/bubble_control.py + shape_control.py).
    Item {
        id: bubbleEditOverlay
        objectName: "bubbleEditOverlay"
        anchors.fill: parent
        z: 7
        visible: root.bubbleEditActive && bubbleEditOverlay.edit !== null

        readonly property var edit: root.bubbleEditData

        Repeater {
            model: bubbleEditOverlay.edit ? bubbleEditOverlay.edit.nodeCount : 0

            delegate: Item {
                id: linkDelegate
                required property int index
                readonly property var edit: bubbleEditOverlay.edit
                readonly property var anchorPage: edit && edit.anchors ? edit.anchors[index] : null
                readonly property var inPage: edit && edit.inHandles ? edit.inHandles[index] : null
                readonly property var outPage: edit && edit.outHandles ? edit.outHandles[index] : null
                readonly property bool inVisible: edit && edit.inVisible ? edit.inVisible[index] : false
                readonly property bool outVisible: edit && edit.outVisible ? edit.outVisible[index] : false
                readonly property var anchorScreen: {
                    root.gridRefreshToken
                    root.zoom
                    root.panX
                    root.panY
                    root.draggingBlock
                    root.dragMoved
                    root.dragDx
                    root.dragDy
                    linkDelegate.edit
                    return root.bubbleScreenPoint(linkDelegate.anchorPage)
                }
                readonly property var inScreen: {
                    root.gridRefreshToken
                    root.zoom
                    root.panX
                    root.panY
                    root.draggingBlock
                    root.dragMoved
                    root.dragDx
                    root.dragDy
                    linkDelegate.edit
                    return root.bubbleScreenPoint(linkDelegate.inPage)
                }
                readonly property var outScreen: {
                    root.gridRefreshToken
                    root.zoom
                    root.panX
                    root.panY
                    root.draggingBlock
                    root.dragMoved
                    root.dragDx
                    root.dragDy
                    linkDelegate.edit
                    return root.bubbleScreenPoint(linkDelegate.outPage)
                }

                Rectangle {
                    objectName: "bubbleInLink_" + linkDelegate.index
                    visible: linkDelegate.inVisible
                    x: linkDelegate.anchorScreen[0]
                    y: linkDelegate.anchorScreen[1] - height / 2
                    width: Math.hypot(
                        linkDelegate.inScreen[0] - linkDelegate.anchorScreen[0],
                        linkDelegate.inScreen[1] - linkDelegate.anchorScreen[1])
                    height: root.bubbleLinkWidth
                    transformOrigin: Item.Left
                    rotation: Math.atan2(
                        linkDelegate.inScreen[1] - linkDelegate.anchorScreen[1],
                        linkDelegate.inScreen[0] - linkDelegate.anchorScreen[0])
                        * 180.0 / Math.PI
                    color: Theme.withAlpha(Theme.accentDetect, 0.63)
                    antialiasing: true
                    z: 1
                }

                Rectangle {
                    objectName: "bubbleOutLink_" + linkDelegate.index
                    visible: linkDelegate.outVisible
                    x: linkDelegate.anchorScreen[0]
                    y: linkDelegate.anchorScreen[1] - height / 2
                    width: Math.hypot(
                        linkDelegate.outScreen[0] - linkDelegate.anchorScreen[0],
                        linkDelegate.outScreen[1] - linkDelegate.anchorScreen[1])
                    height: root.bubbleLinkWidth
                    transformOrigin: Item.Left
                    rotation: Math.atan2(
                        linkDelegate.outScreen[1] - linkDelegate.anchorScreen[1],
                        linkDelegate.outScreen[0] - linkDelegate.anchorScreen[0])
                        * 180.0 / Math.PI
                    color: Theme.withAlpha(Theme.accentDetect, 0.63)
                    antialiasing: true
                    z: 1
                }
            }
        }

        Repeater {
            model: bubbleEditOverlay.edit ? bubbleEditOverlay.edit.nodeCount : 0

            delegate: Item {
                id: nodeDelegate
                required property int index
                readonly property var edit: bubbleEditOverlay.edit
                readonly property var anchorPage: edit && edit.anchors ? edit.anchors[index] : null
                readonly property var inPage: edit && edit.inHandles ? edit.inHandles[index] : null
                readonly property var outPage: edit && edit.outHandles ? edit.outHandles[index] : null
                readonly property bool nodeSelected: edit && edit.selectedFlags
                    ? Boolean(edit.selectedFlags[index]) : false
                readonly property bool inVisible: edit && edit.inVisible
                    ? Boolean(edit.inVisible[index]) : false
                readonly property bool outVisible: edit && edit.outVisible
                    ? Boolean(edit.outVisible[index]) : false
                readonly property var anchorScreen: {
                    root.gridRefreshToken
                    root.zoom
                    root.panX
                    root.panY
                    root.draggingBlock
                    root.dragMoved
                    root.dragDx
                    root.dragDy
                    nodeDelegate.edit
                    return root.bubbleScreenPoint(nodeDelegate.anchorPage)
                }
                readonly property var inScreen: {
                    root.gridRefreshToken
                    root.zoom
                    root.panX
                    root.panY
                    root.draggingBlock
                    root.dragMoved
                    root.dragDx
                    root.dragDy
                    nodeDelegate.edit
                    return root.bubbleScreenPoint(nodeDelegate.inPage)
                }
                readonly property var outScreen: {
                    root.gridRefreshToken
                    root.zoom
                    root.panX
                    root.panY
                    root.draggingBlock
                    root.dragMoved
                    root.dragDx
                    root.dragDy
                    nodeDelegate.edit
                    return root.bubbleScreenPoint(nodeDelegate.outPage)
                }

                Rectangle {
                    id: inHandle
                    objectName: "bubbleInHandle_" + nodeDelegate.index
                    visible: nodeDelegate.inVisible
                    x: nodeDelegate.inScreen[0] - width / 2
                    y: nodeDelegate.inScreen[1] - height / 2
                    width: root.bubbleTangentSize
                    height: width
                    radius: width / 2
                    color: Theme.bgCard
                    border.width: root.bubbleHandleBorder
                    border.color: Theme.accentDetect
                    z: 2

                    MouseArea {
                        id: inHandleArea
                        anchors.fill: parent
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        cursorShape: Qt.CrossCursor
                        preventStealing: true
                        onPressed: function(mouse) {
                            mouse.accepted = true
                            if (mouse.button === Qt.RightButton) {
                                MainWindow.bubbleEditSelectAnchor(nodeDelegate.index, false)
                                const p = inHandleArea.mapToItem(root, mouse.x, mouse.y)
                                const page = root.bubblePagePoint(p.x, p.y)
                                root.bubbleMenuPageX = page[0]
                                root.bubbleMenuPageY = page[1]
                                root.openBubbleContextMenu(p.x, p.y)
                                return
                            }
                            const p = inHandleArea.mapToItem(bubbleEditOverlay, mouse.x, mouse.y)
                            const page = root.bubblePagePoint(p.x, p.y)
                            MainWindow.bubbleEditPress(
                                nodeDelegate.index,
                                1,
                                page[0],
                                page[1],
                                (mouse.modifiers & Qt.ShiftModifier) !== 0,
                                (mouse.modifiers & Qt.AltModifier) !== 0)
                        }
                        onPositionChanged: function(mouse) {
                            if (!(mouse.buttons & Qt.LeftButton))
                                return
                            const p = inHandleArea.mapToItem(bubbleEditOverlay, mouse.x, mouse.y)
                            const page = root.bubblePagePoint(p.x, p.y)
                            MainWindow.bubbleEditMove(
                                page[0],
                                page[1],
                                (mouse.modifiers & Qt.ShiftModifier) !== 0,
                                (mouse.modifiers & Qt.AltModifier) !== 0)
                        }
                        onReleased: function(mouse) {
                            mouse.accepted = true
                            if (mouse.button === Qt.LeftButton)
                                MainWindow.bubbleEditRelease()
                        }
                        onDoubleClicked: function(mouse) {
                            mouse.accepted = true
                        }
                        onCanceled: MainWindow.bubbleEditCancel()
                    }
                }

                Rectangle {
                    id: outHandle
                    objectName: "bubbleOutHandle_" + nodeDelegate.index
                    visible: nodeDelegate.outVisible
                    x: nodeDelegate.outScreen[0] - width / 2
                    y: nodeDelegate.outScreen[1] - height / 2
                    width: root.bubbleTangentSize
                    height: width
                    radius: width / 2
                    color: Theme.bgCard
                    border.width: root.bubbleHandleBorder
                    border.color: Theme.accentDetect
                    z: 2

                    MouseArea {
                        id: outHandleArea
                        anchors.fill: parent
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        cursorShape: Qt.CrossCursor
                        preventStealing: true
                        onPressed: function(mouse) {
                            mouse.accepted = true
                            if (mouse.button === Qt.RightButton) {
                                MainWindow.bubbleEditSelectAnchor(nodeDelegate.index, false)
                                const p = outHandleArea.mapToItem(root, mouse.x, mouse.y)
                                const page = root.bubblePagePoint(p.x, p.y)
                                root.bubbleMenuPageX = page[0]
                                root.bubbleMenuPageY = page[1]
                                root.openBubbleContextMenu(p.x, p.y)
                                return
                            }
                            const p = outHandleArea.mapToItem(bubbleEditOverlay, mouse.x, mouse.y)
                            const page = root.bubblePagePoint(p.x, p.y)
                            MainWindow.bubbleEditPress(
                                nodeDelegate.index,
                                2,
                                page[0],
                                page[1],
                                (mouse.modifiers & Qt.ShiftModifier) !== 0,
                                (mouse.modifiers & Qt.AltModifier) !== 0)
                        }
                        onPositionChanged: function(mouse) {
                            if (!(mouse.buttons & Qt.LeftButton))
                                return
                            const p = outHandleArea.mapToItem(bubbleEditOverlay, mouse.x, mouse.y)
                            const page = root.bubblePagePoint(p.x, p.y)
                            MainWindow.bubbleEditMove(
                                page[0],
                                page[1],
                                (mouse.modifiers & Qt.ShiftModifier) !== 0,
                                (mouse.modifiers & Qt.AltModifier) !== 0)
                        }
                        onReleased: function(mouse) {
                            mouse.accepted = true
                            if (mouse.button === Qt.LeftButton)
                                MainWindow.bubbleEditRelease()
                        }
                        onDoubleClicked: function(mouse) {
                            mouse.accepted = true
                        }
                        onCanceled: MainWindow.bubbleEditCancel()
                    }
                }

                Rectangle {
                    id: anchorHandle
                    objectName: "bubbleAnchorHandle_" + nodeDelegate.index
                    x: nodeDelegate.anchorScreen[0] - width / 2
                    y: nodeDelegate.anchorScreen[1] - height / 2
                    width: root.bubbleAnchorSize
                    height: width
                    color: nodeDelegate.nodeSelected ? Theme.accentDetect : Theme.bgCard
                    border.width: root.bubbleHandleBorder
                    border.color: Theme.accentDetect
                    z: 3

                    MouseArea {
                        id: anchorArea
                        anchors.fill: parent
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        cursorShape: Qt.CrossCursor
                        preventStealing: true
                        onPressed: function(mouse) {
                            mouse.accepted = true
                            if (mouse.button === Qt.RightButton) {
                                MainWindow.bubbleEditSelectAnchor(nodeDelegate.index, false)
                                const p = anchorArea.mapToItem(root, mouse.x, mouse.y)
                                const page = root.bubblePagePoint(p.x, p.y)
                                root.bubbleMenuPageX = page[0]
                                root.bubbleMenuPageY = page[1]
                                root.openBubbleContextMenu(p.x, p.y)
                                return
                            }
                            const p = anchorArea.mapToItem(bubbleEditOverlay, mouse.x, mouse.y)
                            const page = root.bubblePagePoint(p.x, p.y)
                            MainWindow.bubbleEditPress(
                                nodeDelegate.index,
                                0,
                                page[0],
                                page[1],
                                (mouse.modifiers & Qt.ShiftModifier) !== 0,
                                (mouse.modifiers & Qt.AltModifier) !== 0)
                        }
                        onPositionChanged: function(mouse) {
                            if (!(mouse.buttons & Qt.LeftButton))
                                return
                            const p = anchorArea.mapToItem(bubbleEditOverlay, mouse.x, mouse.y)
                            const page = root.bubblePagePoint(p.x, p.y)
                            MainWindow.bubbleEditMove(
                                page[0],
                                page[1],
                                (mouse.modifiers & Qt.ShiftModifier) !== 0,
                                (mouse.modifiers & Qt.AltModifier) !== 0)
                        }
                        onReleased: function(mouse) {
                            mouse.accepted = true
                            if (mouse.button === Qt.LeftButton)
                                MainWindow.bubbleEditRelease()
                        }
                        onDoubleClicked: function(mouse) {
                            mouse.accepted = true
                            MainWindow.bubbleEditCancel()
                            MainWindow.bubbleEditDoubleClickAnchor(nodeDelegate.index)
                        }
                        onCanceled: MainWindow.bubbleEditCancel()
                    }
                }
            }
        }

        Item {
            id: bubbleRotationGroup
            objectName: "bubbleRotationGroup"
            readonly property var edit: bubbleEditOverlay.edit
            readonly property var stem: {
                root.gridRefreshToken
                root.zoom
                root.panX
                root.panY
                root.width
                root.height
                root.draggingBlock
                root.dragMoved
                root.dragDx
                root.dragDy
                root.rotationStemFreeze
                bubbleEditOverlay.edit
                if (bubbleEditOverlay.edit)
                    bubbleEditOverlay.edit.angle
                return root.bubbleRotationStemScreen()
            }
            readonly property real baseX: stem && stem.length >= 4 ? stem[0] : 0.0
            readonly property real baseY: stem && stem.length >= 4 ? stem[1] : 0.0
            readonly property real tipX: stem && stem.length >= 4 ? stem[2] : 0.0
            readonly property real tipY: stem && stem.length >= 4 ? stem[3] : 0.0
            visible: bubbleEditOverlay.edit !== null
                     && bubbleEditOverlay.edit.rotationBase !== undefined
                     && stem !== null && stem.length >= 4

            Rectangle {
                id: bubbleRotationStem
                objectName: "bubbleRotationStem"
                x: bubbleRotationGroup.baseX
                y: bubbleRotationGroup.baseY - height / 2
                width: root.bubbleStemLength
                height: root.bubbleLinkWidth
                transformOrigin: Item.Left
                rotation: Math.atan2(
                    bubbleRotationGroup.tipY - bubbleRotationGroup.baseY,
                    bubbleRotationGroup.tipX - bubbleRotationGroup.baseX)
                    * 180.0 / Math.PI
                color: Theme.withAlpha(Theme.accentDetect, 0.63)
                antialiasing: true
                z: 1
            }

            Rectangle {
                id: bubbleRotationHandle
                objectName: "bubbleRotationHandle"
                x: bubbleRotationGroup.tipX - width / 2
                y: bubbleRotationGroup.tipY - height / 2
                width: root.bubbleRotationSize
                height: width
                radius: width / 2
                color: Theme.bgCard
                border.width: root.bubbleRotationBorder
                border.color: Theme.accentDetect
                z: 2

                Rectangle {
                    anchors.centerIn: parent
                    width: Theme.spaceHalf
                    height: width
                    radius: width / 2
                    color: Theme.accentDetect
                }

                MouseArea {
                    id: rotationArea
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton
                    cursorShape: Qt.OpenHandCursor
                    preventStealing: true
                    onPressed: function(mouse) {
                        mouse.accepted = true
                        if ((mouse.modifiers & Qt.ControlModifier) !== 0) {
                            if (bubbleEditOverlay.edit)
                                MainWindow.clickBlock(bubbleEditOverlay.edit.blockId, true)
                            return
                        }
                        root.freezeRotationStem()
                        const p = rotationArea.mapToItem(bubbleEditOverlay, mouse.x, mouse.y)
                        const page = root.bubblePagePoint(p.x, p.y)
                        MainWindow.bubbleEditRotationPress(page[0], page[1])
                    }
                    onPositionChanged: function(mouse) {
                        if (!(mouse.buttons & Qt.LeftButton))
                            return
                        const p = rotationArea.mapToItem(bubbleEditOverlay, mouse.x, mouse.y)
                        const page = root.bubblePagePoint(p.x, p.y)
                        MainWindow.bubbleEditRotationMove(page[0], page[1])
                    }
                    onReleased: function(mouse) {
                        mouse.accepted = true
                        root.rotationStemFreeze = null
                        if (mouse.button === Qt.LeftButton)
                            MainWindow.bubbleEditRotationRelease()
                    }
                    onCanceled: {
                        root.rotationStemFreeze = null
                        MainWindow.bubbleEditCancel()
                    }
                }
            }
        }

        Rectangle {
            id: bubbleAngleLabel
            objectName: "bubbleAngleLabel"
            visible: bubbleEditOverlay.edit !== null && bubbleEditOverlay.edit.rotating
            readonly property real tipX: bubbleRotationGroup.tipX
            readonly property real tipY: bubbleRotationGroup.tipY
            x: Math.max(0, Math.min(root.width - width,
                tipX + Theme.space2))
            y: Math.max(0, Math.min(root.height - height,
                tipY - height - Theme.space2))
            width: bubbleAngleText.implicitWidth + Theme.space2
            height: bubbleAngleText.implicitHeight + Theme.spaceHalf
            radius: Theme.radiusSm
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            z: 4

            Text {
                id: bubbleAngleText
                anchors.centerIn: parent
                text: (bubbleEditOverlay.edit
                       ? Number(bubbleEditOverlay.edit.angle).toFixed(1) : "0.0") + "°"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textPrimary
            }
        }
    }

    // Right-click canvas menu (legacy ui/context_menu_config.py).  Items are
    // declared once and re-ordered from pcfg.context_menu_order on each open;
    // separators are reused in order.
    ShellMenu {
        id: canvasContextMenu
        objectName: "canvasContextMenu"

        ShellMenuItem {
            id: ctxCopy
            objectName: "canvasCtx_copy"
            text: qsTranslate("Canvas", "Copy")
            shortcut: "Ctrl+C"
            enabled: MainWindow.selectedBlockCount > 0
            onTriggered: MainWindow.runContextMenuCommand("copy")
        }
        ShellMenuItem {
            id: ctxPaste
            objectName: "canvasCtx_paste"
            text: qsTranslate("Canvas", "Paste")
            shortcut: "Ctrl+V"
            onTriggered: MainWindow.runContextMenuCommand("paste")
        }
        ShellMenuItem {
            id: ctxDelete
            objectName: "canvasCtx_delete"
            text: qsTranslate("Canvas", "Delete")
            shortcut: "Ctrl+D"
            enabled: MainWindow.selectedBlockCount > 0
            onTriggered: MainWindow.runContextMenuCommand("delete")
        }
        ShellMenuItem {
            id: ctxDeleteMask
            objectName: "canvasCtx_delete_mask"
            text: qsTranslate("Canvas", "Delete mask")
            enabled: MainWindow.selectedBlockCount > 0
            onTriggered: MainWindow.runContextMenuCommand("delete_mask")
        }
        ShellMenuItem {
            id: ctxCopySrc
            objectName: "canvasCtx_copy_src"
            text: qsTranslate("Canvas", "Copy source text")
            shortcut: "Ctrl+Shift+C"
            onTriggered: MainWindow.runContextMenuCommand("copy_src")
        }
        ShellMenuItem {
            id: ctxPasteSrc
            objectName: "canvasCtx_paste_src"
            text: qsTranslate("Canvas", "Paste source text")
            shortcut: "Ctrl+Shift+V"
            onTriggered: MainWindow.runContextMenuCommand("paste_src")
        }
        ShellMenuItem {
            id: ctxResetAngle
            objectName: "canvasCtx_reset_angle"
            text: qsTranslate("Canvas", "Reset Angle")
            enabled: MainWindow.selectedBlockCount > 0
            onTriggered: MainWindow.runContextMenuCommand("reset_angle")
        }
        ShellMenuItem {
            id: ctxSqueeze
            objectName: "canvasCtx_squeeze"
            text: qsTranslate("Canvas", "Squeeze")
            enabled: MainWindow.selectedBlockCount > 0
            onTriggered: MainWindow.runContextMenuCommand("squeeze")
        }
        ShellMenuItem {
            id: ctxAutoLayout
            objectName: "canvasCtx_auto_layout"
            text: qsTranslate("Canvas", "Auto layout")
            enabled: MainWindow.selectedBlockCount > 0
            onTriggered: MainWindow.runContextMenuCommand("auto_layout")
        }
        ShellMenuItem {
            id: ctxNormalizeBreaks
            objectName: "canvasCtx_normalize_breaks"
            text: qsTranslate("TitleBar", "Normalize Breaks…")
            onTriggered: MainWindow.runContextMenuCommand("normalize_breaks")
        }
        ShellMenuItem {
            id: ctxReorder
            objectName: "canvasCtx_reorder"
            text: qsTranslate("TitleBar", "Path Reorder…")
            onTriggered: MainWindow.runContextMenuCommand("reorder")
        }
        ShellMenu {
            id: ctxAlign
            objectName: "canvasCtx_align"
            title: qsTranslate("Canvas", "Align")
            enabled: MainWindow.selectedBlockCount >= 2
            ShellMenuItem {
                objectName: "canvasCtx_align_left"
                text: qsTranslate("Canvas", "Align Left Edges")
                enabled: MainWindow.selectedBlockCount >= 2
                onTriggered: MainWindow.runContextMenuCommand("align_left")
            }
            ShellMenuItem {
                objectName: "canvasCtx_align_right"
                text: qsTranslate("Canvas", "Align Right Edges")
                enabled: MainWindow.selectedBlockCount >= 2
                onTriggered: MainWindow.runContextMenuCommand("align_right")
            }
            ShellMenuItem {
                objectName: "canvasCtx_align_top"
                text: qsTranslate("Canvas", "Align Top Edges")
                enabled: MainWindow.selectedBlockCount >= 2
                onTriggered: MainWindow.runContextMenuCommand("align_top")
            }
            ShellMenuItem {
                objectName: "canvasCtx_align_bottom"
                text: qsTranslate("Canvas", "Align Bottom Edges")
                enabled: MainWindow.selectedBlockCount >= 2
                onTriggered: MainWindow.runContextMenuCommand("align_bottom")
            }
            MenuSeparator {
                contentItem: Rectangle { implicitHeight: 1; color: Theme.border }
            }
            ShellMenuItem {
                objectName: "canvasCtx_align_hcenter"
                text: qsTranslate("Canvas", "Align Horizontal Centers")
                enabled: MainWindow.selectedBlockCount >= 2
                onTriggered: MainWindow.runContextMenuCommand("align_hcenter")
            }
            ShellMenuItem {
                objectName: "canvasCtx_align_vcenter"
                text: qsTranslate("Canvas", "Align Vertical Centers")
                enabled: MainWindow.selectedBlockCount >= 2
                onTriggered: MainWindow.runContextMenuCommand("align_vcenter")
            }
            MenuSeparator {
                contentItem: Rectangle { implicitHeight: 1; color: Theme.border }
            }
            ShellMenuItem {
                objectName: "canvasCtx_dist_h"
                text: qsTranslate("Canvas", "Distribute Horizontally")
                enabled: MainWindow.selectedBlockCount >= 2
                onTriggered: MainWindow.runContextMenuCommand("dist_h")
            }
            ShellMenuItem {
                objectName: "canvasCtx_dist_v"
                text: qsTranslate("Canvas", "Distribute Vertically")
                enabled: MainWindow.selectedBlockCount >= 2
                onTriggered: MainWindow.runContextMenuCommand("dist_v")
            }
        }
        ShellMenuItem {
            id: ctxMerge
            objectName: "canvasCtx_merge"
            text: qsTranslate("Canvas", "Merge")
            enabled: MainWindow.selectedBlockCount >= 2
            onTriggered: MainWindow.runContextMenuCommand("merge")
        }
        ShellMenuItem {
            id: ctxBehavior
            objectName: "canvasCtx_behavior"
            text: qsTranslate("Canvas", "Snap Alignment")
            checkable: true
            onTriggered: MainWindow.runContextMenuCommand("behavior")
        }
        ShellMenuItem {
            id: ctxTranslate
            objectName: "canvasCtx_translate"
            text: qsTranslate("Canvas", "translate")
            enabled: MainWindow.selectedBlockCount > 0 && !Pipeline.isRunning
            onTriggered: MainWindow.runContextMenuCommand("translate")
        }
        ShellMenuItem {
            id: ctxOcr
            objectName: "canvasCtx_ocr"
            text: qsTranslate("Canvas", "OCR")
            enabled: MainWindow.selectedBlockCount > 0 && !Pipeline.isRunning
            onTriggered: MainWindow.runContextMenuCommand("ocr")
        }
        ShellMenuItem {
            id: ctxOcrTranslate
            objectName: "canvasCtx_ocr_translate"
            text: qsTranslate("Canvas", "OCR and translate")
            enabled: MainWindow.selectedBlockCount > 0 && !Pipeline.isRunning
            onTriggered: MainWindow.runContextMenuCommand("ocr_translate")
        }
        ShellMenuItem {
            id: ctxOcrTranslateInpaint
            objectName: "canvasCtx_ocr_translate_inpaint"
            text: qsTranslate("Canvas", "OCR, translate and inpaint")
            enabled: MainWindow.selectedBlockCount > 0 && !Pipeline.isRunning
            onTriggered: MainWindow.runContextMenuCommand("ocr_translate_inpaint")
        }
        ShellMenuItem {
            id: ctxInpaint
            objectName: "canvasCtx_inpaint"
            text: qsTranslate("Canvas", "Inpaint only")
            enabled: MainWindow.selectedBlockCount > 0 && !Pipeline.isRunning
            onTriggered: MainWindow.runContextMenuCommand("inpaint")
        }
        MenuSeparator { id: ctxSep0; contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuSeparator { id: ctxSep1; contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuSeparator { id: ctxSep2; contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuSeparator { id: ctxSep3; contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuSeparator { id: ctxSep4; contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuSeparator { id: ctxSep5; contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuSeparator { id: ctxSep6; contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
        MenuSeparator { id: ctxSep7; contentItem: Rectangle { implicitHeight: 1; color: Theme.border } }
    }

    Menu {
        id: bubbleContextMenu
        objectName: "bubbleContextMenu"
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        MenuItem {
            objectName: "bubbleMenuAdd"
            text: qsTranslate("BubbleShapeControl", "Add anchor")
            enabled: root.bubbleEditData !== null && root.bubbleEditData.canAddAnchor
            onTriggered: MainWindow.bubbleEditInsertAt(
                root.bubbleMenuPageX, root.bubbleMenuPageY)
        }
        MenuItem {
            objectName: "bubbleMenuDelete"
            text: qsTranslate("BubbleShapeControl", "Delete selected anchors")
            enabled: root.bubbleEditData !== null
                     && root.bubbleEditData.canDeleteSelected
            onTriggered: MainWindow.bubbleEditDeleteSelected()
        }
        MenuItem {
            objectName: "bubbleMenuSmooth"
            text: qsTranslate("BubbleShapeControl", "Make smooth")
            enabled: root.bubbleEditData !== null
                     && root.bubbleEditData.selected.length > 0
            onTriggered: MainWindow.bubbleEditConvertSelected(true)
        }
        MenuItem {
            objectName: "bubbleMenuCorner"
            text: qsTranslate("BubbleShapeControl", "Make corner")
            enabled: root.bubbleEditData !== null
                     && root.bubbleEditData.selected.length > 0
            onTriggered: MainWindow.bubbleEditConvertSelected(false)
        }
    }

    // ── inline text editing ───────────────────────────────────
    function beginInlineEdit(blockId) {
        if (blockId < 0)
            return
        if (root.inlineEditBlockId === blockId) {
            inlineEditor.forceActiveFocus()
            return
        }
        if (root.inlineEditBlockId >= 0)
            root.endInlineEdit()
        const rect = MainWindow.blockRect(blockId)
        if (!rect || rect.length < 4)
            return
        if (MainWindow.selectedBlockCount !== 1
                || MainWindow.singleSelectedBlockId !== blockId) {
            MainWindow.selectBlockOnly(blockId)
        }
        root.inlineEditBlockX = rect[0]
        root.inlineEditBlockY = rect[1]
        root.inlineEditBlockW = rect[2]
        root.inlineEditBlockH = rect[3]
        root.inlineEditText = MainWindow.selectedTranslationText
        root.inlineEditBlockId = blockId
        inlineEditor.forceActiveFocus()
        inlineEditor.cursorPosition = inlineEditor.text.length
    }

    function endInlineEdit() {
        if (root.inlineEditBlockId < 0)
            return
        if (inlineEditor.text !== MainWindow.selectedTranslationText)
            MainWindow.setSelectedTranslationText(inlineEditor.text)
        root.inlineEditBlockId = -1
        root.inlineEditText = ""
    }

    // ── view helpers ──────────────────────────────────────────
    function rotateCanvasPoint(px, py, cx, cy, angleDeg) {
        const radians = angleDeg * Math.PI / 180.0
        const cosine = Math.cos(radians)
        const sine = Math.sin(radians)
        const dx = px - cx
        const dy = py - cy
        return [cx + dx * cosine - dy * sine, cy + dx * sine + dy * cosine]
    }

    function selectedBlockGeometry() {
        const id = MainWindow.singleSelectedBlockId
        if (id < 0)
            return null
        const rect = MainWindow.blockRect(id)
        if (!rect || rect.length < 4)
            return null
        return {
            x: rect[0], y: rect[1], w: rect[2], h: rect[3],
            angle: MainWindow.blockAngle(id) || 0
        }
    }

    function bubblePagePoint(screenX, screenY) {
        return [(screenX - root.panX) / Math.max(0.0001, root.zoom),
                (screenY - root.panY) / Math.max(0.0001, root.zoom)]
    }

    function bubbleScreenPoint(pagePoint) {
        if (!pagePoint || pagePoint.length < 2)
            return [0, 0]
        const dragX = (root.draggingBlock && root.dragMoved
                       && MainWindow.singleSelectedBlockId === root.bubbleBlockId)
            ? root.dragDx : 0.0
        const dragY = (root.draggingBlock && root.dragMoved
                       && MainWindow.singleSelectedBlockId === root.bubbleBlockId)
            ? root.dragDy : 0.0
        return [root.panX + (Number(pagePoint[0]) + dragX) * root.zoom,
                root.panY + (Number(pagePoint[1]) + dragY) * root.zoom]
    }

    function bubbleEditScreenPoint(pagePoint) {
        root.gridRefreshToken
        root.zoom
        root.panX
        root.panY
        root.draggingBlock
        root.dragMoved
        root.dragDx
        root.dragDy
        return root.bubbleScreenPoint(pagePoint)
    }

    function bubbleHitHandle(screenX, screenY) {
        if (!root.bubbleEditData)
            return false
        const edit = root.bubbleEditData
        const pad = Math.max(root.bubbleAnchorSize, root.bubbleTangentSize) + Theme.space1
        function near(point) {
            if (!point || point.length < 2)
                return false
            const s = root.bubbleEditScreenPoint(point)
            const dx = screenX - s[0]
            const dy = screenY - s[1]
            return dx * dx + dy * dy <= pad * pad
        }
        for (let i = 0; i < edit.nodeCount; ++i) {
            if (near(edit.anchors[i]))
                return true
            if (edit.inVisible && edit.inVisible[i] && near(edit.inHandles[i]))
                return true
            if (edit.outVisible && edit.outVisible[i] && near(edit.outHandles[i]))
                return true
        }
        const stem = root.bubbleRotationStemScreen()
        if (stem && stem.length >= 4) {
            const dx = screenX - stem[2]
            const dy = screenY - stem[3]
            const radius = root.bubbleRotationSize / 2 + Theme.space1
            if (dx * dx + dy * dy <= radius * radius)
                return true
        }
        return false
    }

    function bubbleOutlinePolygonScreen() {
        const edit = root.bubbleEditData
        if (!edit || edit.nodeCount < 3)
            return []
        const count = edit.nodeCount
        const samples = 8
        const polygon = []
        for (let i = 0; i < count; ++i) {
            const next = (i + 1) % count
            const p0 = edit.anchors[i]
            const p1 = edit.outHandles[i]
            const p2 = edit.inHandles[next]
            const p3 = edit.anchors[next]
            if (!p0 || !p1 || !p2 || !p3)
                continue
            for (let step = 0; step < samples; ++step) {
                const t = step / samples
                const mt = 1.0 - t
                const x = mt * mt * mt * p0[0]
                    + 3.0 * mt * mt * t * p1[0]
                    + 3.0 * mt * t * t * p2[0]
                    + t * t * t * p3[0]
                const y = mt * mt * mt * p0[1]
                    + 3.0 * mt * mt * t * p1[1]
                    + 3.0 * mt * t * t * p2[1]
                    + t * t * t * p3[1]
                const screen = root.bubbleScreenPoint([x, y])
                polygon.push([screen[0], screen[1]])
            }
        }
        return polygon
    }

    function pointInPolygon(x, y, polygon) {
        if (!polygon || polygon.length < 3)
            return false
        let inside = false
        for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
            const xi = polygon[i][0]
            const yi = polygon[i][1]
            const xj = polygon[j][0]
            const yj = polygon[j][1]
            if (((yi > y) !== (yj > y))
                    && (x < (xj - xi) * (y - yi) / (yj - yi) + xi)) {
                inside = !inside
            }
        }
        return inside
    }

    function segmentsIntersect(ax, ay, bx, by, cx, cy, dx, dy) {
        function cross(ox, oy, px, py, qx, qy) {
            return (px - ox) * (qy - oy) - (py - oy) * (qx - ox)
        }
        const d1 = cross(ax, ay, bx, by, cx, cy)
        const d2 = cross(ax, ay, bx, by, dx, dy)
        const d3 = cross(cx, cy, dx, dy, ax, ay)
        const d4 = cross(cx, cy, dx, dy, bx, by)
        if (((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0))
                && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0))) {
            return true
        }
        const eps = 1e-9
        if (Math.abs(d1) <= eps && Math.min(ax, bx) - eps <= cx
                && cx <= Math.max(ax, bx) + eps
                && Math.min(ay, by) - eps <= cy
                && cy <= Math.max(ay, by) + eps)
            return true
        if (Math.abs(d2) <= eps && Math.min(ax, bx) - eps <= dx
                && dx <= Math.max(ax, bx) + eps
                && Math.min(ay, by) - eps <= dy
                && dy <= Math.max(ay, by) + eps)
            return true
        if (Math.abs(d3) <= eps && Math.min(cx, dx) - eps <= ax
                && ax <= Math.max(cx, dx) + eps
                && Math.min(cy, dy) - eps <= ay
                && ay <= Math.max(cy, dy) + eps)
            return true
        if (Math.abs(d4) <= eps && Math.min(cx, dx) - eps <= bx
                && bx <= Math.max(cx, dx) + eps
                && Math.min(cy, dy) - eps <= by
                && by <= Math.max(cy, dy) + eps)
            return true
        return false
    }

    function segmentIntersectsPolygon(ax, ay, bx, by, polygon) {
        for (let i = 0; i < polygon.length; ++i) {
            const a = polygon[i]
            const b = polygon[(i + 1) % polygon.length]
            if (root.segmentsIntersect(
                    ax, ay, bx, by, a[0], a[1], b[0], b[1])) {
                return true
            }
        }
        return false
    }

    function segmentRectInterval(ax, ay, bx, by, rect) {
        const dx = bx - ax
        const dy = by - ay
        let entry = 0.0
        let exit = 1.0
        const bounds = [
            [ax, dx, rect[0], rect[0] + rect[2]],
            [ay, dy, rect[1], rect[1] + rect[3]]
        ]
        for (let i = 0; i < bounds.length; ++i) {
            const origin = bounds[i][0]
            const delta = bounds[i][1]
            const lower = bounds[i][2]
            const upper = bounds[i][3]
            if (Math.abs(delta) < 1e-9) {
                if (origin < lower || origin > upper)
                    return null
                continue
            }
            let near = (lower - origin) / delta
            let far = (upper - origin) / delta
            if (near > far) {
                const swap = near
                near = far
                far = swap
            }
            entry = Math.max(entry, near)
            exit = Math.min(exit, far)
            if (entry > exit)
                return null
        }
        return [entry, exit]
    }

    function bubbleOccupiedRects() {
        const edit = root.bubbleEditData
        if (!edit)
            return []
        const rects = []
        const anchorSize = root.bubbleAnchorSize
        const tangentSize = root.bubbleTangentSize
        for (let i = 0; i < edit.nodeCount; ++i) {
            const anchor = root.bubbleScreenPoint(edit.anchors[i])
            rects.push([
                anchor[0] - anchorSize / 2, anchor[1] - anchorSize / 2,
                anchorSize, anchorSize
            ])
            if (edit.inVisible && edit.inVisible[i]) {
                const p = root.bubbleScreenPoint(edit.inHandles[i])
                rects.push([
                    p[0] - tangentSize / 2, p[1] - tangentSize / 2,
                    tangentSize, tangentSize
                ])
            }
            if (edit.outVisible && edit.outVisible[i]) {
                const p = root.bubbleScreenPoint(edit.outHandles[i])
                rects.push([
                    p[0] - tangentSize / 2, p[1] - tangentSize / 2,
                    tangentSize, tangentSize
                ])
            }
        }
        return rects
    }

    function rectsOverlap(a, b) {
        return a[0] < b[0] + b[2] && a[0] + a[2] > b[0]
            && a[1] < b[1] + b[3] && a[1] + a[3] > b[1]
    }

    function bubbleStemCandidateValid(base, tip, polygon, viewport, occupied) {
        const half = root.bubbleRotationSize / 2.0
        if (tip[0] < viewport[0] + half || tip[0] > viewport[0] + viewport[2] - half
                || tip[1] < viewport[1] + half || tip[1] > viewport[1] + viewport[3] - half) {
            return false
        }
        const grip = [tip[0] - half, tip[1] - half, half * 2.0, half * 2.0]
        const gripProbes = [
            [tip[0], tip[1]],
            [grip[0], grip[1]],
            [grip[0] + grip[2], grip[1]],
            [grip[0], grip[1] + grip[3]],
            [grip[0] + grip[2], grip[1] + grip[3]]
        ]
        for (let i = 0; i < gripProbes.length; ++i) {
            if (root.pointInPolygon(gripProbes[i][0], gripProbes[i][1], polygon))
                return false
        }
        for (let i = 0; i < occupied.length; ++i) {
            if (root.rectsOverlap(grip, occupied[i]))
                return false
        }
        const dx = tip[0] - base[0]
        const dy = tip[1] - base[1]
        const length = Math.hypot(dx, dy)
        if (length <= 1e-6)
            return false
        const gap = 0.5
        const sx = base[0] + dx * gap / length
        const sy = base[1] + dy * gap / length
        if (root.segmentIntersectsPolygon(sx, sy, tip[0], tip[1], polygon))
            return false
        if (root.pointInPolygon((sx + tip[0]) / 2, (sy + tip[1]) / 2, polygon))
            return false
        return true
    }

    function bubbleRotationStemScreen() {
        const edit = root.bubbleEditData
        if (!edit || edit.nodeCount < 3)
            return null
        const geo = root.selectedBlockGeometry()
        if (!geo)
            return null
        const angle = Number(edit.angle) || 0.0
        const centerPage = [geo.x + geo.w / 2, geo.y + geo.h / 2]
        if (edit.rotating && root.rotationStemFreeze
                && root.rotationStemFreeze.length >= 4) {
            const local = root.rotationStemFreeze
            const basePage = root.rotateCanvasPoint(
                local[0], local[1], centerPage[0], centerPage[1], angle)
            const tipPage = root.rotateCanvasPoint(
                local[2], local[3], centerPage[0], centerPage[1], angle)
            const baseScreen = root.bubbleScreenPoint(basePage)
            const tipScreen = root.bubbleScreenPoint(tipPage)
            return [baseScreen[0], baseScreen[1], tipScreen[0], tipScreen[1]]
        }
        const viewport = [0.0, 0.0, root.width, root.height]
        if (viewport[2] <= 0 || viewport[3] <= 0)
            return null
        const polygon = root.bubbleOutlinePolygonScreen()
        if (polygon.length < 3)
            return null
        const stemLength = root.bubbleStemLength
        let minX = Infinity, maxX = -Infinity
        let minY = Infinity, maxY = -Infinity
        for (let i = 0; i < polygon.length; ++i) {
            minX = Math.min(minX, polygon[i][0])
            maxX = Math.max(maxX, polygon[i][0])
            minY = Math.min(minY, polygon[i][1])
            maxY = Math.max(maxY, polygon[i][1])
        }
        if (maxX < -stemLength || minX > viewport[2] + stemLength
                || maxY < -stemLength || minY > viewport[3] + stemLength) {
            return null
        }
        if (root.pointInPolygon(viewport[0], viewport[1], polygon)
                && root.pointInPolygon(viewport[0] + viewport[2], viewport[1], polygon)
                && root.pointInPolygon(viewport[0], viewport[1] + viewport[3], polygon)
                && root.pointInPolygon(viewport[0] + viewport[2], viewport[1] + viewport[3], polygon)) {
            return null
        }
        const centerScreen = root.bubbleScreenPoint(centerPage)
        const upright = []
        for (let i = 0; i < polygon.length; ++i) {
            upright.push(root.rotateCanvasPoint(
                polygon[i][0], polygon[i][1],
                centerScreen[0], centerScreen[1], -angle))
        }
        let upMinX = Infinity, upMaxX = -Infinity, upMinY = Infinity
        for (let i = 0; i < upright.length; ++i) {
            upMinX = Math.min(upMinX, upright[i][0])
            upMaxX = Math.max(upMaxX, upright[i][0])
            upMinY = Math.min(upMinY, upright[i][1])
        }
        const centerX = (upMinX + upMaxX) / 2.0
        let topY = Infinity
        for (let i = 0; i < upright.length; ++i) {
            const a = upright[i]
            const b = upright[(i + 1) % upright.length]
            if (Math.abs(a[0] - centerX) < 1e-9)
                topY = Math.min(topY, a[1])
            if ((a[0] - centerX) * (b[0] - centerX) <= 0
                    && Math.abs(b[0] - a[0]) > 1e-12) {
                const fraction = (centerX - a[0]) / (b[0] - a[0])
                if (fraction >= -1e-9 && fraction <= 1.0 + 1e-9) {
                    topY = Math.min(topY, a[1] + (b[1] - a[1]) * fraction)
                }
            }
        }
        const candidates = []
        if (Number.isFinite(topY) && topY > upMinY - 1e-6) {
            const base = root.rotateCanvasPoint(
                centerX, topY, centerScreen[0], centerScreen[1], angle)
            const tip = root.rotateCanvasPoint(
                centerX, topY - stemLength,
                centerScreen[0], centerScreen[1], angle)
            candidates.push([base[0], base[1], tip[0], tip[1]])
        }
        const radius = root.bubbleRotationSize / 2.0
        const usable = [
            viewport[0] + radius, viewport[1] + radius,
            viewport[2] - radius * 2.0, viewport[3] - radius * 2.0
        ]
        if (usable[2] > 0 && usable[3] > 0) {
            for (let i = 0; i < polygon.length; ++i) {
                const a = polygon[i]
                const b = polygon[(i + 1) % polygon.length]
                const dx = b[0] - a[0]
                const dy = b[1] - a[1]
                const length = Math.hypot(dx, dy)
                if (length <= 1e-9)
                    continue
                const nx = dy * stemLength / length
                const ny = -dx * stemLength / length
                const signs = [1.0, -1.0]
                const fractions = [0.5, 0.25, 0.75]
                for (let s = 0; s < signs.length; ++s) {
                    const ox = nx * signs[s]
                    const oy = ny * signs[s]
                    const interval = root.segmentRectInterval(
                        a[0] + ox, a[1] + oy,
                        b[0] + ox, b[1] + oy, usable)
                    if (!interval)
                        continue
                    for (let f = 0; f < fractions.length; ++f) {
                        const t = interval[0]
                            + (interval[1] - interval[0]) * fractions[f]
                        const base = [a[0] + dx * t, a[1] + dy * t]
                        candidates.push([
                            base[0], base[1],
                            base[0] + ox, base[1] + oy
                        ])
                    }
                }
            }
        }
        const occupied = root.bubbleOccupiedRects()
        for (let i = 0; i < candidates.length; ++i) {
            const candidate = candidates[i]
            const base = [candidate[0], candidate[1]]
            const tip = [candidate[2], candidate[3]]
            if (root.bubbleStemCandidateValid(
                    base, tip, polygon, viewport, occupied)) {
                return candidate
            }
        }
        return null
    }

    function freezeRotationStem() {
        const stem = root.bubbleRotationStemScreen()
        const geo = root.selectedBlockGeometry()
        if (!stem || stem.length < 4 || !geo) {
            root.rotationStemFreeze = null
            return
        }
        const basePage = root.bubblePagePoint(stem[0], stem[1])
        const tipPage = root.bubblePagePoint(stem[2], stem[3])
        const angle = root.bubbleEditData ? Number(root.bubbleEditData.angle) || 0.0 : 0.0
        const cx = geo.x + geo.w / 2.0
        const cy = geo.y + geo.h / 2.0
        const localBase = root.rotateCanvasPoint(basePage[0], basePage[1], cx, cy, -angle)
        const localTip = root.rotateCanvasPoint(tipPage[0], tipPage[1], cx, cy, -angle)
        root.rotationStemFreeze = [localBase[0], localBase[1], localTip[0], localTip[1]]
    }

    function openBubbleContextMenu(screenX, screenY) {
        bubbleContextMenu.popup(root, screenX, screenY)
    }

    readonly property var ctxSeparators: [
        ctxSep0, ctxSep1, ctxSep2, ctxSep3, ctxSep4, ctxSep5, ctxSep6, ctxSep7
    ]

    function contextMenuNode(cmdId) {
        switch (cmdId) {
        case "copy": return ctxCopy
        case "paste": return ctxPaste
        case "delete": return ctxDelete
        case "delete_mask": return ctxDeleteMask
        case "copy_src": return ctxCopySrc
        case "paste_src": return ctxPasteSrc
        case "reset_angle": return ctxResetAngle
        case "squeeze": return ctxSqueeze
        case "auto_layout": return ctxAutoLayout
        case "normalize_breaks": return ctxNormalizeBreaks
        case "reorder": return ctxReorder
        case "align": return ctxAlign
        case "merge": return ctxMerge
        case "behavior": return ctxBehavior
        case "translate": return ctxTranslate
        case "ocr": return ctxOcr
        case "ocr_translate": return ctxOcrTranslate
        case "ocr_translate_inpaint": return ctxOcrTranslateInpaint
        case "inpaint": return ctxInpaint
        }
        return null
    }

    function openCanvasContextMenu(screenX, screenY) {
        const order = MainWindow.contextMenuOrder()
        const nodes = [
            ["copy", ctxCopy], ["paste", ctxPaste], ["delete", ctxDelete],
            ["delete_mask", ctxDeleteMask], ["copy_src", ctxCopySrc],
            ["paste_src", ctxPasteSrc], ["reset_angle", ctxResetAngle],
            ["squeeze", ctxSqueeze], ["auto_layout", ctxAutoLayout],
            ["normalize_breaks", ctxNormalizeBreaks], ["reorder", ctxReorder],
            ["align", ctxAlign], ["merge", ctxMerge], ["behavior", ctxBehavior],
            ["translate", ctxTranslate], ["ocr", ctxOcr],
            ["ocr_translate", ctxOcrTranslate],
            ["ocr_translate_inpaint", ctxOcrTranslateInpaint],
            ["inpaint", ctxInpaint]
        ]
        for (var n = 0; n < nodes.length; ++n) {
            if (nodes[n][0] === "align")
                canvasContextMenu.removeMenu(nodes[n][1])
            else
                canvasContextMenu.removeItem(nodes[n][1])
        }
        for (var s = 0; s < root.ctxSeparators.length; ++s)
            canvasContextMenu.removeItem(root.ctxSeparators[s])

        var separatorIndex = 0
        for (var i = 0; i < order.length; ++i) {
            const id = String(order[i])
            if (id === "---") {
                if (separatorIndex < root.ctxSeparators.length) {
                    canvasContextMenu.insertItem(
                        canvasContextMenu.count,
                        root.ctxSeparators[separatorIndex])
                    separatorIndex += 1
                }
                continue
            }
            const node = root.contextMenuNode(id)
            if (!node)
                continue
            if (id === "align")
                canvasContextMenu.insertMenu(canvasContextMenu.count, node)
            else
                canvasContextMenu.insertItem(canvasContextMenu.count, node)
        }
        ctxBehavior.checked = MainWindow.contextMenuChecked("behavior")
        canvasContextMenu.popup(root, screenX, screenY)
    }

    function gridScreenPosition(normPoint) {
        const geo = root.selectedBlockGeometry()
        if (!geo || !normPoint || normPoint.length < 2)
            return [0, 0]
        const cx = geo.x + geo.w / 2
        const cy = geo.y + geo.h / 2
        const pageX = geo.x + normPoint[0] * geo.w
        const pageY = geo.y + normPoint[1] * geo.h
        const rotated = root.rotateCanvasPoint(pageX, pageY, cx, cy, geo.angle)
        return [root.panX + rotated[0] * root.zoom, root.panY + rotated[1] * root.zoom]
    }

    function gridLocalNormalized(screenX, screenY) {
        const geo = root.selectedBlockGeometry()
        if (!geo)
            return null
        const pageX = (screenX - root.panX) / Math.max(0.0001, root.zoom)
        const pageY = (screenY - root.panY) / Math.max(0.0001, root.zoom)
        const cx = geo.x + geo.w / 2
        const cy = geo.y + geo.h / 2
        const unrotated = root.rotateCanvasPoint(pageX, pageY, cx, cy, -geo.angle)
        return [
            (unrotated[0] - geo.x) / Math.max(1, geo.w),
            (unrotated[1] - geo.y) / Math.max(1, geo.h)
        ]
    }

    function beginGridDrag(index, screenX, screenY) {
        const points = MainWindow.selectedGridControlPoints
        if (!points || index < 0 || index >= points.length)
            return false
        const norm = root.gridLocalNormalized(screenX, screenY)
        if (!norm)
            return false
        if (!MainWindow.beginGridControlDrag(index, norm[0], norm[1]))
            return false
        const copy = []
        for (let i = 0; i < points.length; ++i)
            copy.push([points[i][0], points[i][1]])
        root.gridPreviewPoints = copy
        root.gridDragIndex = index
        return true
    }

    function updateGridDrag(screenX, screenY) {
        if (root.gridDragIndex < 0)
            return
        const norm = root.gridLocalNormalized(screenX, screenY)
        if (!norm)
            return
        const preview = MainWindow.updateGridControlDrag(norm[0], norm[1])
        if (!preview || preview.length === 0)
            return
        root.gridPreviewPoints = preview
    }

    function finishGridDrag(commit) {
        if (root.gridDragIndex < 0)
            return
        const points = root.gridPreviewPoints
        root.gridDragIndex = -1
        root.gridPreviewPoints = []
        MainWindow.cancelGridControlDrag()
        if (commit && points.length > 0)
            MainWindow.setSelectedGridControlPoints(points)
    }

    function insideImage(sceneX, sceneY) {
        if (root.pageWidth <= 0 || root.pageHeight <= 0 || root.zoom <= 0)
            return false
        const px = (sceneX - root.panX) / root.zoom
        const py = (sceneY - root.panY) / root.zoom
        return px >= 0 && py >= 0 && px <= root.pageWidth && py <= root.pageHeight
    }

    function clampedPagePoint(sceneX, sceneY) {
        const px = (sceneX - root.panX) / root.zoom
        const py = (sceneY - root.panY) / root.zoom
        return [
            Math.max(0, Math.min(root.pageWidth, px)),
            Math.max(0, Math.min(root.pageHeight, py))
        ]
    }

    function beginMaskStroke(mouse, erase) {
        if (!root.insideImage(mouse.x, mouse.y))
            return
        const point = root.clampedPagePoint(mouse.x, mouse.y)
        root.maskPreviewPoints = [point]
        root.maskPreviewRect = false
        root.maskPreviewErase = erase
        root.maskPreviewActive = true
        maskPreviewCanvas.requestPaint()
    }

    function beginMaskRect(mouse, erase) {
        if (!root.insideImage(mouse.x, mouse.y))
            return
        const point = root.clampedPagePoint(mouse.x, mouse.y)
        root.maskRectStartX = point[0]
        root.maskRectStartY = point[1]
        root.maskRectEndX = point[0]
        root.maskRectEndY = point[1]
        root.maskPreviewPoints = []
        root.maskPreviewRect = true
        root.maskPreviewErase = erase
        root.maskPreviewActive = true
        maskPreviewCanvas.requestPaint()
    }

    function clearMaskPreview() {
        root.maskPreviewActive = false
        root.maskPreviewRect = false
        root.maskPreviewErase = false
        root.maskPreviewPoints = []
        maskPreviewCanvas.requestPaint()
    }

    function commitMaskPreview() {
        if (!root.maskPreviewActive)
            return
        const erase = root.maskPreviewErase
        const wasRect = root.maskPreviewRect
        if (wasRect) {
            MainWindow.paintMaskRect(
                root.maskRectStartX,
                root.maskRectStartY,
                root.maskRectEndX,
                root.maskRectEndY,
                erase
            )
        } else {
            const pts = root.maskPreviewPoints.slice()
            if (pts.length > 0)
                MainWindow.paintMaskStroke(pts, root.brushSize, erase, root.brushShape)
        }
        root.clearMaskPreview()
        // Interactive repair hook: brush/auto-rect/AI tools dispatch the
        // selected inpaint engine after the mask commit; eraser/old auto-off
        // rectangle simply keep the mask.
        MainWindow.finishMaskPaint(erase, wasRect)
    }

    // 0 TL, 1 T, 2 TR, 3 R, 4 BR, 5 B, 6 BL, 7 L (matches BlockOverlay handles).
    function handleAt(mouseX, mouseY) {
        if (!MainWindow.textEditMode || root.pageWidth <= 0)
            return -1
        if (root.bubbleEditActive)
            return -1
        if (MainWindow.selectedBlockCount !== 1)
            return -1
        const id = MainWindow.singleSelectedBlockId
        if (id < 0)
            return -1
        if (Math.abs(MainWindow.blockAngle(id)) > 0.5)
            return -1
        const rect = MainWindow.blockRect(id)
        if (!rect || rect.length < 4)
            return -1
        const sx = rect[0] * root.zoom + root.panX
        const sy = rect[1] * root.zoom + root.panY
        const sw = rect[2] * root.zoom
        const sh = rect[3] * root.zoom
        const pts = [
            [sx, sy], [sx + sw / 2, sy], [sx + sw, sy],
            [sx + sw, sy + sh / 2], [sx + sw, sy + sh],
            [sx + sw / 2, sy + sh], [sx, sy + sh], [sx, sy + sh / 2]
        ]
        const radius = Theme.space2
        for (let i = 0; i < pts.length; ++i) {
            const dx = mouseX - pts[i][0]
            const dy = mouseY - pts[i][1]
            if (dx * dx + dy * dy <= radius * radius)
                return i
        }
        return -1
    }

    function clampZoom(value) {
        return Math.max(root.minZoom, Math.min(root.maxZoom, value))
    }

    function centerImage() {
        root.panX = (root.width - root.pageWidth * root.zoom) / 2
        root.panY = (root.height - root.pageHeight * root.zoom) / 2
    }

    function flushLayout() {
        // Layouts polish lazily; when a panel/mode change has been requested
        // in the same event batch the CanvasView width can still be stale.
        // Polish the parent row layouts (inner canvas row + mainContentRow)
        // before measuring so fit/center uses the target width.
        var item = root.parent
        var guard = 0
        while (item && guard < 2) {
            if (typeof item.ensurePolished === "function")
                item.ensurePolished()
            item = item.parent
            guard += 1
        }
    }

    function fitToWindow() {
        if (root.pageWidth <= 0 || root.pageHeight <= 0 || root.width <= 0 || root.height <= 0)
            return
        // Legacy _fitToWindow: min(view/image) * 0.95, clamped to 0.01..10.
        const fit = Math.min(root.width / root.pageWidth, root.height / root.pageHeight) * 0.95
        root.zoom = root.clampZoom(fit)
        root.centerImage()
    }

    function cancelPendingFit() {
        if (!root.fitPending)
            return
        root.fitPending = false
        fitSettleTimer.stop()
    }

    function scheduleFitToWindow() {
        // Mode switches / panel toggles change root.width across the same
        // event batch (and while side-panel width animations settle). Fit now
        // and keep re-fitting on size changes until the layout settles; user
        // zoom/pan cancels the pending re-fit so it never overrides input.
        root.flushLayout()
        root.fitPending = true
        fitSettleTimer.restart()
        root.fitToWindow()
    }

    Timer {
        id: fitSettleTimer
        interval: 400
        repeat: false
        onTriggered: root.fitPending = false
    }

    function resetToActualSize() {
        root.zoom = 1.0
        root.centerImage()
    }

    function zoomStep(direction) {
        root.cancelPendingFit()
        if (root.pageWidth <= 0 || root.width <= 0)
            return
        const factor = direction > 0 ? 1.1 : 0.9 // CANVAS_SCALE_SPEED = 0.1
        const newZoom = root.clampZoom(root.zoom * factor)
        if (newZoom === root.zoom)
            return
        const cx = root.width / 2
        const cy = root.height / 2
        const px = (cx - root.panX) / root.zoom
        const py = (cy - root.panY) / root.zoom
        root.zoom = newZoom
        root.panX = cx - px * newZoom
        root.panY = cy - py * newZoom
    }

    function handleWheel(wheel) {
        root.cancelPendingFit()
        if (root.pageWidth <= 0 || wheel.angleDelta.y === 0) {
            if (root.pageWidth > 0 && wheel.angleDelta.x !== 0) {
                root.panX += wheel.angleDelta.x * 0.5
                wheel.accepted = true
            }
            return
        }
        if ((wheel.modifiers & Qt.ControlModifier) !== 0) {
            const factor = wheel.angleDelta.y > 0 ? 1.1 : 0.9
            const newZoom = root.clampZoom(root.zoom * factor)
            if (newZoom !== root.zoom) {
                const mx = wheel.x
                const my = wheel.y
                const pageX = (mx - root.panX) / root.zoom
                const pageY = (my - root.panY) / root.zoom
                root.zoom = newZoom
                root.panX = mx - pageX * newZoom
                root.panY = my - pageY * newZoom
            }
        } else {
            const shift = (wheel.modifiers & Qt.ShiftModifier) !== 0
            if (shift)
                root.panX += wheel.angleDelta.y * 0.5
            else
                root.panY += wheel.angleDelta.y * 0.5
        }
        wheel.accepted = true
    }

    function tryApplyInitialView() {
        if (!root.needInitialView)
            return
        if (root.pageWidth <= 0 || root.pageHeight <= 0 || root.width <= 0 || root.height <= 0)
            return
        root.needInitialView = false
        root.flushLayout()
        const firstOfProject = !root.viewInitialized
        if (Settings.fitWindow && (firstOfProject || Settings.fitWindowOnPageSwitch))
            root.fitToWindow()
        else
            root.resetToActualSize()
        root.viewInitialized = true
    }

    function handlePageChanged() {
        root.zoom = 1.0
        root.panX = 0
        root.panY = 0
        root.dragDx = 0
        root.dragDy = 0
        root.panning = false
        root.draggingBlock = false
        root.dragMoved = false
        root.rubberBandActive = false
        root.redetectDragActive = false
        root.pressBlockId = -1
        root.resizingBlock = false
        root.resizePreviewActive = false
        root.resizeHandle = -1
        root.maskHover = false
        root.clearMaskPreview()
        if (MainWindow.projectPath !== root.lastProjectPath) {
            root.lastProjectPath = MainWindow.projectPath
            root.viewInitialized = false
        }
        root.needInitialView = true
        root.tryApplyInitialView()
    }

    function refitOnLayoutChange() {
        root.fitToWindow()
        // Keep the settle window open while the layout/animation is still
        // changing width; it starts counting after the last size change.
        fitSettleTimer.restart()
    }

    onWidthChanged: {
        root.tryApplyInitialView()
        if (root.fitPending)
            root.refitOnLayoutChange()
    }
    onHeightChanged: {
        root.tryApplyInitialView()
        if (root.fitPending)
            root.refitOnLayoutChange()
    }
    onPageWidthChanged: root.tryApplyInitialView()
    onPageHeightChanged: root.tryApplyInitialView()
    onPaintModeChanged: {
        root.maskHover = false
        if (!root.paintMode)
            root.clearMaskPreview()
        maskPreviewCanvas.requestPaint()
    }
    onDrawingToolChanged: {
        root.clearMaskPreview()
        maskPreviewCanvas.requestPaint()
    }
    onBrushSizeChanged: maskPreviewCanvas.requestPaint()
    onBrushShapeChanged: maskPreviewCanvas.requestPaint()
    onMaskColorChanged: maskPreviewCanvas.requestPaint()
    onInlineEditBlockIdChanged: MainWindow.setInlineEditing(inlineEditBlockId >= 0)
    Component.onCompleted: {
        root.handlePageChanged()
        MainWindow.setInlineEditing(false)
    }

    Connections {
        target: MainWindow
        function onPageSerialChanged() { root.handlePageChanged() }
        function onFitRequested() { root.scheduleFitToWindow() }
        function onZoomInRequested() { root.zoomStep(1) }
        function onZoomOutRequested() { root.zoomStep(-1) }
        function onTextPanelChanged() { root.gridRefreshToken++ }
        function onBlocksChanged() { root.gridRefreshToken++ }
        function onSelectionChanged() {
            root.gridRefreshToken++
            root.finishGridDrag(false)
            if (root.inlineEditBlockId >= 0
                    && MainWindow.selectedBlockId !== root.inlineEditBlockId)
                root.endInlineEdit()
        }
        function onTextEditModeChanged() {
            if (!MainWindow.textEditMode)
                root.endInlineEdit()
        }
        function onPaintModeChanged() {
            if (MainWindow.paintMode)
                root.endInlineEdit()
        }
        function onAlignModeChanged() {
            if (MainWindow.alignModeActive) {
                root.alignDragging = false
                root.panning = false
                root.draggingBlock = false
                root.rubberBandActive = false
                root.redetectDragActive = false
                root.resizingBlock = false
                root.resizePreviewActive = false
                root.pressBlockId = -1
                root.clearMaskPreview()
                if (root.inlineEditBlockId >= 0)
                    root.endInlineEdit()
            } else {
                root.alignDragging = false
            }
        }
    }
}
