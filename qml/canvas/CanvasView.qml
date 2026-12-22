pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import Ballons.Shell 1.0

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
    readonly property var gridDisplayPoints: root.gridDragIndex >= 0
        ? root.gridPreviewPoints : MainWindow.selectedGridControlPoints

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
                   : (root.drawingActive || root.redetectMode) ? Qt.CrossCursor
                   : Qt.ArrowCursor

        onPressed: function(mouse) {
            root.cancelPendingFit()
            if (root.inlineEditBlockId >= 0)
                root.endInlineEdit()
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
            if (root.paintMode || root.redetectMode || !MainWindow.textEditMode)
                return
            const px = (mouse.x - root.panX) / root.zoom
            const py = (mouse.y - root.panY) / root.zoom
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
        }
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

        Repeater {
            model: MainWindow.selectedGridControlPoints

            delegate: Rectangle {
                id: gridHandle
                required property var modelData
                required property int index
                readonly property var displayPoint: {
                    root.gridRefreshToken
                    if (root.gridDragIndex >= 0 && root.gridPreviewPoints.length > index)
                        return root.gridPreviewPoints[index]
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
                        if (!root.beginGridDrag(gridHandle.index))
                            return
                        const p = gridHandle.mapToItem(gridEditOverlay, mouse.x, mouse.y)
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

    function beginGridDrag(index) {
        const points = MainWindow.selectedGridControlPoints
        if (!points || index < 0 || index >= points.length)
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
        const geo = root.selectedBlockGeometry()
        if (!geo)
            return
        const pageX = (screenX - root.panX) / Math.max(0.0001, root.zoom)
        const pageY = (screenY - root.panY) / Math.max(0.0001, root.zoom)
        const cx = geo.x + geo.w / 2
        const cy = geo.y + geo.h / 2
        const unrotated = root.rotateCanvasPoint(pageX, pageY, cx, cy, -geo.angle)
        let nx = (unrotated[0] - geo.x) / Math.max(1, geo.w)
        let ny = (unrotated[1] - geo.y) / Math.max(1, geo.h)
        nx = Math.max(-2, Math.min(3, nx))
        ny = Math.max(-2, Math.min(3, ny))
        const points = root.gridPreviewPoints.slice()
        points[root.gridDragIndex] = [nx, ny]
        root.gridPreviewPoints = points
    }

    function finishGridDrag(commit) {
        if (root.gridDragIndex < 0)
            return
        const points = root.gridPreviewPoints
        root.gridDragIndex = -1
        root.gridPreviewPoints = []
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
    }
}
