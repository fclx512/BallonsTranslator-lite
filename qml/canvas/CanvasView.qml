pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes
import QtQuick.Window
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
    readonly property string drawingLayerUrl: MainWindow.drawingLayerUrl
    readonly property string wandPreviewUrl: MainWindow.magicWandPreviewUrl
    readonly property var wandPreviewRect: MainWindow.magicWandPreviewRect
    readonly property bool paintMode: MainWindow.paintMode
    readonly property string drawingTool: MainWindow.drawingTool
    readonly property bool drawingActive: paintMode && pageWidth > 0 && drawingTool !== "hand" && !MainWindow.inpaintBusy
    readonly property string brushShape: MainWindow.brushShape
    readonly property bool wandTool: drawingActive && drawingTool === "inpaint" && brushShape === "magicwand"
    readonly property bool strokeTool: drawingActive && (drawingTool === "inpaint" || drawingTool === "ai" || drawingTool === "eraser") && !wandTool
    readonly property bool penTool: drawingActive && drawingTool === "pen"
    readonly property bool shapeTool: drawingActive && drawingTool === "shape"
    readonly property string penColor: MainWindow.penColor
    readonly property int penAlpha: MainWindow.penAlpha
    readonly property real penSize: MainWindow.penSize
    readonly property string penShape: MainWindow.penShape
    readonly property string shapeFillColor: MainWindow.shapeFillColor
    readonly property int shapeFillAlpha: MainWindow.shapeFillAlpha
    readonly property string shapeFillShape: MainWindow.shapeFillShape
    readonly property bool shapeBorderEnabled: MainWindow.shapeBorderEnabled
    readonly property int shapeBorderWidth: MainWindow.shapeBorderWidth
    readonly property string shapeBorderColor: MainWindow.shapeBorderColor
    readonly property string maskColor: MainWindow.maskColor
    readonly property real brushSize: MainWindow.brushSize
    readonly property bool maskOverlayVisible: pageWidth > 0 && MainWindow.maskImageUrl !== "" && !MainWindow.textEditMode && MainWindow.maskOpacity > 0
    readonly property bool redetectMode: MainWindow.redetectMode && MainWindow.textEditMode
    readonly property bool gridEditActive: MainWindow.textEditMode && !root.redetectMode
        && MainWindow.selectedBlockCount === 1
        && MainWindow.selectedGridTransformIndex >= 0
        && MainWindow.selectedGridControlPoints.length > 0
    readonly property int projectiveTransformIndex: MainWindow.selectedProjectiveTransformIndex
    readonly property var projectiveTransform: {
        const index = root.projectiveTransformIndex
        const list = MainWindow.selectedTransforms
        if (index >= 0 && list && index < list.length)
            return list[index]
        return null
    }
    readonly property bool projectiveEditActive: MainWindow.textEditMode
        && !root.redetectMode && !root.gridEditActive && !root.alignModeActive
        && MainWindow.selectedBlockCount === 1
        && root.projectiveTransformIndex >= 0
        && root.projectiveTransform !== null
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
    readonly property bool textCanvasGesture: MainWindow.textEditMode
        && !root.paintMode && !root.alignModeActive
        && !root.redetectMode && !MainWindow.colorSampleMode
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
    property bool rotatingBlock: false
    property int rotateBlockId: -1
    property real rotateCenterX: 0.0
    property real rotateCenterY: 0.0
    property real rotateStartPointerAngle: 0.0
    property real rotateOriginalAngle: 0.0
    property real rotatePreviewAngle: 0.0
    property bool rotatePreviewActive: false
    property bool creatingBlock: false
    property real createStartX: 0.0
    property real createStartY: 0.0
    property real createEndX: 0.0
    property real createEndY: 0.0
    readonly property real resizeMinSize: Theme.space4
    property bool viewInitialized: false
    property bool needInitialView: false
    property bool fitPending: false
    property string lastProjectPath: ""
    property bool maskPreviewActive: false
    property bool maskPreviewRect: false
    property bool maskPreviewErase: false
    property bool maskPreviewRight: false
    property bool maskPreviewHold: false
    property bool maskPreviewLine: false
    property var maskLineAnchor: null
    property var maskLineStart: null
    property bool adjustingBrush: false
    property real brushAdjustStartX: 0.0
    property real brushAdjustStartSize: 0.0
    property real brushAdjustPreviewSize: 0.0
    readonly property real activeBrushSize: adjustingBrush ? brushAdjustPreviewSize : brushSize
    property var maskPreviewPoints: []
    property real maskRectStartX: 0.0
    property real maskRectStartY: 0.0
    property real maskRectEndX: 0.0
    property real maskRectEndY: 0.0
    property bool maskHover: false
    property real maskHoverX: 0.0
    property real maskHoverY: 0.0
    property bool penDrawing: false
    property bool penErase: false
    property bool penPreviewLine: false
    property var penLineAnchor: null
    property var penLineStart: null
    property var penPoints: []
    property bool shapeDragging: false
    property bool shapeErase: false
    property real shapeStartX: 0.0
    property real shapeStartY: 0.0
    property real shapeEndX: 0.0
    property real shapeEndY: 0.0
    property int hoverHandle: -1
    property real scrollDragPan: 0.0
    property real scrollDragStart: 0.0
    readonly property real overflowMarginX: MainWindow.overflowMode ? root.pageWidth * root.zoom * 0.3 : 0.0
    readonly property real overflowMarginY: MainWindow.overflowMode ? root.pageHeight * root.zoom * 0.3 : 0.0
    readonly property real sceneContentW: root.pageWidth * root.zoom + 2 * root.overflowMarginX
    readonly property real sceneContentH: root.pageHeight * root.zoom + 2 * root.overflowMarginY
    readonly property bool hScrollVisible: root.pageWidth > 0 && root.sceneContentW > root.width + 0.5
    readonly property bool vScrollVisible: root.pageHeight > 0 && root.sceneContentH > root.height + 0.5
    readonly property real scrollBarSize: Theme.space2
    readonly property real hBarWidth: Math.max(1, root.width - 2 * Theme.space1
                                               - (root.vScrollVisible ? root.scrollBarSize + Theme.space1 : 0))
    readonly property real vBarHeight: Math.max(1, root.height - 2 * Theme.space1
                                                - (root.hScrollVisible ? root.scrollBarSize + Theme.space1 : 0))
    readonly property real hThumbW: Math.max(Theme.space4,
                                             root.hBarWidth * root.width / Math.max(1, root.sceneContentW))
    readonly property real vThumbH: Math.max(Theme.space4,
                                             root.vBarHeight * root.height / Math.max(1, root.sceneContentH))
    readonly property real hThumbX: {
        const denom = root.sceneContentW - root.width
        if (denom <= 0.5)
            return 0
        const frac = Math.max(0, Math.min(1,
            (-root.panX + root.overflowMarginX) / denom))
        return frac * (root.hBarWidth - root.hThumbW)
    }
    readonly property real vThumbY: {
        const denom = root.sceneContentH - root.height
        if (denom <= 0.5)
            return 0
        const frac = Math.max(0, Math.min(1,
            (-root.panY + root.overflowMarginY) / denom))
        return frac * (root.vBarHeight - root.vThumbH)
    }
    property var gridPreviewPoints: []
    property int gridDragIndex: -1
    property int gridRefreshToken: 0
    property bool gridModalActive: false
    property string gridModalMode: ""
    property var gridModalPoints: []
    property bool projectiveModalActive: false
    property string projectiveModalMode: ""
    property string projectiveModalAxis: ""
    property bool projectiveRingDragging: false
    property string projectiveHoverAxis: ""
    property bool moveModalActive: false
    property string moveModalAxis: ""
    property real moveModalStartX: 0.0
    property real moveModalStartY: 0.0
    property real pointerScreenX: 0.0
    property real pointerScreenY: 0.0
    property real pointerPageX: 0.0
    property real pointerPageY: 0.0
    readonly property bool pointerOnBlock: {
        if (!root.textCanvasGesture || root.pageWidth <= 0 || root.zoom <= 0)
            return false
        return MainWindow.hitTestBlock(
            (root.pointerScreenX - root.panX) / root.zoom,
            (root.pointerScreenY - root.panY) / root.zoom) >= 0
    }
    property int inlineEditBlockId: -1
    property string inlineEditText: ""
    property real inlineEditBlockX: 0.0
    property real inlineEditBlockY: 0.0
    property real inlineEditBlockW: 0.0
    property real inlineEditBlockH: 0.0
    property var inlineLayout: ({ text: "", vertical: false, bands: [] })
    property int inlineCursorPos: 0
    property int inlineAnchorPos: 0
    property int inlineCaretAffinity: 0
    property int inlineSelectStart: 0
    property int inlinePreeditBase: 0
    property string inlinePreeditText: ""
    property bool inlineLoading: false
    property bool inlineSyncing: false
    property bool inlineSelecting: false
    property bool inlineCaretOn: true
    readonly property var gridDisplayPoints: {
        root.gridRefreshToken
        root.gridDragIndex
        root.gridPreviewPoints
        root.gridModalActive
        root.gridModalPoints
        if (root.gridModalActive && root.gridModalPoints.length > 0)
            return MainWindow.gridDisplayPointsForPoints(root.gridModalPoints)
        if (root.gridDragIndex >= 0 && root.gridPreviewPoints.length > 0)
            return MainWindow.gridDisplayPointsForPoints(root.gridPreviewPoints)
        return MainWindow.selectedGridDisplayPoints
    }
    readonly property var gridMeshLines: {
        root.gridRefreshToken
        root.gridDragIndex
        root.gridPreviewPoints
        root.gridModalActive
        root.gridModalPoints
        if (root.gridModalActive && root.gridModalPoints.length > 0)
            return MainWindow.gridMeshLinesForPoints(root.gridModalPoints)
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

    // Pen / shape-fill drawing layer (upstream drawingLayer); shares the
    // editing-layer opacity and is baked into the page image on save.
    Image {
        id: drawingImage
        objectName: "drawingImage"
        x: root.panX
        y: root.panY
        width: root.pageWidth * root.zoom
        height: root.pageHeight * root.zoom
        source: root.drawingLayerUrl
        opacity: root.textOpacity
        asynchronous: true
        cache: false
        smooth: true
        fillMode: Image.Stretch
        visible: root.pageWidth > 0 && source !== ""
    }

    // Magic wand hover preview (pale overlay of the region a click selects).
    Image {
        id: wandPreviewImage
        objectName: "wandPreviewImage"
        x: root.panX + (root.wandPreviewRect.length >= 4
            ? root.wandPreviewRect[0] * root.zoom : 0)
        y: root.panY + (root.wandPreviewRect.length >= 4
            ? root.wandPreviewRect[1] * root.zoom : 0)
        width: root.wandPreviewRect.length >= 4
            ? root.wandPreviewRect[2] * root.zoom : 0
        height: root.wandPreviewRect.length >= 4
            ? root.wandPreviewRect[3] * root.zoom : 0
        source: root.wandTool ? root.wandPreviewUrl : ""
        cache: false
        smooth: true
        fillMode: Image.Stretch
        visible: root.wandTool && root.pageWidth > 0
                 && root.wandPreviewUrl !== ""
                 && root.wandPreviewRect.length >= 4
        z: 3
    }

    Timer {
        id: wandPreviewTimer
        interval: 60
        repeat: false
        onTriggered: {
            if (root.wandTool && root.pageWidth > 0
                    && root.insideImage(root.pointerScreenX, root.pointerScreenY))
                MainWindow.updateMagicWandPreview(
                    root.pointerPageX, root.pointerPageY
                )
            else
                MainWindow.clearMagicWandPreview()
        }
    }

    // Staged rectangle selection preview (segmentation mask, not committed yet).
    Image {
        id: stagedMaskPreview
        objectName: "stagedMaskPreview"
        x: root.panX + MainWindow.stagedRectX * root.zoom
        y: root.panY + MainWindow.stagedRectY * root.zoom
        width: MainWindow.stagedRectWidth * root.zoom
        height: MainWindow.stagedRectHeight * root.zoom
        source: MainWindow.stagedRectPreviewUrl
        visible: root.paintMode && root.drawingTool === "rect" && source !== ""
        cache: false
        asynchronous: false
        smooth: true
        fillMode: Image.Stretch
        z: 4
    }

    // Interactive inpaint busy badge (worker runs outside the QML process).
    Rectangle {
        id: inpaintBusyBanner
        objectName: "inpaintBusyBanner"
        visible: MainWindow.inpaintBusy
        anchors.top: parent.top
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.topMargin: Theme.space3
        width: inpaintBusyRow.implicitWidth + 2 * Theme.space3
        height: inpaintBusyRow.implicitHeight + 2 * Theme.space1
        radius: Theme.radiusMd
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.accent
        opacity: 0.95
        z: 60

        RowLayout {
            id: inpaintBusyRow
            anchors.centerIn: parent
            spacing: Theme.space2

            Text {
                id: inpaintBusyText
                text: {
                    var stage = MainWindow.inpaintStage
                    var label = qsTranslate("DrawingPanel", "Repairing...")
                    if (stage === "preparing")
                        label = qsTranslate("DrawingPanel", "Preparing")
                    else if (stage === "loading_model")
                        label = qsTranslate("DrawingPanel", "Loading model")
                    else if (stage === "inferring")
                        label = qsTranslate("DrawingPanel", "Inferring")
                    else if (stage === "writing_result")
                        label = qsTranslate("DrawingPanel", "Writing result")
                    return label + " · " + MainWindow.inpaintElapsedSeconds + "s"
                }
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textPrimary
            }
            Rectangle {
                id: cancelInpaintButton
                objectName: "canvasCancelInpaintButton"
                Layout.preferredWidth: cancelInpaintText.implicitWidth
                                      + 2 * Theme.space2
                Layout.preferredHeight: Theme.controlHeightSm
                radius: Theme.radiusSm
                color: cancelMouse.containsMouse ? Theme.bgHover : Theme.bgInput
                border.width: 1
                border.color: Theme.border
                Text {
                    id: cancelInpaintText
                    anchors.centerIn: parent
                    text: qsTranslate("DrawingPanel", "Cancel repair")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                }
                MouseArea {
                    id: cancelMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: MainWindow.cancelInpaint()
                }
            }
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
        previewAngle: root.rotatingBlock
                      ? root.rotatePreviewAngle
                      : (root.resizeBlockId >= 0
                         ? (MainWindow.blockAngle(root.resizeBlockId) || 0) : 0)
        editingBlockId: root.inlineEditBlockId
        handleBlockId: MainWindow.selectedBlockCount === 1
                       ? MainWindow.singleSelectedBlockId : -1
        bubbleEditBlockId: root.bubbleEditActive ? MainWindow.singleSelectedBlockId : -1
        hoveredBlockId: MainWindow.hoveredBlockId
    }

    HoverHandler {
        id: canvasHover
        onPointChanged: {
            if (!MainWindow.textEditMode || root.paintMode || root.gridEditActive
                    || root.inlineEditBlockId >= 0 || root.panning
                    || root.rotatingBlock || root.resizingBlock
                    || root.draggingBlock || root.creatingBlock) {
                MainWindow.setHoveredBlock(-1)
                return
            }
            const p = point.position
            const px = (p.x - root.panX) / root.zoom
            const py = (p.y - root.panY) / root.zoom
            MainWindow.setHoveredBlock(MainWindow.hitTestBlock(px, py))
        }
        onHoveredChanged: {
            if (!hovered)
                MainWindow.setHoveredBlock(-1)
        }
    }

    // Manual text block creation preview (right-drag in text block mode).
    Rectangle {
        id: createBlockPreview
        objectName: "createBlockPreview"
        visible: root.creatingBlock
        x: root.panX + Math.min(root.createStartX, root.createEndX) * root.zoom
        y: root.panY + Math.min(root.createStartY, root.createEndY) * root.zoom
        width: Math.abs(root.createEndX - root.createStartX) * root.zoom
        height: Math.abs(root.createEndY - root.createStartY) * root.zoom
        color: "transparent"
        border.width: 2
        border.color: Theme.accent
        z: 15
    }

    // Canvas scrollbars: replace upstream QGraphicsView scroll bars, mapped to
    // panX/panY including the 30% overflow-mode scene margin.
    Rectangle {
        id: hScrollBar
        objectName: "canvasHScrollBar"
        visible: root.hScrollVisible
        z: 30
        x: Theme.space1
        y: root.height - Theme.space1 - root.scrollBarSize
        width: root.hBarWidth
        height: root.scrollBarSize
        radius: height / 2
        color: Theme.withAlpha(Theme.textMuted, 0.12)

        Rectangle {
            id: hScrollThumb
            objectName: "canvasHScrollThumb"
            x: root.hThumbX
            width: root.hThumbW
            height: parent.height
            radius: height / 2
            color: hThumbMouse.pressed
                   ? Theme.accent : Theme.withAlpha(Theme.textMuted, 0.55)

            MouseArea {
                id: hThumbMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onPressed: function(mouse) {
                    root.scrollDragPan = root.panX
                    root.scrollDragStart = mouse.x
                }
                onPositionChanged: function(mouse) {
                    if (!pressed)
                        return
                    const travel = Math.max(1, root.hBarWidth - root.hThumbW)
                    const denom = root.sceneContentW - root.width
                    root.panX = root.scrollDragPan
                            - (mouse.x - root.scrollDragStart) * denom / travel
                    root.clampPan()
                }
            }
        }
    }

    Rectangle {
        id: vScrollBar
        objectName: "canvasVScrollBar"
        visible: root.vScrollVisible
        z: 30
        x: root.width - Theme.space1 - root.scrollBarSize
        y: Theme.space1
        width: root.scrollBarSize
        height: root.vBarHeight
        radius: width / 2
        color: Theme.withAlpha(Theme.textMuted, 0.12)

        Rectangle {
            id: vScrollThumb
            objectName: "canvasVScrollThumb"
            y: root.vThumbY
            width: parent.width
            height: root.vThumbH
            radius: width / 2
            color: vThumbMouse.pressed
                   ? Theme.accent : Theme.withAlpha(Theme.textMuted, 0.55)

            MouseArea {
                id: vThumbMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onPressed: function(mouse) {
                    root.scrollDragPan = root.panY
                    root.scrollDragStart = mouse.y
                }
                onPositionChanged: function(mouse) {
                    if (!pressed)
                        return
                    const travel = Math.max(1, root.vBarHeight - root.vThumbH)
                    const denom = root.sceneContentH - root.height
                    root.panY = root.scrollDragPan
                            - (mouse.y - root.scrollDragStart) * denom / travel
                    root.clampPan()
                }
            }
        }
    }

    // Live pen stroke / shape-fill preview (committed on release).
    Canvas {
        id: drawingPreviewCanvas
        objectName: "drawingPreviewCanvas"
        anchors.fill: parent
        visible: root.penDrawing || root.shapeDragging
        antialiasing: true

        Connections {
            target: root
            function onPenDrawingChanged() { drawingPreviewCanvas.requestPaint() }
            function onPenPointsChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeDraggingChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeStartXChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeStartYChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeEndXChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeEndYChanged() { drawingPreviewCanvas.requestPaint() }
            function onPenColorChanged() { drawingPreviewCanvas.requestPaint() }
            function onPenAlphaChanged() { drawingPreviewCanvas.requestPaint() }
            function onPenSizeChanged() { drawingPreviewCanvas.requestPaint() }
            function onPenShapeChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeFillColorChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeFillAlphaChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeFillShapeChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeBorderEnabledChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeBorderWidthChanged() { drawingPreviewCanvas.requestPaint() }
            function onShapeBorderColorChanged() { drawingPreviewCanvas.requestPaint() }
        }

        onPaint: {
            const ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            if (root.penDrawing && root.penPoints.length > 0) {
                const pts = root.penPoints
                const lw = Math.max(1.0, root.penSize * root.zoom)
                ctx.save()
                ctx.globalAlpha = root.penErase
                                ? 0.45
                                : Math.max(0.05, root.penAlpha / 255.0)
                ctx.fillStyle = root.penErase ? "#e1583e" : root.penColor
                ctx.strokeStyle = root.penErase ? "#e1583e" : root.penColor
                const toScreen = function(pt) {
                    return [
                        root.panX + pt[0] * root.zoom,
                        root.panY + pt[1] * root.zoom
                    ]
                }
                if (root.penShape === "rect") {
                    for (let i = 0; i < pts.length; ++i) {
                        const s = toScreen(pts[i])
                        ctx.fillRect(s[0] - lw / 2, s[1] - lw / 2, lw, lw)
                    }
                } else if (pts.length === 1) {
                    const s = toScreen(pts[0])
                    ctx.beginPath()
                    ctx.arc(s[0], s[1], lw / 2, 0, Math.PI * 2)
                    ctx.fill()
                } else {
                    ctx.lineWidth = lw
                    ctx.lineCap = "round"
                    ctx.lineJoin = "round"
                    ctx.beginPath()
                    const first = toScreen(pts[0])
                    ctx.moveTo(first[0], first[1])
                    for (let i = 1; i < pts.length; ++i) {
                        const s = toScreen(pts[i])
                        ctx.lineTo(s[0], s[1])
                    }
                    ctx.stroke()
                }
                ctx.restore()
            }
            if (root.shapeDragging) {
                const x1 = Math.min(root.shapeStartX, root.shapeEndX)
                const y1 = Math.min(root.shapeStartY, root.shapeEndY)
                const w = Math.abs(root.shapeEndX - root.shapeStartX)
                const h = Math.abs(root.shapeEndY - root.shapeStartY)
                const sx = root.panX + x1 * root.zoom
                const sy = root.panY + y1 * root.zoom
                const sw = w * root.zoom
                const sh = h * root.zoom
                ctx.save()
                ctx.beginPath()
                if (root.shapeFillShape === "ellipse")
                    ctx.ellipse(sx, sy, sw / 2, sh / 2, 0, 0, Math.PI * 2)
                else
                    ctx.rect(sx, sy, sw, sh)
                if (root.shapeErase) {
                    ctx.globalAlpha = 0.35
                    ctx.fillStyle = "#e1583e"
                    ctx.fill()
                } else {
                    ctx.globalAlpha = Math.max(
                        0.05, root.shapeFillAlpha / 255.0
                    )
                    ctx.fillStyle = root.shapeFillColor
                    ctx.fill()
                    if (root.shapeBorderEnabled
                            && root.shapeBorderWidth > 0) {
                        ctx.globalAlpha = 1.0
                        ctx.lineWidth = Math.max(
                            1.0, root.shapeBorderWidth * root.zoom
                        )
                        ctx.strokeStyle = root.shapeBorderColor
                        ctx.stroke()
                    }
                }
                ctx.restore()
            }
        }
    }

    // Live paint preview (stroke / rectangle / brush cursor outline).
    Canvas {
        id: maskPreviewCanvas
        objectName: "maskPreviewCanvas"
        anchors.fill: parent
        visible: root.maskPreviewActive || root.adjustingBrush
                 || ((root.strokeTool || root.penTool)
                     && root.maskHover && !root.panning)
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
                    var lw = Math.max(1.0, root.activeBrushSize * root.zoom)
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
            if ((root.strokeTool || (root.drawingActive && root.drawingTool === "rect")
                    || root.adjustingBrush || root.penTool)
                    && root.maskHover && !root.panning) {
                var cursorSize = root.penTool ? root.penSize : root.activeBrushSize
                var radius = Math.max(2.0, cursorSize * root.zoom / 2.0)
                var rectShape = root.penTool
                    ? root.penShape === "rect"
                    : (root.brushShape === "rect" && root.drawingTool !== "rect")
                ctx.globalAlpha = 0.9
                ctx.strokeStyle = root.penTool ? root.penColor : root.maskColor
                ctx.lineWidth = 1.0
                ctx.beginPath()
                if (rectShape) {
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

    Timer {
        id: renderScaleTimer
        interval: 120
        repeat: false
        onTriggered: MainWindow.setCanvasRenderScale(
            root.zoom * Screen.devicePixelRatio)
    }

    onZoomChanged: {
        renderScaleTimer.restart()
        root.requestInlineOverlayPaint()
        if (!(root.pageWidth > 0 && root.pageHeight > 0))
            return
        zoomToast.active = true
        zoomToastTimer.restart()
    }

    // ── mouse / wheel interaction ─────────────────────────────
    MouseArea {
        id: canvasMouse
        objectName: "canvasMouse"
        anchors.fill: parent
        focus: true
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.MiddleButton | Qt.RightButton
        cursorShape: root.panning ? Qt.ClosedHandCursor
                   : root.rotatingBlock ? Qt.ClosedHandCursor
                   : root.resizingBlock ? root.handleCursor(root.resizeHandle)
                   : root.hoverHandle >= 0 ? root.handleCursor(root.hoverHandle)
                   : (root.projectiveModalActive || root.moveModalActive)
                     ? Qt.ClosedHandCursor
                   : (root.projectiveEditActive && root.projectiveHoverAxis !== "")
                     ? Qt.OpenHandCursor
                   : (root.alignModeActive || root.drawingActive || root.redetectMode)
                     ? Qt.CrossCursor
                   : (root.textCanvasGesture && !root.pointerOnBlock
                      && !root.draggingBlock && !root.rubberBandActive
                      && !root.creatingBlock)
                     ? Qt.OpenHandCursor
                   : Qt.ArrowCursor

        Keys.onPressed: function(event) {
            const alt = (event.modifiers & Qt.AltModifier) !== 0
            const ctrl = (event.modifiers & Qt.ControlModifier) !== 0
            const shift = (event.modifiers & Qt.ShiftModifier) !== 0
            if (event.key === Qt.Key_Escape) {
                if (root.moveModalActive) {
                    root.finishMoveModal(false)
                    event.accepted = true
                    return
                }
                if (root.gridModalActive) {
                    root.finishGridModal(false)
                    event.accepted = true
                    return
                }
                if (root.projectiveModalActive) {
                    root.finishProjectiveModal(false)
                    event.accepted = true
                    return
                }
                if (root.gridEditActive) {
                    if (root.gridDragIndex >= 0)
                        root.finishGridDrag(false)
                    else
                        MainWindow.selectTransform(-1)
                    event.accepted = true
                    return
                }
                if (root.rotatingBlock) {
                    root.rotatingBlock = false
                    root.rotateBlockId = -1
                    root.rotatePreviewActive = false
                    event.accepted = true
                    return
                }
                if (root.resizingBlock) {
                    root.resizingBlock = false
                    root.resizePreviewActive = false
                    root.resizeHandle = -1
                    event.accepted = true
                    return
                }
                if (root.creatingBlock) {
                    root.creatingBlock = false
                    root.contextMenuPressHandled = false
                    event.accepted = true
                    return
                }
                if (root.adjustingBrush) {
                    root.adjustingBrush = false
                    maskPreviewCanvas.requestPaint()
                    event.accepted = true
                    return
                }
                if (root.penDrawing || root.shapeDragging) {
                    root.clearDrawingGesture()
                    event.accepted = true
                    return
                }
                if (root.maskPreviewActive || root.redetectDragActive
                        || root.panning || root.rubberBandActive) {
                    root.maskPreviewActive = false
                    root.redetectDragActive = false
                    root.panning = false
                    root.rubberBandActive = false
                    root.maskLineAnchor = null
                    root.clearMaskPreview()
                    event.accepted = true
                    return
                }
                if (root.inlineEditBlockId >= 0) {
                    root.endInlineEdit()
                    event.accepted = true
                }
                return
            }
            if (!MainWindow.textEditMode || root.paintMode)
                return
            if (!alt && !ctrl && !shift) {
                if (root.gridModalActive) {
                    if (event.key === Qt.Key_X || event.key === Qt.Key_Y) {
                        root.constrainGridModalAxis(
                            event.key === Qt.Key_X ? "x" : "y"
                        )
                        event.accepted = true
                        return
                    }
                    if (event.key === Qt.Key_G || event.key === Qt.Key_R
                            || event.key === Qt.Key_S) {
                        root.startGridModal(
                            event.key === Qt.Key_G ? "translate"
                            : (event.key === Qt.Key_R ? "rotate" : "scale")
                        )
                        event.accepted = true
                        return
                    }
                } else if (root.gridEditActive) {
                    if (event.key === Qt.Key_G || event.key === Qt.Key_R
                            || event.key === Qt.Key_S) {
                        root.startGridModal(
                            event.key === Qt.Key_G ? "translate"
                            : (event.key === Qt.Key_R ? "rotate" : "scale")
                        )
                        event.accepted = true
                        return
                    }
                }
                if (root.projectiveModalActive) {
                    if (event.key === Qt.Key_X || event.key === Qt.Key_Y
                            || event.key === Qt.Key_Z) {
                        root.constrainProjectiveAxis(
                            event.key === Qt.Key_X ? "x"
                            : (event.key === Qt.Key_Y ? "y" : "z")
                        )
                        event.accepted = true
                        return
                    }
                    if (event.key === Qt.Key_R || event.key === Qt.Key_S) {
                        root.startProjectiveModal(
                            event.key === Qt.Key_R ? "rotate" : "scale", ""
                        )
                        event.accepted = true
                        return
                    }
                } else if (root.projectiveEditActive) {
                    if (event.key === Qt.Key_R || event.key === Qt.Key_S) {
                        root.startProjectiveModal(
                            event.key === Qt.Key_R ? "rotate" : "scale", ""
                        )
                        event.accepted = true
                        return
                    }
                }
                if (root.moveModalActive) {
                    if (event.key === Qt.Key_Return
                            || event.key === Qt.Key_Enter) {
                        root.finishMoveModal(true)
                        event.accepted = true
                        return
                    }
                    if (event.key === Qt.Key_X || event.key === Qt.Key_Y) {
                        root.moveModalAxis = event.key === Qt.Key_X ? "x" : "y"
                        root.updateMoveModal()
                        event.accepted = true
                        return
                    }
                    if (event.key === Qt.Key_R || event.key === Qt.Key_S) {
                        root.finishMoveModal(false)
                        event.accepted = true
                        return
                    }
                } else if (!root.gridEditActive && !root.gridModalActive
                        && MainWindow.selectedBlockCount > 0
                        && event.key === Qt.Key_G) {
                    root.startMoveModal()
                    event.accepted = true
                    return
                }
            }
            if (ctrl && !alt && (event.key === Qt.Key_C || event.key === Qt.Key_V)) {
                const cmd = event.key === Qt.Key_C
                          ? (shift ? "copy_src" : "copy")
                          : (shift ? "paste_src" : "paste")
                MainWindow.runContextMenuCommand(cmd)
                event.accepted = true
                return
            }
            if (alt && !ctrl && (event.key === Qt.Key_W || event.key === Qt.Key_A
                    || event.key === Qt.Key_Left || event.key === Qt.Key_Up)) {
                MainWindow.switchSelectedBlock(-1)
                event.accepted = true
                return
            }
            if (alt && !ctrl && (event.key === Qt.Key_S || event.key === Qt.Key_D
                    || event.key === Qt.Key_Right || event.key === Qt.Key_Down)) {
                MainWindow.switchSelectedBlock(1)
                event.accepted = true
                return
            }
            if (!alt && !ctrl && !shift) {
                let dx = 0
                let dy = 0
                if (event.key === Qt.Key_Left) dx = -1
                else if (event.key === Qt.Key_Right) dx = 1
                else if (event.key === Qt.Key_Up) dy = -1
                else if (event.key === Qt.Key_Down) dy = 1
                if (dx !== 0 || dy !== 0) {
                    if (MainWindow.moveSelectedBlocksByKey(dx, dy))
                        event.accepted = true
                    return
                }
                if (event.key === Qt.Key_O) {
                    const nextOpacity = MainWindow.textLayerOpacity === 0 ? 100 : 0
                    MainWindow.setTextLayerOpacity(nextOpacity)
                    MainWindow.setOriginalCompare(100 - nextOpacity)
                    event.accepted = true
                    return
                }
                if (event.key >= Qt.Key_0 && event.key <= Qt.Key_9) {
                    const digit = event.key - Qt.Key_0
                    MainWindow.applyStylePreset((digit - 1 + 10) % 10)
                    event.accepted = true
                    return
                }
                if (event.key === Qt.Key_N) {
                    MainWindow.runContextMenuCommand("seq_badge")
                    event.accepted = true
                    return
                }
            }
        }

        onPressed: function(mouse) {
            canvasMouse.forceActiveFocus()
            root.cancelPendingFit()
            if (mouse.button === Qt.RightButton)
                root.contextMenuPressHandled = false
            if (root.gridModalActive || root.projectiveModalActive
                    || root.moveModalActive) {
                if (mouse.button === Qt.LeftButton) {
                    if (root.moveModalActive)
                        root.finishMoveModal(true)
                    else if (root.gridModalActive)
                        root.finishGridModal(true)
                    else
                        root.finishProjectiveModal(true)
                    mouse.accepted = true
                    return
                }
                if (mouse.button === Qt.RightButton) {
                    if (root.moveModalActive)
                        root.finishMoveModal(false)
                    else if (root.gridModalActive)
                        root.finishGridModal(false)
                    else
                        root.finishProjectiveModal(false)
                    mouse.accepted = true
                    return
                }
            }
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
            if (mouse.button === Qt.RightButton && MainWindow.textEditMode
                    && !root.paintMode && MainWindow.textBlockMode
                    && MainWindow.selectedBlockCount === 0 && !root.redetectMode) {
                const startPoint = root.clampedPagePoint(mouse.x, mouse.y)
                root.creatingBlock = true
                root.createStartX = startPoint[0]
                root.createStartY = startPoint[1]
                root.createEndX = startPoint[0]
                root.createEndY = startPoint[1]
                root.contextMenuPressHandled = true
                mouse.accepted = true
                return
            }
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
                if (root.penTool) {
                    if ((mouse.button === Qt.LeftButton
                            || mouse.button === Qt.RightButton)
                            && root.insideImage(mouse.x, mouse.y)) {
                        root.beginPenStroke(mouse)
                        mouse.accepted = true
                    }
                    return
                }
                if (root.shapeTool) {
                    if ((mouse.button === Qt.LeftButton
                            || mouse.button === Qt.RightButton)
                            && root.insideImage(mouse.x, mouse.y)) {
                        root.beginShapeDrag(mouse)
                        mouse.accepted = true
                    }
                    return
                }
                if (root.wandTool) {
                    if ((mouse.button === Qt.LeftButton
                            || mouse.button === Qt.RightButton)
                            && root.insideImage(mouse.x, mouse.y)) {
                        const px = (mouse.x - root.panX) / root.zoom
                        const py = (mouse.y - root.panY) / root.zoom
                        MainWindow.magicWandClick(
                            px, py, mouse.button === Qt.RightButton
                        )
                        mouse.accepted = true
                    }
                    return
                }
                if (root.strokeTool && mouse.button === Qt.LeftButton
                        && (mouse.modifiers & Qt.AltModifier) !== 0) {
                    root.adjustingBrush = true
                    root.brushAdjustStartX = mouse.x
                    root.brushAdjustStartSize = root.brushSize
                    root.brushAdjustPreviewSize = root.brushSize
                    root.maskHover = true
                    root.maskHoverX = mouse.x
                    root.maskHoverY = mouse.y
                    maskPreviewCanvas.requestPaint()
                    mouse.accepted = true
                    return
                }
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
            if (mouse.button === Qt.RightButton) {
                if (!root.rightBoxSelectEligible(mouse.x, mouse.y))
                    return
                const px = (mouse.x - root.panX) / root.zoom
                const py = (mouse.y - root.panY) / root.zoom
                root.pressX = mouse.x
                root.pressY = mouse.y
                root.pressBlockId = -1
                root.draggingBlock = false
                root.dragMoved = false
                root.dragDx = 0
                root.dragDy = 0
                root.rubberBandActive = true
                root.rubberStartX = px
                root.rubberStartY = py
                root.rubberEndX = px
                root.rubberEndY = py
                mouse.accepted = true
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
            if (mouse.button === Qt.LeftButton && root.projectiveEditActive) {
                const axis = root.projectiveRingAt(mouse.x, mouse.y)
                if (axis !== "") {
                    root.pointerPageX = px
                    root.pointerPageY = py
                    if (MainWindow.beginProjectiveModal("rotate", px, py, axis)) {
                        root.projectiveModalMode = "rotate"
                        root.projectiveModalAxis = axis
                        root.projectiveModalActive = true
                        root.projectiveRingDragging = true
                        projectiveTransformCanvas.requestPaint()
                        mouse.accepted = true
                        return
                    }
                }
            }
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

            // Resize/rotate handles of the single selected block take priority.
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
                    if (handle >= 8) {
                        const cx = rect[0] + rect[2] / 2
                        const cy = rect[1] + rect[3] / 2
                        const angle0 = MainWindow.blockAngle(id) || 0
                        root.rotatingBlock = true
                        root.rotateBlockId = id
                        root.rotateCenterX = cx
                        root.rotateCenterY = cy
                        root.rotateOriginalAngle = angle0
                        root.rotatePreviewAngle = angle0
                        root.rotateStartPointerAngle =
                            Math.atan2(py - cy, px - cx) * 180 / Math.PI
                        root.rotatePreviewActive = false
                        root.pressBlockId = id
                        mouse.accepted = true
                        return
                    }
                    resizeDebounceTimer.stop()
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
                root.panning = true
                root.pressX = mouse.x
                root.pressY = mouse.y
                root.startPanX = root.panX
                root.startPanY = root.panY
                root.pressBlockId = -1
                root.draggingBlock = false
            }
            mouse.accepted = true
        }

        onPositionChanged: function(mouse) {
            root.pointerScreenX = mouse.x
            root.pointerScreenY = mouse.y
            if (root.pageWidth > 0 && root.zoom > 0) {
                root.pointerPageX = (mouse.x - root.panX) / root.zoom
                root.pointerPageY = (mouse.y - root.panY) / root.zoom
            }
            if (root.wandTool) {
                if (root.insideImage(mouse.x, mouse.y))
                    wandPreviewTimer.restart()
                else {
                    wandPreviewTimer.stop()
                    MainWindow.clearMagicWandPreview()
                }
            }
            if (root.moveModalActive) {
                root.updateMoveModal()
                return
            }
            if (root.gridModalActive) {
                const norm = root.gridLocalNormalized(mouse.x, mouse.y)
                if (norm) {
                    const points = MainWindow.updateGridModal(norm[0], norm[1])
                    if (points && points.length > 0) {
                        root.gridModalPoints = points
                        root.gridRefreshToken++
                    }
                }
                return
            }
            if (root.projectiveModalActive) {
                if (!root.projectiveRingDragging
                        || (mouse.buttons & Qt.LeftButton)) {
                    MainWindow.updateProjectiveModal(
                        root.pointerPageX, root.pointerPageY
                    )
                    projectiveTransformCanvas.requestPaint()
                }
                return
            }
            if (mouse.buttons === Qt.NoButton) {
                if (root.drawingActive || root.alignModeActive)
                    root.hoverHandle = -1
                else
                    root.hoverHandle = root.handleAt(mouse.x, mouse.y)
                const hoverAxis = root.projectiveEditActive
                    ? root.projectiveRingAt(mouse.x, mouse.y) : ""
                if (hoverAxis !== root.projectiveHoverAxis)
                    root.projectiveHoverAxis = hoverAxis
            }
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
            if (root.penDrawing) {
                const point = root.clampedPagePoint(mouse.x, mouse.y)
                if (root.penPreviewLine && root.penLineStart !== null) {
                    const constrain = (mouse.modifiers & Qt.ControlModifier) !== 0
                    root.penPoints = root.lineMaskPoints(
                        root.penLineStart, point, constrain, root.penSize
                    )
                } else {
                    const pts = root.penPoints.slice()
                    const last = pts.length > 0 ? pts[pts.length - 1] : null
                    const minStep = Math.max(0.5, 1.0 / Math.max(0.01, root.zoom))
                    if (!last || Math.abs(point[0] - last[0]) >= minStep
                            || Math.abs(point[1] - last[1]) >= minStep) {
                        pts.push(point)
                        root.penPoints = pts
                    }
                }
                return
            }
            if (root.shapeDragging) {
                const point = root.clampedPagePoint(mouse.x, mouse.y)
                root.shapeEndX = point[0]
                root.shapeEndY = point[1]
                return
            }
            if (root.panning) {
                root.panX = root.startPanX + (mouse.x - root.pressX)
                root.panY = root.startPanY + (mouse.y - root.pressY)
                root.clampPan()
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
            if (root.adjustingBrush && (mouse.buttons & Qt.LeftButton)) {
                const nextSize = root.brushAdjustStartSize
                                + (mouse.x - root.brushAdjustStartX) / root.zoom
                root.brushAdjustPreviewSize = Math.max(1.0, Math.min(1000.0, nextSize))
                root.maskHover = true
                root.maskHoverX = mouse.x
                root.maskHoverY = mouse.y
                maskPreviewCanvas.requestPaint()
                return
            }
            if (root.creatingBlock && (mouse.buttons & Qt.RightButton)) {
                const endPoint = root.clampedPagePoint(mouse.x, mouse.y)
                root.createEndX = endPoint[0]
                root.createEndY = endPoint[1]
                return
            }
            if (root.rotatingBlock && (mouse.buttons & Qt.LeftButton)) {
                const pageX = (mouse.x - root.panX) / root.zoom
                const pageY = (mouse.y - root.panY) / root.zoom
                const pointerAngle = Math.atan2(
                    pageY - root.rotateCenterY,
                    pageX - root.rotateCenterX) * 180 / Math.PI
                let angle = root.rotateOriginalAngle
                            + (pointerAngle - root.rotateStartPointerAngle)
                angle = ((angle + 540) % 360) - 180
                root.rotatePreviewAngle = angle
                root.rotatePreviewActive = true
                return
            }
            if (root.wandTool)
                return
            if (root.drawingActive) {
                root.maskHover = true
                root.maskHoverX = mouse.x
                root.maskHoverY = mouse.y
                if (root.maskPreviewActive) {
                    if (root.maskPreviewRect) {
                        const endPoint = root.clampedPagePoint(mouse.x, mouse.y)
                        root.maskRectEndX = endPoint[0]
                        root.maskRectEndY = endPoint[1]
                    } else if (root.maskPreviewLine && root.maskLineStart !== null) {
                        const point = root.clampedPagePoint(mouse.x, mouse.y)
                        const ctrl = (mouse.modifiers & Qt.ControlModifier) !== 0
                        root.maskPreviewPoints = root.lineMaskPoints(
                            root.maskLineStart, point, ctrl
                        )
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
                const x0 = root.resizeStartX
                const y0 = root.resizeStartY
                const w0 = root.resizeStartW
                const h0 = root.resizeStartH
                const cx0 = x0 + w0 / 2
                const cy0 = y0 + h0 / 2
                const angle = MainWindow.blockAngle(root.resizeBlockId) || 0
                const pageX = (mouse.x - root.panX) / root.zoom
                const pageY = (mouse.y - root.panY) / root.zoom
                const local = root.rotateCanvasPoint(pageX, pageY, cx0, cy0, -angle)
                const handle = root.resizeHandle
                const left = handle === 0 || handle === 6 || handle === 7
                const right = handle === 2 || handle === 3 || handle === 4
                const top = handle === 0 || handle === 1 || handle === 2
                const bottom = handle === 4 || handle === 5 || handle === 6
                const centerAnchor = (mouse.modifiers & Qt.AltModifier) !== 0
                const minSize = root.resizeMinSize
                let leftEdge = x0
                let topEdge = y0
                let rightEdge = x0 + w0
                let bottomEdge = y0 + h0
                if (centerAnchor) {
                    if (left) {
                        leftEdge = Math.min(local[0], cx0 - minSize)
                        rightEdge = 2 * cx0 - leftEdge
                    } else if (right) {
                        rightEdge = Math.max(local[0], cx0 + minSize)
                        leftEdge = 2 * cx0 - rightEdge
                    }
                    if (top) {
                        topEdge = Math.min(local[1], cy0 - minSize)
                        bottomEdge = 2 * cy0 - topEdge
                    } else if (bottom) {
                        bottomEdge = Math.max(local[1], cy0 + minSize)
                        topEdge = 2 * cy0 - bottomEdge
                    }
                } else {
                    if (left)
                        leftEdge = Math.min(local[0], rightEdge - minSize)
                    else if (right)
                        rightEdge = Math.max(local[0], leftEdge + minSize)
                    if (top)
                        topEdge = Math.min(local[1], bottomEdge - minSize)
                    else if (bottom)
                        bottomEdge = Math.max(local[1], topEdge + minSize)
                }
                const nw = rightEdge - leftEdge
                const nh = bottomEdge - topEdge
                const ncx = leftEdge + nw / 2
                const ncy = topEdge + nh / 2
                const oppIdx = (handle + 4) % 8
                let anchorX = cx0
                let anchorY = cy0
                if (!centerAnchor) {
                    const opp = root.blockHandlePoint(
                        [x0, y0, w0, h0], oppIdx)
                    const rotatedOpp = root.rotateCanvasPoint(
                        opp[0], opp[1], cx0, cy0, angle)
                    anchorX = rotatedOpp[0]
                    anchorY = rotatedOpp[1]
                }
                let movedX = ncx
                let movedY = ncy
                if (!centerAnchor) {
                    const oppNew = root.blockHandlePoint(
                        [leftEdge, topEdge, nw, nh], oppIdx)
                    const rotatedNew = root.rotateCanvasPoint(
                        oppNew[0], oppNew[1], ncx, ncy, angle)
                    movedX = rotatedNew[0]
                    movedY = rotatedNew[1]
                }
                root.previewX = leftEdge + (anchorX - movedX)
                root.previewY = topEdge + (anchorY - movedY)
                root.previewW = nw
                root.previewH = nh
                root.resizePreviewActive = moved
                if (moved)
                    resizeDebounceTimer.restart()
                else
                    resizeDebounceTimer.stop()
                return
            }
            if (root.rubberBandActive) {
                root.rubberEndX = (mouse.x - root.panX) / root.zoom
                root.rubberEndY = (mouse.y - root.panY) / root.zoom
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
                }
            }
        }

        onReleased: function(mouse) {
            if (root.alignModeActive) {
                if (mouse.button === Qt.LeftButton)
                    root.alignDragging = false
                return
            }
            if (root.projectiveRingDragging && root.projectiveModalActive) {
                root.finishProjectiveModal(mouse.button === Qt.LeftButton)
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
            if (root.adjustingBrush) {
                const chosen = root.brushAdjustPreviewSize
                root.adjustingBrush = false
                MainWindow.setBrushSize(chosen)
                maskPreviewCanvas.requestPaint()
                return
            }
            if (root.penDrawing) {
                root.finishPenDrawing()
                return
            }
            if (root.shapeDragging) {
                root.finishShapeDrag()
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
            if (root.rubberBandActive && mouse.button === Qt.RightButton) {
                const moved = root.rubberMoved
                root.rubberBandActive = false
                if (moved) {
                    MainWindow.selectBlocksInRect(
                        root.rubberStartX, root.rubberStartY,
                        root.rubberEndX, root.rubberEndY,
                        false)
                    root.draggingBlock = false
                    root.dragMoved = false
                    root.pressBlockId = -1
                    return
                }
            }
            if (root.creatingBlock) {
                root.creatingBlock = false
                const cdx = Math.abs(root.createEndX - root.createStartX) * root.zoom
                const cdy = Math.abs(root.createEndY - root.createStartY) * root.zoom
                const moved = Math.sqrt(cdx * cdx + cdy * cdy) >= root.dragThreshold
                if (moved) {
                    MainWindow.createTextBlockAt(
                        root.createStartX, root.createStartY,
                        root.createEndX, root.createEndY)
                    root.contextMenuPressHandled = true
                    return
                }
                root.contextMenuPressHandled = false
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
            if (root.rotatingBlock) {
                if (root.rotatePreviewActive)
                    MainWindow.setBlockAngle(root.rotateBlockId, root.rotatePreviewAngle)
                root.rotatingBlock = false
                root.rotateBlockId = -1
                root.rotatePreviewActive = false
                root.pressBlockId = -1
                return
            }
            if (root.resizingBlock) {
                resizeDebounceTimer.stop()
                if (root.resizePreviewActive) {
                    // Single commit point for resize (undo-stack hook).
                    MainWindow.resizeBlock(root.resizeBlockId, root.previewX, root.previewY, root.previewW, root.previewH)
                } else {
                    MainWindow.cancelResizePreview()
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
                root.beginInlineEdit(hit, px, py)
                mouse.accepted = true
            }
        }

        onWheel: function(wheel) {
            root.handleWheel(wheel)
        }

        onExited: {
            root.maskHover = false
            root.hoverHandle = -1
            wandPreviewTimer.stop()
            MainWindow.clearMagicWandPreview()
            maskPreviewCanvas.requestPaint()
        }

        onCanceled: root.resetPointerInteraction()
    }

    function resetPointerInteraction() {
        root.panning = false
        root.draggingBlock = false
        root.dragMoved = false
        root.dragDx = 0
        root.dragDy = 0
        root.rubberBandActive = false
        root.redetectDragActive = false
        resizeDebounceTimer.stop()
        if (root.resizingBlock)
            MainWindow.cancelResizePreview()
        root.resizingBlock = false
        root.resizePreviewActive = false
        root.resizeHandle = -1
        root.rotatingBlock = false
        root.rotateBlockId = -1
        root.rotatePreviewActive = false
        root.creatingBlock = false
        root.adjustingBrush = false
        root.pressBlockId = -1
        root.clearMaskPreview()
        root.alignDragging = false
    }

    function rightBoxSelectEligible(mouseX, mouseY) {
        if (!root.textCanvasGesture || root.creatingBlock)
            return false
        if (MainWindow.textBlockMode && MainWindow.selectedBlockCount === 0)
            return false
        if (root.projectiveEditActive && root.projectiveRingAt(mouseX, mouseY) !== "")
            return false
        if (root.handleAt(mouseX, mouseY) >= 0)
            return false
        return true
    }

    function alignHitGuide(pageX, pageY) {
        if (!root.alignModeActive || root.pageWidth <= 0)
            return false
        const tolerance = root.alignGrabPx / Math.max(0.0001, root.zoom)
        if (root.alignAxis === "y")
            return Math.abs(pageY - root.alignTarget) <= tolerance
        return Math.abs(pageX - root.alignTarget) <= tolerance
    }

    // Debounced resize relayout: the preview outline follows the pointer
    // immediately, while text is re-rendered only after the drag settles.
    Timer {
        id: resizeDebounceTimer
        interval: 120
        repeat: false
        onTriggered: {
            if (root.resizingBlock && root.resizePreviewActive) {
                MainWindow.previewResizeBlock(
                    root.resizeBlockId,
                    root.previewX, root.previewY,
                    root.previewW, root.previewH
                )
            }
        }
    }

    // Inline text editing overlay: the live block texture is painted by
    // BlockOverlay; this layer only owns the hidden input control and draws
    // layout-driven selection, preedit and caret geometry on top of it.
    Item {
        id: inlineEditFrame
        objectName: "inlineTextEditFrame"
        visible: root.inlineEditBlockId >= 0
        z: 20
        x: root.panX + root.inlineEditBlockX * root.zoom
        y: root.panY + root.inlineEditBlockY * root.zoom
        width: Math.max(1, root.inlineEditBlockW * root.zoom)
        height: Math.max(1, root.inlineEditBlockH * root.zoom)
        rotation: root.inlineEditBlockId >= 0
                  ? (MainWindow.blockAngle(root.inlineEditBlockId) || 0)
                  : 0
        transformOrigin: Item.Center

        TextEdit {
            id: inlineEditor
            objectName: "inlineTextEditor"
            anchors.fill: parent
            visible: root.inlineEditBlockId >= 0
            opacity: 0.0
            text: root.inlineEditText
            readOnly: false
            selectByMouse: false
            persistentSelection: false
            clip: true
            cursorVisible: false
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

            onTextChanged: {
                if (root.inlineLoading || root.inlineSyncing)
                    return
                if (root.inlineEditBlockId < 0)
                    return
                if (root.inlinePreeditText.length > 0) {
                    root.inlinePreeditText = ""
                    MainWindow.clearBlockEditPreview(root.inlineEditBlockId)
                }
                root.inlineEditText = text
                MainWindow.setTextEditValue(root.inlineEditBlockId, 1, text)
                root.refreshInlineLayout()
                root.inlineSyncFromEditor()
                root.inlineResetCaretBlink()
            }
            onPreeditTextChanged: root.inlineHandlePreeditChanged(preeditText)
            onActiveFocusChanged: {
                if (!activeFocus && root.inlineEditBlockId >= 0
                        && !root.inlineSelecting)
                    root.endInlineEdit()
            }
            Keys.onPressed: function(event) {
                const alt = (event.modifiers & Qt.AltModifier) !== 0
                const ctrl = (event.modifiers & Qt.ControlModifier) !== 0
                if (alt && !ctrl) {
                    if (event.key === Qt.Key_W || event.key === Qt.Key_A
                            || event.key === Qt.Key_Left || event.key === Qt.Key_Up) {
                        root.endInlineEdit()
                        const target = MainWindow.switchSelectedBlock(-1)
                        if (target >= 0)
                            root.beginInlineEdit(target)
                        event.accepted = true
                        return
                    }
                    if (event.key === Qt.Key_S || event.key === Qt.Key_D
                            || event.key === Qt.Key_Right || event.key === Qt.Key_Down) {
                        root.endInlineEdit()
                        const target = MainWindow.switchSelectedBlock(1)
                        if (target >= 0)
                            root.beginInlineEdit(target)
                        event.accepted = true
                        return
                    }
                }
                if (root.inlineHandleEditorKey(event))
                    event.accepted = true
            }
            Keys.onEscapePressed: function(event) {
                root.endInlineEdit()
                canvasMouse.forceActiveFocus()
                event.accepted = true
            }
        }

        Canvas {
            id: inlineEditCanvas
            objectName: "inlineTextEditCanvas"
            anchors.fill: parent
            visible: root.inlineEditBlockId >= 0
            z: 1

            onPaint: {
                const ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)
                if (root.inlineEditBlockId < 0)
                    return
                const zoom = Math.max(0.0001, root.zoom)
                const selection = root.inlineSelectionRects(
                    root.inlineAnchorPos, root.inlineCursorPos)
                ctx.fillStyle = Theme.withAlpha(Theme.accent, 0.28)
                for (let i = 0; i < selection.length; ++i) {
                    const rect = selection[i]
                    ctx.fillRect(rect.x * zoom, rect.y * zoom,
                                 Math.max(1, rect.w * zoom),
                                 Math.max(1, rect.h * zoom))
                }
                if (root.inlinePreeditText.length > 0) {
                    const pre = root.inlineSelectionRects(
                        root.inlinePreeditBase,
                        root.inlinePreeditBase + root.inlinePreeditText.length)
                    ctx.fillStyle = Theme.withAlpha(Theme.accent, 0.16)
                    for (let i = 0; i < pre.length; ++i) {
                        const rect = pre[i]
                        ctx.fillRect(rect.x * zoom, rect.y * zoom,
                                     Math.max(1, rect.w * zoom),
                                     Math.max(1, rect.h * zoom))
                    }
                }
                if (root.inlineCaretOn || root.inlineSelecting) {
                    const caret = root.inlineCursorRect(
                        root.inlineDisplayCaretOffset(),
                        root.inlineCaretAffinity)
                    ctx.fillStyle = Theme.textPrimary
                    if (caret.v) {
                        ctx.fillRect(caret.x * zoom,
                                     caret.y * zoom - 1,
                                     Math.max(1, caret.w * zoom), 2)
                    } else {
                        ctx.fillRect(caret.x * zoom - 1,
                                     caret.y * zoom,
                                     2, Math.max(1, caret.h * zoom))
                    }
                }
            }
        }

        MouseArea {
            id: inlineEditMouse
            objectName: "inlineTextEditMouse"
            anchors.fill: parent
            z: 2
            acceptedButtons: Qt.LeftButton
            cursorShape: Qt.IBeamCursor
            onPressed: function(mouse) {
                if (root.inlineEditBlockId < 0)
                    return
                inlineEditor.forceActiveFocus()
                root.inlineSelecting = true
                const lx = mouse.x / Math.max(0.0001, root.zoom)
                const ly = mouse.y / Math.max(0.0001, root.zoom)
                const hit = root.inlineHitTestLocal(lx, ly)
                const extend = (mouse.modifiers & Qt.ShiftModifier) !== 0
                root.inlineSelectStart = extend ? root.inlineAnchorPos : hit.offset
                root.inlineSetCursor(hit.offset, root.inlineSelectStart, hit.affinity)
                mouse.accepted = true
            }
            onPositionChanged: function(mouse) {
                if (!root.inlineSelecting)
                    return
                const lx = mouse.x / Math.max(0.0001, root.zoom)
                const ly = mouse.y / Math.max(0.0001, root.zoom)
                const hit = root.inlineHitTestLocal(lx, ly)
                root.inlineSetCursor(hit.offset, root.inlineSelectStart,
                                     hit.affinity)
            }
            onReleased: function(mouse) {
                root.inlineSelecting = false
                root.requestInlineOverlayPaint()
            }
            onDoubleClicked: function(mouse) {
                if (root.inlineEditBlockId < 0)
                    return
                const lx = mouse.x / Math.max(0.0001, root.zoom)
                const ly = mouse.y / Math.max(0.0001, root.zoom)
                const hit = root.inlineHitTestLocal(lx, ly)
                const range = root.inlineWordRange(hit.offset)
                root.inlineSetCursor(range[1], range[0], 0)
            }
            onCanceled: root.inlineSelecting = false
        }

        Timer {
            id: inlineCaretTimer
            interval: 530
            repeat: true
            running: root.inlineEditBlockId >= 0
            onTriggered: {
                root.inlineCaretOn = !root.inlineCaretOn
                root.requestInlineOverlayPaint()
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
                    enabled: !root.gridModalActive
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

    // Selected block projective transform rings (upstream
    // TextProjectiveTransformControl): fixed 68px device-pixel axis rings.
    Canvas {
        id: projectiveTransformCanvas
        objectName: "projectiveTransformCanvas"
        anchors.fill: parent
        z: 6
        visible: root.projectiveEditActive
        antialiasing: true

        Connections {
            target: root
            function onZoomChanged() { projectiveTransformCanvas.requestPaint() }
            function onPanXChanged() { projectiveTransformCanvas.requestPaint() }
            function onPanYChanged() { projectiveTransformCanvas.requestPaint() }
            function onProjectiveHoverAxisChanged() {
                projectiveTransformCanvas.requestPaint()
            }
            function onProjectiveModalAxisChanged() {
                projectiveTransformCanvas.requestPaint()
            }
            function onProjectiveModalActiveChanged() {
                projectiveTransformCanvas.requestPaint()
            }
            function onGridRefreshTokenChanged() {
                projectiveTransformCanvas.requestPaint()
            }
        }
        onVisibleChanged: if (visible) requestPaint()

        onPaint: {
            const ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            if (!root.projectiveEditActive)
                return
            const center = root.projectiveCenterScreen()
            const activeAxis = root.projectiveModalActive
                                ? root.projectiveModalAxis : ""
            const hoverAxis = root.projectiveHoverAxis
            const colors = {
                x: "#dc464b",
                y: "#5abe46",
                z: "#417deb"
            }
            const axes = ["x", "y", "z"]
            for (let a = 0; a < axes.length; ++a) {
                const axis = axes[a]
                const emphasized = axis === activeAxis || axis === hoverAxis
                ctx.globalAlpha = (activeAxis !== "" && axis !== activeAxis)
                    ? 0.27 : (emphasized ? 1.0 : 0.82)
                ctx.strokeStyle = colors[axis]
                ctx.lineWidth = emphasized ? 6.0 : 4.0
                ctx.beginPath()
                const steps = 48
                for (let i = 0; i <= steps; ++i) {
                    const t = i / steps * Math.PI * 2.0
                    const offset = root.projectiveRingOffset(axis, t)
                    const sx = center[0] + offset[0]
                    const sy = center[1] + offset[1]
                    if (i === 0)
                        ctx.moveTo(sx, sy)
                    else
                        ctx.lineTo(sx, sy)
                }
                ctx.stroke()
            }
            if (root.projectiveModalActive) {
                ctx.globalAlpha = 1.0
                ctx.lineWidth = 1.25
                ctx.setLineDash([5, 4])
                if (root.projectiveModalMode === "scale"
                        && root.projectiveModalAxis === "x") {
                    ctx.strokeStyle = colors.x
                    ctx.beginPath()
                    ctx.moveTo(0, center[1])
                    ctx.lineTo(width, center[1])
                    ctx.stroke()
                } else if (root.projectiveModalMode === "scale"
                        && root.projectiveModalAxis === "y") {
                    ctx.strokeStyle = colors.y
                    ctx.beginPath()
                    ctx.moveTo(center[0], 0)
                    ctx.lineTo(center[0], height)
                    ctx.stroke()
                } else {
                    ctx.strokeStyle = "rgba(245,245,245,0.95)"
                    ctx.beginPath()
                    ctx.moveTo(center[0], center[1])
                    ctx.lineTo(root.pointerScreenX, root.pointerScreenY)
                    ctx.stroke()
                }
                ctx.setLineDash([])
                ctx.fillStyle = "#e68723"
                ctx.beginPath()
                ctx.arc(center[0], center[1], 2.5, 0, Math.PI * 2.0)
                ctx.fill()
            }
            ctx.globalAlpha = 1.0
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

    // Right-click canvas menu (legacy ui/context_menu_config.py). Items are
    // created fresh from pcfg.context_menu_order on each open because
    // Menu.removeItem() drops the declarative item's ownership.
    ShellMenu {
        id: canvasContextMenu
        objectName: "canvasContextMenu"
    }

    property var ctxDynamicItems: []
    property var ctxDynamicMenus: []

    Component {
        id: ctxActionItemComponent
        ShellMenuItem {
            property string cmdId: ""
            property bool needSelection: false
            property bool needMulti: false
            property bool needIdle: false
            enabled: (!needSelection || MainWindow.selectedBlockCount > 0)
                     && (!needMulti || MainWindow.selectedBlockCount >= 2)
                     && (!needIdle || !Pipeline.isRunning)
            onTriggered: MainWindow.runContextMenuCommand(cmdId)
        }
    }

    Component {
        id: ctxCheckItemComponent
        ShellMenuItem {
            property string cmdId: "behavior"
            checkable: true
            checked: MainWindow.contextMenuChecked("behavior")
            onTriggered: MainWindow.runContextMenuCommand(cmdId)
        }
    }

    Component {
        id: ctxSeparatorComponent
        MenuSeparator {
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.border
            }
        }
    }

    Component {
        id: ctxAlignMenuComponent
        ShellMenu {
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
    function inlineLayoutObject() {
        return root.inlineLayout || ({ text: "", vertical: false, bands: [] })
    }

    function inlineBands() {
        const layout = root.inlineLayoutObject()
        return layout && layout.bands ? layout.bands : []
    }

    function inlineTextLength() {
        return inlineEditor.text.length
    }

    function inlineHitTestBand(band, lx, ly) {
        const cells = band.cells || []
        if (cells.length === 0)
            return ({ offset: band.s, affinity: 0 })
        if (band.v) {
            if (ly <= cells[0].y)
                return ({ offset: cells[0].s, affinity: 1 })
            const last = cells[cells.length - 1]
            if (ly >= last.y + last.h)
                return ({ offset: last.e, affinity: 0 })
            for (let i = 0; i < cells.length; ++i) {
                const c = cells[i]
                if (ly >= c.y && ly <= c.y + c.h) {
                    const span = Math.max(1, c.e - c.s)
                    const frac = c.h > 0 ? (ly - c.y) / c.h : 0
                    let off = c.s + Math.round(frac * span)
                    off = Math.max(c.s, Math.min(c.e, off))
                    return ({ offset: off, affinity: off <= c.s ? 1 : 0 })
                }
            }
            return ({ offset: last.e, affinity: 0 })
        }
        if (lx <= cells[0].x)
            return ({ offset: cells[0].s, affinity: 1 })
        const lastH = cells[cells.length - 1]
        if (lx >= lastH.x + lastH.w)
            return ({ offset: lastH.e, affinity: 0 })
        for (let i = 0; i < cells.length; ++i) {
            const c = cells[i]
            if (lx >= c.x && lx <= c.x + c.w) {
                const span = Math.max(1, c.e - c.s)
                const frac = c.w > 0 ? (lx - c.x) / c.w : 0
                let off = c.s + Math.round(frac * span)
                off = Math.max(c.s, Math.min(c.e, off))
                return ({ offset: off, affinity: off <= c.s ? 1 : 0 })
            }
        }
        return ({ offset: lastH.e, affinity: 0 })
    }

    function inlineHitTestLocal(lx, ly) {
        const bands = root.inlineBands()
        if (bands.length === 0)
            return ({ offset: 0, affinity: 0 })
        let best = bands[0]
        let bestScore = 1e12
        for (let i = 0; i < bands.length; ++i) {
            const b = bands[i]
            const cx = b.x + b.w / 2
            const cy = b.y + b.h / 2
            let dx = 0
            if (lx < b.x) dx = b.x - lx
            else if (lx > b.x + b.w) dx = lx - (b.x + b.w)
            let dy = 0
            if (ly < b.y) dy = b.y - ly
            else if (ly > b.y + b.h) dy = ly - (b.y + b.h)
            const score = (b.v ? (dx * 4 + dy * 0.15) : (dy * 4 + dx * 0.15))
                + 0.001 * Math.abs(cx - lx) + 0.001 * Math.abs(cy - ly)
            if (score < bestScore) {
                bestScore = score
                best = b
            }
        }
        return root.inlineHitTestBand(best, lx, ly)
    }

    function inlineBandForOffset(offset, affinity) {
        const bands = root.inlineBands()
        if (bands.length === 0)
            return null
        let fallback = null
        for (let i = 0; i < bands.length; ++i) {
            const b = bands[i]
            if (offset < b.s || offset > b.e)
                continue
            if (fallback === null)
                fallback = b
            if (affinity === 1 && offset === b.s)
                return b
            if (affinity !== 1 && offset === b.e)
                return b
            if (offset > b.s && offset < b.e)
                return b
        }
        return fallback !== null ? fallback : bands[bands.length - 1]
    }

    function inlineCaretForBand(band, offset) {
        const cells = band.cells || []
        if (cells.length === 0) {
            if (band.v)
                return ({ x: band.x, y: band.y, w: band.w, h: 1, v: true })
            const x = offset >= band.e ? band.x + band.w : band.x
            return ({ x: x, y: band.y, w: 1, h: band.h, v: false })
        }
        let chosen = cells[cells.length - 1]
        for (let i = 0; i < cells.length; ++i) {
            const c = cells[i]
            if (offset >= c.s && offset <= c.e) {
                chosen = c
                break
            }
        }
        if (offset <= cells[0].s)
            chosen = cells[0]
        const span = Math.max(1, chosen.e - chosen.s)
        const frac = Math.max(0, Math.min(1, (offset - chosen.s) / span))
        if (band.v) {
            const y = chosen.y + frac * chosen.h
            return ({ x: chosen.x, y: y, w: chosen.w, h: 1, v: true })
        }
        const x = chosen.x + frac * chosen.w
        return ({ x: x, y: chosen.y, w: 1, h: chosen.h, v: false })
    }

    function inlineCursorRect(offset, affinity) {
        const bands = root.inlineBands()
        if (bands.length === 0)
            return ({ x: 0, y: 0, w: 1, h: 12, v: false })
        let fallback = null
        for (let i = 0; i < bands.length; ++i) {
            const b = bands[i]
            if (offset < b.s || offset > b.e)
                continue
            const rect = root.inlineCaretForBand(b, offset)
            if (fallback === null)
                fallback = rect
            if (affinity === 1 && offset === b.s)
                return rect
            if (affinity !== 1 && offset === b.e)
                return rect
            if (offset > b.s && offset < b.e)
                return rect
        }
        if (fallback !== null)
            return fallback
        const last = bands[bands.length - 1]
        return root.inlineCaretForBand(last, last.e)
    }

    function inlineSelectionRects(a, b) {
        const lo = Math.max(0, Math.min(a, b))
        const hi = Math.max(a, b)
        const rects = []
        if (hi <= lo)
            return rects
        const bands = root.inlineBands()
        for (let bi = 0; bi < bands.length; ++bi) {
            const band = bands[bi]
            const cells = band.cells || []
            for (let ci = 0; ci < cells.length; ++ci) {
                const c = cells[ci]
                if (c.e <= lo || c.s >= hi)
                    continue
                const span = Math.max(1, c.e - c.s)
                const a0 = Math.max(0, lo - c.s)
                const a1 = Math.min(span, hi - c.s)
                if (a1 <= a0)
                    continue
                const f0 = a0 / span
                const f1 = a1 / span
                if (band.v)
                    rects.push({
                        x: c.x, y: c.y + f0 * c.h, w: c.w,
                        h: Math.max(1, (f1 - f0) * c.h), v: true
                    })
                else
                    rects.push({
                        x: c.x + f0 * c.w, y: c.y,
                        w: Math.max(1, (f1 - f0) * c.w), h: c.h, v: false
                    })
            }
        }
        return rects
    }

    function inlineCharClass(ch) {
        if (!ch)
            return 0
        if (/\s/.test(ch))
            return 1
        if (/[A-Za-z0-9_]/.test(ch))
            return 2
        const code = ch.charCodeAt(0)
        if ((code >= 0x4e00 && code <= 0x9fff)
                || (code >= 0x3400 && code <= 0x4dbf)
                || (code >= 0x3040 && code <= 0x30ff)
                || (code >= 0xac00 && code <= 0xd7af))
            return 3
        if (code >= 0xd800 && code <= 0xdbff)
            return 4
        return 5
    }

    function inlineWordRange(offset) {
        const text = inlineEditor.text
        if (!text)
            return [0, 0]
        let pos = Math.max(0, Math.min(text.length, offset))
        if (pos >= text.length)
            pos = text.length - 1
        const cls = root.inlineCharClass(text.charAt(pos))
        if (cls === 5)
            return [pos, pos + 1]
        let start = pos
        let end = pos + 1
        while (start > 0
               && root.inlineCharClass(text.charAt(start - 1)) === cls)
            start -= 1
        while (end < text.length
               && root.inlineCharClass(text.charAt(end)) === cls)
            end += 1
        return [start, end]
    }

    function inlineBlockLocalPoint(pageX, pageY) {
        const angle = MainWindow.blockAngle(root.inlineEditBlockId) || 0
        const cx = root.inlineEditBlockX + root.inlineEditBlockW / 2
        const cy = root.inlineEditBlockY + root.inlineEditBlockH / 2
        const point = root.rotateCanvasPoint(pageX, pageY, cx, cy, -angle)
        return [point[0] - root.inlineEditBlockX,
                point[1] - root.inlineEditBlockY]
    }

    function refreshInlineLayout() {
        if (root.inlineEditBlockId < 0) {
            root.inlineLayout = ({ text: "", vertical: false, bands: [] })
            return
        }
        let parsed = ({ text: "", vertical: false, bands: [] })
        try {
            const raw = MainWindow.inlineEditLayoutJson(root.inlineEditBlockId)
            if (raw && raw.length > 0)
                parsed = JSON.parse(raw)
        } catch (err) {
            parsed = ({ text: "", vertical: false, bands: [] })
        }
        root.inlineLayout = parsed
    }

    function inlineSetEditorSelection(anchor, cursor) {
        root.inlineSyncing = true
        if (anchor !== cursor) {
            inlineEditor.select(Math.min(anchor, cursor),
                                Math.max(anchor, cursor))
        } else {
            inlineEditor.deselect()
            inlineEditor.cursorPosition = cursor
        }
        root.inlineSyncing = false
    }

    function inlineSetCursor(offset, anchor, affinity) {
        const maxLen = inlineEditor.text.length
        const cursorPos = Math.max(0, Math.min(maxLen, offset))
        const anchorPos = (anchor === undefined || anchor === null)
            ? cursorPos
            : Math.max(0, Math.min(maxLen, anchor))
        root.inlineCursorPos = cursorPos
        root.inlineAnchorPos = anchorPos
        root.inlineCaretAffinity = affinity === undefined ? 0 : affinity
        root.inlineSetEditorSelection(anchorPos, cursorPos)
        root.inlineResetCaretBlink()
        root.requestInlineOverlayPaint()
    }

    function inlineSyncFromEditor() {
        if (root.inlineEditBlockId < 0)
            return
        const maxLen = inlineEditor.text.length
        const cursorPos = Math.max(0, Math.min(maxLen, inlineEditor.cursorPosition))
        const start = Math.max(0, Math.min(maxLen, inlineEditor.selectionStart))
        const end = Math.max(0, Math.min(maxLen, inlineEditor.selectionEnd))
        let anchorPos = cursorPos
        if (end > start)
            anchorPos = cursorPos === start ? end : start
        root.inlineCursorPos = cursorPos
        root.inlineAnchorPos = anchorPos
        root.inlineCaretAffinity = 0
        root.requestInlineOverlayPaint()
    }

    function inlineSyncFromModel() {
        if (root.inlineEditBlockId < 0)
            return
        const plain = MainWindow.inlineEditPlainText(root.inlineEditBlockId)
        if (root.inlinePreeditText.length === 0
                && plain !== inlineEditor.text) {
            root.inlineLoading = true
            inlineEditor.text = plain
            root.inlineEditText = plain
            root.inlineLoading = false
            const maxLen = plain.length
            root.inlineCursorPos = Math.min(root.inlineCursorPos, maxLen)
            root.inlineAnchorPos = Math.min(root.inlineAnchorPos, maxLen)
            root.inlineSetEditorSelection(root.inlineAnchorPos,
                                          root.inlineCursorPos)
        }
        root.refreshInlineLayout()
        root.requestInlineOverlayPaint()
    }

    function requestInlineOverlayPaint() {
        if (root.inlineEditBlockId >= 0)
            inlineEditCanvas.requestPaint()
    }

    function inlineResetCaretBlink() {
        root.inlineCaretOn = true
        inlineCaretTimer.restart()
    }

    function inlineDisplayCaretOffset() {
        if (root.inlinePreeditText.length > 0) {
            return Math.min(inlineEditor.text.length,
                            root.inlinePreeditBase
                            + root.inlinePreeditText.length)
        }
        return root.inlineCursorPos
    }

    function inlineHandlePreeditChanged(text) {
        if (root.inlineEditBlockId < 0)
            return
        const preedit = String(text || "")
        if (preedit.length === 0) {
            if (root.inlinePreeditText.length > 0) {
                root.inlinePreeditText = ""
                MainWindow.clearBlockEditPreview(root.inlineEditBlockId)
                root.refreshInlineLayout()
                root.requestInlineOverlayPaint()
            }
            return
        }
        const committed = inlineEditor.text
        const lo = Math.max(0, Math.min(root.inlineAnchorPos,
                                        root.inlineCursorPos))
        const hi = Math.max(root.inlineAnchorPos, root.inlineCursorPos)
        const insertAt = hi > lo ? lo : root.inlineCursorPos
        const preview = committed.slice(0, insertAt) + preedit
                        + committed.slice(hi > lo ? hi : insertAt)
        root.inlinePreeditText = preedit
        root.inlinePreeditBase = insertAt
        MainWindow.setBlockEditPreview(root.inlineEditBlockId, preview)
        root.refreshInlineLayout()
        root.requestInlineOverlayPaint()
    }

    function inlineAllOffsets() {
        const values = [0, inlineEditor.text.length]
        const bands = root.inlineBands()
        for (let bi = 0; bi < bands.length; ++bi) {
            const band = bands[bi]
            values.push(band.s, band.e)
            const cells = band.cells || []
            for (let ci = 0; ci < cells.length; ++ci) {
                values.push(cells[ci].s, cells[ci].e)
            }
        }
        values.sort(function(a, b) { return a - b })
        const unique = []
        for (let i = 0; i < values.length; ++i) {
            if (i === 0 || values[i] !== values[i - 1])
                unique.push(values[i])
        }
        return unique
    }

    function inlineBandBoundaries(band) {
        const values = [band.s, band.e]
        const cells = band.cells || []
        for (let i = 0; i < cells.length; ++i) {
            values.push(cells[i].s, cells[i].e)
        }
        values.sort(function(a, b) { return a - b })
        const unique = []
        for (let i = 0; i < values.length; ++i) {
            if (i === 0 || values[i] !== values[i - 1])
                unique.push(values[i])
        }
        return unique
    }

    function inlineStepOffsetResult(offset, direction) {
        if (direction < 0) {
            const values = root.inlineAllOffsets()
            let target = 0
            for (let i = values.length - 1; i >= 0; --i) {
                if (values[i] < offset) {
                    target = values[i]
                    break
                }
            }
            const bands = root.inlineBands()
            let preferStart = 0
            for (let i = 0; i < bands.length; ++i) {
                if (bands[i].s === target) {
                    preferStart = 1
                    break
                }
            }
            return ({ offset: target, affinity: preferStart })
        }
        const values = root.inlineAllOffsets()
        let target = values[values.length - 1]
        for (let i = 0; i < values.length; ++i) {
            if (values[i] > offset) {
                target = values[i]
                break
            }
        }
        return ({ offset: target, affinity: 0 })
    }

    function inlineHorizontalLineStep(offset, direction) {
        const bands = root.inlineBands()
        const band = root.inlineBandForOffset(offset, root.inlineCaretAffinity)
        if (!band)
            return ({ offset: offset, affinity: 0 })
        const index = bands.indexOf(band)
        const targetIndex = index + (direction < 0 ? -1 : 1)
        if (targetIndex < 0 || targetIndex >= bands.length)
            return ({ offset: offset, affinity: root.inlineCaretAffinity })
        const caret = root.inlineCaretForBand(band, offset)
        const target = bands[targetIndex]
        return root.inlineHitTestBand(
            target, caret.x, target.y + target.h / 2)
    }

    function inlineVerticalStep(offset, direction) {
        const bands = root.inlineBands()
        const band = root.inlineBandForOffset(offset, root.inlineCaretAffinity)
        if (!band)
            return ({ offset: offset, affinity: 0 })
        const values = root.inlineBandBoundaries(band)
        if (direction < 0) {
            let target = -1
            for (let i = 0; i < values.length; ++i) {
                if (values[i] < offset)
                    target = values[i]
            }
            if (target >= 0)
                return ({ offset: target,
                          affinity: target === band.s ? 1 : 0 })
            const index = bands.indexOf(band)
            if (index > 0) {
                const previous = bands[index - 1]
                return ({ offset: previous.e, affinity: 0 })
            }
            return ({ offset: band.s, affinity: 1 })
        }
        let target = -1
        for (let i = 0; i < values.length; ++i) {
            if (values[i] > offset) {
                target = values[i]
                break
            }
        }
        if (target >= 0)
            return ({ offset: target, affinity: 0 })
        const index = bands.indexOf(band)
        if (index >= 0 && index < bands.length - 1) {
            const following = bands[index + 1]
            return ({ offset: following.s, affinity: 1 })
        }
        return ({ offset: band.e, affinity: 0 })
    }

    function inlineVerticalColumnStep(offset, direction) {
        const bands = root.inlineBands()
        const band = root.inlineBandForOffset(offset, root.inlineCaretAffinity)
        if (!band)
            return ({ offset: offset, affinity: root.inlineCaretAffinity })
        const index = bands.indexOf(band)
        const targetIndex = index + (direction < 0 ? 1 : -1)
        if (targetIndex < 0 || targetIndex >= bands.length)
            return ({ offset: offset, affinity: root.inlineCaretAffinity })
        const caret = root.inlineCaretForBand(band, offset)
        const target = bands[targetIndex]
        const targetY = caret.v ? caret.y
                                : caret.y + Math.max(0, caret.h) / 2
        return root.inlineHitTestBand(
            target, target.x + target.w / 2, targetY)
    }

    function inlineHandleEditorKey(event) {
        const key = event.key
        const modifiers = event.modifiers
        const ctrl = (modifiers & Qt.ControlModifier) !== 0
        const shift = (modifiers & Qt.ShiftModifier) !== 0
        if (key === Qt.Key_A && ctrl) {
            root.inlineSetCursor(root.inlineTextLength(), 0, 0)
            return true
        }
        const navigation = key === Qt.Key_Left || key === Qt.Key_Right
            || key === Qt.Key_Up || key === Qt.Key_Down
            || key === Qt.Key_Home || key === Qt.Key_End
        if (!navigation)
            return false
        const offset = root.inlineCursorPos
        const vertical = !!root.inlineLayoutObject().vertical
        let result = ({ offset: offset, affinity: root.inlineCaretAffinity })
        if (key === Qt.Key_Home || key === Qt.Key_End) {
            const target = key === Qt.Key_Home ? 0 : root.inlineTextLength()
            if (ctrl) {
                result = ({ offset: target,
                            affinity: key === Qt.Key_Home ? 1 : 0 })
            } else {
                const band = root.inlineBandForOffset(
                    offset, root.inlineCaretAffinity)
                if (band) {
                    result = ({ offset: key === Qt.Key_Home ? band.s : band.e,
                                affinity: key === Qt.Key_Home ? 1 : 0 })
                }
            }
        } else if (key === Qt.Key_Left || key === Qt.Key_Right) {
            const direction = key === Qt.Key_Left ? -1 : 1
            if (vertical && !ctrl)
                result = root.inlineVerticalColumnStep(offset, direction)
            else if (ctrl) {
                const text = inlineEditor.text
                let target = offset
                if (direction < 0 && offset > 0) {
                    target = root.inlineWordRange(offset - 1)[0]
                } else if (direction > 0 && offset < text.length) {
                    target = root.inlineWordRange(offset)[1]
                }
                result = ({ offset: target, affinity: direction < 0 ? 1 : 0 })
            } else
                result = root.inlineStepOffsetResult(offset, direction)
        } else if (key === Qt.Key_Up || key === Qt.Key_Down) {
            const direction = key === Qt.Key_Up ? -1 : 1
            if (vertical)
                result = root.inlineVerticalStep(offset, direction)
            else
                result = root.inlineHorizontalLineStep(offset, direction)
        }
        const anchor = shift ? root.inlineAnchorPos : result.offset
        root.inlineSetCursor(result.offset, anchor, result.affinity)
        return true
    }

    function beginInlineEdit(blockId, pageX, pageY) {
        if (blockId < 0)
            return
        if (root.inlineEditBlockId === blockId) {
            inlineEditor.forceActiveFocus()
            if (pageX !== undefined && pageY !== undefined)
                root.requestInlineEditCaret(pageX, pageY)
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
        root.inlineLoading = true
        root.inlineEditBlockX = rect[0]
        root.inlineEditBlockY = rect[1]
        root.inlineEditBlockW = rect[2]
        root.inlineEditBlockH = rect[3]
        root.inlineCursorPos = 0
        root.inlineAnchorPos = 0
        root.inlineCaretAffinity = 0
        root.inlinePreeditText = ""
        root.inlinePreeditBase = 0
        const plain = MainWindow.inlineEditPlainText(blockId)
        root.inlineEditText = plain
        inlineEditor.text = plain
        MainWindow.beginTextEdit(blockId, 1)
        root.inlineEditBlockId = blockId
        root.refreshInlineLayout()
        root.inlineLoading = false
        inlineEditor.forceActiveFocus()
        root.requestInlineEditCaret(pageX, pageY)
        root.inlineResetCaretBlink()
    }

    function requestInlineEditCaret(pageX, pageY) {
        if (root.inlineEditBlockId < 0)
            return
        const total = inlineEditor.text.length
        if (pageX === undefined || pageY === undefined) {
            root.inlineSetCursor(total, total, 0)
            return
        }
        const local = root.inlineBlockLocalPoint(pageX, pageY)
        const hit = root.inlineHitTestLocal(local[0], local[1])
        root.inlineSetCursor(hit.offset, hit.offset, hit.affinity)
    }

    function endInlineEdit() {
        if (root.inlineEditBlockId < 0)
            return
        const blockId = root.inlineEditBlockId
        root.inlineEditBlockId = -1
        root.inlineEditText = ""
        root.inlineLayout = ({ text: "", vertical: false, bands: [] })
        root.inlinePreeditText = ""
        root.inlinePreeditBase = 0
        root.inlineSelecting = false
        root.inlineCaretAffinity = 0
        MainWindow.endTextEdit(blockId, 1)
        inlineEditCanvas.requestPaint()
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

    function blockHandlePoint(rect, idx) {
        const x = rect[0]
        const y = rect[1]
        const w = rect[2]
        const h = rect[3]
        switch (idx) {
        case 0: return [x, y]
        case 1: return [x + w / 2, y]
        case 2: return [x + w, y]
        case 3: return [x + w, y + h / 2]
        case 4: return [x + w, y + h]
        case 5: return [x + w / 2, y + h]
        case 6: return [x, y + h]
        case 7: return [x, y + h / 2]
        }
        return [x, y]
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

    function contextMenuSpec(cmdId) {
        switch (cmdId) {
        case "copy": return {
            objectName: "canvasCtx_copy",
            text: qsTranslate("Canvas", "Copy"),
            shortcut: "Ctrl+C", needSelection: true
        }
        case "paste": return {
            objectName: "canvasCtx_paste",
            text: qsTranslate("Canvas", "Paste"),
            shortcut: "Ctrl+V"
        }
        case "delete": return {
            objectName: "canvasCtx_delete",
            text: qsTranslate("Canvas", "Delete"),
            shortcut: "Ctrl+D", needSelection: true
        }
        case "delete_mask": return {
            objectName: "canvasCtx_delete_mask",
            text: qsTranslate("Canvas", "Delete mask"),
            needSelection: true
        }
        case "delete_recover": return {
            objectName: "canvasCtx_delete_recover",
            text: qsTranslate("Canvas", "Delete and Recover removed text"),
            shortcut: "Ctrl+Shift+D", needSelection: true
        }
        case "copy_src": return {
            objectName: "canvasCtx_copy_src",
            text: qsTranslate("Canvas", "Copy source text"),
            shortcut: "Ctrl+Shift+C"
        }
        case "paste_src": return {
            objectName: "canvasCtx_paste_src",
            text: qsTranslate("Canvas", "Paste source text"),
            shortcut: "Ctrl+Shift+V"
        }
        case "apply_fontformat": return {
            objectName: "canvasCtx_apply_fontformat",
            text: qsTranslate("Canvas", "Apply font formatting"),
            needSelection: true
        }
        case "reset_angle": return {
            objectName: "canvasCtx_reset_angle",
            text: qsTranslate("Canvas", "Reset Angle"),
            needSelection: true
        }
        case "squeeze": return {
            objectName: "canvasCtx_squeeze",
            text: qsTranslate("Canvas", "Squeeze"),
            needSelection: true
        }
        case "auto_layout": return {
            objectName: "canvasCtx_auto_layout",
            text: qsTranslate("Canvas", "Auto layout"),
            needSelection: true
        }
        case "normalize_breaks": return {
            objectName: "canvasCtx_normalize_breaks",
            text: qsTranslate("TitleBar", "Normalize Breaks…")
        }
        case "reorder": return {
            objectName: "canvasCtx_reorder",
            text: qsTranslate("TitleBar", "Path Reorder…")
        }
        case "merge": return {
            objectName: "canvasCtx_merge",
            text: qsTranslate("Canvas", "Merge"),
            needMulti: true
        }
        case "translate": return {
            objectName: "canvasCtx_translate",
            text: qsTranslate("Canvas", "translate"),
            needSelection: true, needIdle: true
        }
        case "ocr": return {
            objectName: "canvasCtx_ocr",
            text: qsTranslate("Canvas", "OCR"),
            needSelection: true, needIdle: true
        }
        case "ocr_translate": return {
            objectName: "canvasCtx_ocr_translate",
            text: qsTranslate("Canvas", "OCR and translate"),
            needSelection: true, needIdle: true
        }
        case "ocr_translate_inpaint": return {
            objectName: "canvasCtx_ocr_translate_inpaint",
            text: qsTranslate("Canvas", "OCR, translate and inpaint"),
            needSelection: true, needIdle: true
        }
        case "inpaint": return {
            objectName: "canvasCtx_inpaint",
            text: qsTranslate("Canvas", "Inpaint only"),
            needSelection: true, needIdle: true
        }
        }
        return null
    }

    function destroyDynamicContextMenu() {
        for (var i = 0; i < root.ctxDynamicItems.length; ++i) {
            const old = root.ctxDynamicItems[i]
            if (old) {
                try { canvasContextMenu.removeItem(old) } catch (e) {}
                try { old.destroy() } catch (e) {}
            }
        }
        root.ctxDynamicItems = []
        for (var j = 0; j < root.ctxDynamicMenus.length; ++j) {
            const oldMenu = root.ctxDynamicMenus[j]
            if (oldMenu) {
                try { canvasContextMenu.removeMenu(oldMenu) } catch (e) {}
                try { oldMenu.destroy() } catch (e) {}
            }
        }
        root.ctxDynamicMenus = []
    }

    function openCanvasContextMenu(screenX, screenY) {
        root.destroyDynamicContextMenu()
        const order = MainWindow.contextMenuOrder()
        for (var i = 0; i < order.length; ++i) {
            const id = String(order[i])
            if (id === "---") {
                const sep = ctxSeparatorComponent.createObject(canvasContextMenu.contentItem)
                if (sep) {
                    canvasContextMenu.insertItem(canvasContextMenu.count, sep)
                    root.ctxDynamicItems.push(sep)
                }
                continue
            }
            if (id === "align") {
                const alignMenu = ctxAlignMenuComponent.createObject(
                    canvasContextMenu.contentItem
                )
                if (alignMenu) {
                    canvasContextMenu.insertMenu(canvasContextMenu.count, alignMenu)
                    root.ctxDynamicMenus.push(alignMenu)
                }
                continue
            }
            if (id === "behavior") {
                const behavior = ctxCheckItemComponent.createObject(
                    canvasContextMenu.contentItem, {
                        cmdId: id,
                        objectName: "canvasCtx_behavior"
                    }
                )
                if (behavior) {
                    canvasContextMenu.insertItem(canvasContextMenu.count, behavior)
                    root.ctxDynamicItems.push(behavior)
                }
                continue
            }
            const spec = root.contextMenuSpec(id)
            if (!spec)
                continue
            const item = ctxActionItemComponent.createObject(
                canvasContextMenu.contentItem, {
                    cmdId: id,
                    objectName: spec.objectName,
                    text: spec.text,
                    shortcut: spec.shortcut || "",
                    needSelection: Boolean(spec.needSelection),
                    needMulti: Boolean(spec.needMulti),
                    needIdle: Boolean(spec.needIdle)
                }
            )
            if (item) {
                canvasContextMenu.insertItem(canvasContextMenu.count, item)
                root.ctxDynamicItems.push(item)
            }
        }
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

    function startGridModal(mode) {
        if (!root.gridEditActive)
            return false
        let norm = root.gridLocalNormalized(
            root.pointerScreenX, root.pointerScreenY
        )
        if (!norm)
            norm = [0.5, 0.5]
        if (!MainWindow.beginGridModal(mode, norm[0], norm[1]))
            return false
        const points = MainWindow.selectedGridControlPoints
        root.gridModalPoints = points ? points.map(function(p) {
            return [Number(p[0]), Number(p[1])]
        }) : []
        root.gridModalMode = mode
        root.gridModalActive = true
        root.gridRefreshToken++
        return true
    }

    function constrainGridModalAxis(axis) {
        if (!root.gridModalActive)
            return
        if (root.gridModalMode === "rotate")
            return
        const points = MainWindow.constrainGridModal(axis)
        if (points && points.length > 0) {
            root.gridModalPoints = points
            root.gridRefreshToken++
        }
    }

    function finishGridModal(commit) {
        if (!root.gridModalActive)
            return
        root.gridModalActive = false
        root.gridModalMode = ""
        root.gridModalPoints = []
        MainWindow.finishGridModal(commit)
        root.gridRefreshToken++
    }

    function projectiveCenterScreen() {
        const geo = root.selectedBlockGeometry()
        if (!geo)
            return [root.width / 2.0, root.height / 2.0]
        const cx = geo.x + geo.w / 2.0
        const cy = geo.y + geo.h / 2.0
        return [root.panX + cx * root.zoom, root.panY + cy * root.zoom]
    }

    function projectiveDisplayRotate(point) {
        const ax = -12.0 * Math.PI / 180.0
        const ay = 12.0 * Math.PI / 180.0
        const cx = Math.cos(ax), sx = Math.sin(ax)
        const cy = Math.cos(ay), sy = Math.sin(ay)
        let x = Number(point[0])
        let y = Number(point[1])
        let z = Number(point[2])
        const y2 = cx * y - sx * z
        const z2 = sx * y + cx * z
        const x2 = cy * x + sy * z2
        const z3 = -sy * x + cy * z2
        return [x2, y2, z3]
    }

    function projectiveRingOffset(axis, t) {
        const bases = {
            x: [[0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            y: [[1.0, 0.0, 0.0], [0.0, 0.0, 1.0]],
            z: [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
        }
        const pair = bases[axis]
        const first = root.projectiveDisplayRotate(pair[0])
        const second = root.projectiveDisplayRotate(pair[1])
        const radius = 68.0
        const c = Math.cos(t)
        const s = Math.sin(t)
        return [
            radius * (c * first[0] + s * second[0]),
            radius * (c * first[1] + s * second[1])
        ]
    }

    function projectiveRingAt(screenX, screenY) {
        if (!root.projectiveEditActive)
            return ""
        const center = root.projectiveCenterScreen()
        const dx = screenX - center[0]
        const dy = screenY - center[1]
        if (Math.hypot(dx, dy) > 90.0)
            return ""
        const axes = ["x", "y", "z"]
        let bestAxis = ""
        let bestDist = 14.0
        for (let a = 0; a < axes.length; ++a) {
            const axis = axes[a]
            for (let i = 0; i < 64; ++i) {
                const t = i / 64.0 * Math.PI * 2.0
                const offset = root.projectiveRingOffset(axis, t)
                const dist = Math.hypot(dx - offset[0], dy - offset[1])
                if (dist < bestDist) {
                    bestDist = dist
                    bestAxis = axis
                }
            }
        }
        return bestAxis
    }

    function startMoveModal() {
        if (root.moveModalActive || root.inlineEditBlockId >= 0
                || MainWindow.selectedBlockCount <= 0)
            return false
        root.moveModalActive = true
        root.moveModalAxis = ""
        root.moveModalStartX = root.pointerPageX
        root.moveModalStartY = root.pointerPageY
        root.dragDx = 0.0
        root.dragDy = 0.0
        return true
    }

    function updateMoveModal() {
        if (!root.moveModalActive)
            return
        let dx = root.pointerPageX - root.moveModalStartX
        let dy = root.pointerPageY - root.moveModalStartY
        if (root.moveModalAxis === "x")
            dy = 0.0
        else if (root.moveModalAxis === "y")
            dx = 0.0
        root.dragDx = dx
        root.dragDy = dy
    }

    function finishMoveModal(commit) {
        if (!root.moveModalActive)
            return
        const dx = root.dragDx
        const dy = root.dragDy
        root.moveModalActive = false
        root.moveModalAxis = ""
        root.dragDx = 0.0
        root.dragDy = 0.0
        if (commit && (Math.abs(dx) > 1e-6 || Math.abs(dy) > 1e-6))
            MainWindow.commitBlockMove(dx, dy)
    }

    function startProjectiveModal(mode, axis) {
        if (!root.projectiveEditActive)
            return false
        const started = MainWindow.beginProjectiveModal(
            mode, root.pointerPageX, root.pointerPageY, axis || ""
        )
        if (!started)
            return false
        root.projectiveModalMode = mode
        root.projectiveModalAxis = axis || (mode === "rotate" ? "z" : "")
        root.projectiveModalActive = true
        projectiveTransformCanvas.requestPaint()
        return true
    }

    function constrainProjectiveAxis(axis) {
        if (!root.projectiveModalActive)
            return
        if (!MainWindow.constrainProjectiveModal(axis))
            return
        root.projectiveModalAxis = axis
        projectiveTransformCanvas.requestPaint()
    }

    function finishProjectiveModal(commit) {
        if (!root.projectiveModalActive)
            return
        const wasRing = root.projectiveRingDragging
        root.projectiveRingDragging = false
        root.projectiveModalActive = false
        root.projectiveModalMode = ""
        root.projectiveModalAxis = ""
        MainWindow.finishProjectiveModal(commit)
        projectiveTransformCanvas.requestPaint()
        if (wasRing)
            root.gridRefreshToken++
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

    function beginPenStroke(mouse) {
        const point = root.clampedPagePoint(mouse.x, mouse.y)
        const shift = (mouse.modifiers & Qt.ShiftModifier) !== 0
        const ctrl = (mouse.modifiers & Qt.ControlModifier) !== 0
        root.penErase = mouse.button === Qt.RightButton
        if (shift && root.penLineAnchor !== null) {
            root.penPreviewLine = true
            root.penLineStart = [
                root.penLineAnchor[0], root.penLineAnchor[1]
            ]
            root.penPoints = root.lineMaskPoints(
                root.penLineStart, point, ctrl, root.penSize
            )
        } else {
            root.penPreviewLine = false
            root.penLineStart = null
            root.penPoints = [point]
        }
        root.penDrawing = true
        drawingPreviewCanvas.requestPaint()
    }

    function finishPenDrawing() {
        if (!root.penDrawing)
            return
        const pts = root.penPoints.slice()
        const erase = root.penErase
        root.penDrawing = false
        root.penErase = false
        root.penPreviewLine = false
        root.penLineStart = null
        root.penPoints = []
        drawingPreviewCanvas.requestPaint()
        if (pts.length > 0) {
            MainWindow.paintDrawingStroke(
                pts, root.penSize, root.penColor,
                root.penAlpha, erase, root.penShape
            )
            root.penLineAnchor = pts[pts.length - 1]
        }
    }

    function beginShapeDrag(mouse) {
        const point = root.clampedPagePoint(mouse.x, mouse.y)
        root.shapeErase = mouse.button === Qt.RightButton
        root.shapeStartX = point[0]
        root.shapeStartY = point[1]
        root.shapeEndX = point[0]
        root.shapeEndY = point[1]
        root.shapeDragging = true
        drawingPreviewCanvas.requestPaint()
    }

    function finishShapeDrag() {
        if (!root.shapeDragging)
            return
        const x1 = root.shapeStartX
        const y1 = root.shapeStartY
        const x2 = root.shapeEndX
        const y2 = root.shapeEndY
        const erase = root.shapeErase
        root.shapeDragging = false
        root.shapeErase = false
        drawingPreviewCanvas.requestPaint()
        if (Math.abs(x2 - x1) >= 1 && Math.abs(y2 - y1) >= 1)
            MainWindow.fillDrawingShape(x1, y1, x2, y2, erase)
    }

    function clearDrawingGesture() {
        root.penDrawing = false
        root.penErase = false
        root.penPreviewLine = false
        root.penLineStart = null
        root.penLineAnchor = null
        root.penPoints = []
        root.shapeDragging = false
        root.shapeErase = false
        drawingPreviewCanvas.requestPaint()
    }

    function lineMaskPoints(anchor, point, constrainAxis, brushWidth) {
        let end = [Number(point[0]), Number(point[1])]
        const start = [Number(anchor[0]), Number(anchor[1])]
        if (constrainAxis) {
            if (Math.abs(end[0] - start[0]) >= Math.abs(end[1] - start[1]))
                end[1] = start[1]
            else
                end[0] = start[0]
        }
        const dx = end[0] - start[0]
        const dy = end[1] - start[1]
        const dist = Math.sqrt(dx * dx + dy * dy)
        const width = brushWidth === undefined ? root.brushSize : brushWidth
        const step = Math.max(0.5, width * 0.25)
        const count = Math.max(1, Math.min(2048, Math.ceil(dist / step)))
        const points = []
        for (let i = 0; i <= count; ++i) {
            const t = i / count
            points.push([start[0] + dx * t, start[1] + dy * t])
        }
        return points
    }

    function beginMaskStroke(mouse, erase) {
        if (!root.insideImage(mouse.x, mouse.y))
            return
        const point = root.clampedPagePoint(mouse.x, mouse.y)
        const shift = (mouse.modifiers & Qt.ShiftModifier) !== 0
        const ctrl = (mouse.modifiers & Qt.ControlModifier) !== 0
        if (shift && root.maskLineAnchor !== null) {
            root.maskPreviewLine = true
            root.maskLineStart = [root.maskLineAnchor[0], root.maskLineAnchor[1]]
            root.maskPreviewPoints = root.lineMaskPoints(
                root.maskLineStart, point, ctrl
            )
        } else {
            root.maskPreviewLine = false
            root.maskLineStart = null
            root.maskPreviewPoints = [point]
        }
        root.maskPreviewRect = false
        root.maskPreviewErase = erase
        root.maskPreviewRight = mouse.button === Qt.RightButton
        root.maskPreviewHold = ctrl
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
        root.maskPreviewRight = mouse.button === Qt.RightButton
        root.maskPreviewHold = (mouse.modifiers & Qt.ControlModifier) !== 0
        root.maskPreviewActive = true
        maskPreviewCanvas.requestPaint()
    }

    function clearMaskPreview() {
        root.maskPreviewActive = false
        root.maskPreviewRect = false
        root.maskPreviewErase = false
        root.maskPreviewRight = false
        root.maskPreviewHold = false
        root.maskPreviewLine = false
        root.maskLineStart = null
        root.maskPreviewPoints = []
        maskPreviewCanvas.requestPaint()
    }

    function commitMaskPreview() {
        if (!root.maskPreviewActive)
            return
        const erase = root.maskPreviewErase
        const wasRect = root.maskPreviewRect
        const rightButton = root.maskPreviewRight
        const hold = root.maskPreviewHold
        if (wasRect) {
            if (MainWindow.drawingTool === "rect") {
                if (rightButton)
                    MainWindow.restoreMaskRect(
                        root.maskRectStartX,
                        root.maskRectStartY,
                        root.maskRectEndX,
                        root.maskRectEndY
                    )
                else
                    MainWindow.performRectTool(
                        root.maskRectStartX,
                        root.maskRectStartY,
                        root.maskRectEndX,
                        root.maskRectEndY,
                        false
                    )
            } else {
                MainWindow.paintMaskRect(
                    root.maskRectStartX,
                    root.maskRectStartY,
                    root.maskRectEndX,
                    root.maskRectEndY,
                    erase
                )
            }
        } else {
            const pts = root.maskPreviewPoints.slice()
            if (pts.length > 0) {
                if (rightButton
                        && (MainWindow.drawingTool === "inpaint"
                            || MainWindow.drawingTool === "ai"))
                    MainWindow.restoreMaskStroke(pts, root.brushSize, root.brushShape)
                else
                    MainWindow.paintMaskStroke(pts, root.brushSize, erase, root.brushShape)
                root.maskLineAnchor = pts[pts.length - 1]
            }
        }
        root.clearMaskPreview()
        // Interactive repair hook: rect tool dispatches inside performRectTool;
        // brush/AI tools dispatch after the mask commit.
        if (!wasRect || MainWindow.drawingTool !== "rect")
            MainWindow.finishMaskPaint(erase, wasRect, hold)
    }

    // 0 TL, 1 T, 2 TR, 3 R, 4 BR, 5 B, 6 BL, 7 L (matches BlockOverlay handles).
    // 0..7 = resize handles, 8..15 = rotate ring of handle (i - 8).
    function handleCursor(handle) {
        if (handle < 0)
            return Qt.ArrowCursor
        if (handle >= 8)
            return Qt.OpenHandCursor
        const id = MainWindow.singleSelectedBlockId
        const angle = id >= 0 ? (MainWindow.blockAngle(id) || 0) : 0
        const idx = Math.floor(
            (((angle + 45 * handle + 22.5) % 360) + 360) % 360 / 45
        )
        switch (idx % 4) {
        case 0: return Qt.SizeFDiagCursor
        case 1: return Qt.SizeVerCursor
        case 2: return Qt.SizeBDiagCursor
        default: return Qt.SizeHorCursor
        }
    }

    function handleAt(mouseX, mouseY) {
        if (!MainWindow.textEditMode || root.pageWidth <= 0)
            return -1
        if (root.bubbleEditActive || root.inlineEditBlockId >= 0)
            return -1
        if (MainWindow.selectedBlockCount !== 1)
            return -1
        const id = MainWindow.singleSelectedBlockId
        if (id < 0)
            return -1
        const rect = MainWindow.blockRect(id)
        if (!rect || rect.length < 4)
            return -1
        const angle = MainWindow.blockAngle(id) || 0
        const cx = rect[0] + rect[2] / 2
        const cy = rect[1] + rect[3] / 2
        const inner = Theme.space2
        const outer = Theme.space4
        let best = -1
        let bestDist = outer + 1
        for (let i = 0; i < 8; ++i) {
            const local = root.blockHandlePoint(rect, i)
            const rotated = root.rotateCanvasPoint(local[0], local[1], cx, cy, angle)
            const sx = rotated[0] * root.zoom + root.panX
            const sy = rotated[1] * root.zoom + root.panY
            const dx = mouseX - sx
            const dy = mouseY - sy
            const dist = Math.sqrt(dx * dx + dy * dy)
            if (dist <= outer && dist < bestDist) {
                bestDist = dist
                best = i + (dist > inner ? 8 : 0)
            }
        }
        return best
    }

    function clampZoom(value) {
        return Math.max(root.minZoom, Math.min(root.maxZoom, value))
    }

    // Keep the page inside the viewport. Overflow mode allows 30% of the page
    // to leave the viewport on each side (legacy OVERFLOW_MARGIN_RATIO).
    function ensureBlockVisible(bid) {
        const rect = MainWindow.blockRect(bid)
        if (!rect || rect.length < 4)
            return
        const angle = MainWindow.blockAngle(bid) || 0
        const cx = rect[0] + rect[2] / 2
        const cy = rect[1] + rect[3] / 2
        const corners = [
            [rect[0], rect[1]], [rect[0] + rect[2], rect[1]],
            [rect[0] + rect[2], rect[1] + rect[3]], [rect[0], rect[1] + rect[3]]
        ]
        let minX = Infinity
        let maxX = -Infinity
        let minY = Infinity
        let maxY = -Infinity
        for (let i = 0; i < corners.length; ++i) {
            const rotated = root.rotateCanvasPoint(
                corners[i][0], corners[i][1], cx, cy, angle
            )
            const sx = root.panX + rotated[0] * root.zoom
            const sy = root.panY + rotated[1] * root.zoom
            minX = Math.min(minX, sx)
            maxX = Math.max(maxX, sx)
            minY = Math.min(minY, sy)
            maxY = Math.max(maxY, sy)
        }
        const margin = 50
        if (minX < margin)
            root.panX += margin - minX
        else if (maxX > root.width - margin)
            root.panX -= maxX - (root.width - margin)
        if (minY < margin)
            root.panY += margin - minY
        else if (maxY > root.height - margin)
            root.panY -= maxY - (root.height - margin)
        root.clampPan()
    }

    function clampPan() {
        if (root.pageWidth <= 0 || root.pageHeight <= 0
                || root.width <= 0 || root.height <= 0)
            return
        const scaledW = root.pageWidth * root.zoom
        const scaledH = root.pageHeight * root.zoom
        const margin = MainWindow.overflowMode ? 0.3 : 0.0
        const marginX = scaledW * margin
        const marginY = scaledH * margin
        if (scaledW + 2 * marginX <= root.width)
            root.panX = (root.width - scaledW) / 2
        else
            root.panX = Math.max(root.width - scaledW - marginX,
                                 Math.min(marginX, root.panX))
        if (scaledH + 2 * marginY <= root.height)
            root.panY = (root.height - scaledH) / 2
        else
            root.panY = Math.max(root.height - scaledH - marginY,
                                 Math.min(marginY, root.panY))
    }

    function centerImage() {
        root.panX = (root.width - root.pageWidth * root.zoom) / 2
        root.panY = (root.height - root.pageHeight * root.zoom) / 2
        root.clampPan()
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
        root.clampPan()
    }

    function handleWheel(wheel) {
        root.cancelPendingFit()
        if (root.pageWidth <= 0 || wheel.angleDelta.y === 0) {
            if (root.pageWidth > 0 && wheel.angleDelta.x !== 0) {
                root.panX += wheel.angleDelta.x * 0.5
                root.clampPan()
                wheel.accepted = true
            }
            return
        }
        if ((wheel.modifiers & Qt.ControlModifier) !== 0) {
            // Upstream scaleImage anchors zoom at the viewport center
            // (adjustScrollBar uses pageStep()/2), not the cursor.
            const factor = wheel.angleDelta.y > 0 ? 1.1 : 0.9
            const newZoom = root.clampZoom(root.zoom * factor)
            if (newZoom !== root.zoom) {
                const cx = root.width / 2
                const cy = root.height / 2
                const pageX = (cx - root.panX) / root.zoom
                const pageY = (cy - root.panY) / root.zoom
                root.zoom = newZoom
                root.panX = cx - pageX * newZoom
                root.panY = cy - pageY * newZoom
                root.clampPan()
            }
        } else {
            const shift = (wheel.modifiers & Qt.ShiftModifier) !== 0
            if (shift)
                root.panX += wheel.angleDelta.y * 0.5
            else
                root.panY += wheel.angleDelta.y * 0.5
            root.clampPan()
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
        if (firstOfProject) {
            if (Settings.fitWindow)
                root.fitToWindow()
            else
                root.resetToActualSize()
        } else if (Settings.fitWindow && Settings.fitWindowOnPageSwitch) {
            root.fitToWindow()
        } else {
            // Upstream keeps the current scale/scroll across page switches;
            // only clamp so the new page cannot land off-screen.
            root.clampPan()
        }
        root.viewInitialized = true
    }

    function handlePageChanged() {
        if (root.inlineEditBlockId >= 0)
            root.endInlineEdit()
        if (root.moveModalActive)
            root.finishMoveModal(false)
        wandPreviewTimer.stop()
        MainWindow.clearMagicWandPreview()
        if (root.gridModalActive)
            root.finishGridModal(false)
        if (root.projectiveModalActive)
            root.finishProjectiveModal(false)
        root.dragDx = 0
        root.dragDy = 0
        root.panning = false
        root.draggingBlock = false
        root.dragMoved = false
        root.rubberBandActive = false
        root.redetectDragActive = false
        root.pressBlockId = -1
        resizeDebounceTimer.stop()
        if (root.resizingBlock)
            MainWindow.cancelResizePreview()
        root.resizingBlock = false
        root.resizePreviewActive = false
        root.resizeHandle = -1
        root.adjustingBrush = false
        root.rotatingBlock = false
        root.rotateBlockId = -1
        root.rotatePreviewActive = false
        root.creatingBlock = false
        root.maskHover = false
        root.maskLineAnchor = null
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
        else
            root.clampPan()
    }
    onHeightChanged: {
        root.tryApplyInitialView()
        if (root.fitPending)
            root.refitOnLayoutChange()
        else
            root.clampPan()
    }
    onPageWidthChanged: {
        root.tryApplyInitialView()
        root.clampPan()
    }
    onPageHeightChanged: {
        root.tryApplyInitialView()
        root.clampPan()
    }
    Connections {
        target: MainWindow
        function onOverflowModeChanged() { root.clampPan() }
        function onBlockVisibilityRequested(blockId) {
            root.ensureBlockVisible(blockId)
        }
        function onContextMenuRequested(windowX, windowY) {
            const win = root.Window.window
            if (!win)
                return
            const p = win.contentItem.mapToItem(root, windowX, windowY)
            root.openCanvasContextMenu(p.x, p.y)
        }
        function onDrawingStateChanged() {
            if (root.wandTool) {
                if (root.insideImage(root.pointerScreenX, root.pointerScreenY))
                    wandPreviewTimer.restart()
            } else {
                wandPreviewTimer.stop()
                MainWindow.clearMagicWandPreview()
            }
        }
    }
    onPaintModeChanged: {
        root.maskHover = false
        if (!root.paintMode) {
            root.clearMaskPreview()
            root.clearDrawingGesture()
            wandPreviewTimer.stop()
            MainWindow.clearMagicWandPreview()
        }
        maskPreviewCanvas.requestPaint()
    }
    onDrawingToolChanged: {
        root.maskLineAnchor = null
        root.clearMaskPreview()
        root.clearDrawingGesture()
        wandPreviewTimer.stop()
        MainWindow.clearMagicWandPreview()
        maskPreviewCanvas.requestPaint()
    }
    onBrushSizeChanged: maskPreviewCanvas.requestPaint()
    onBrushShapeChanged: maskPreviewCanvas.requestPaint()
    onMaskColorChanged: maskPreviewCanvas.requestPaint()
    onInlineEditBlockIdChanged: MainWindow.setInlineEditing(inlineEditBlockId >= 0)
    Component.onCompleted: {
        root.handlePageChanged()
        MainWindow.setInlineEditing(false)
        MainWindow.setCanvasRenderScale(root.zoom * Screen.devicePixelRatio)
    }

    Connections {
        target: root.Window.window
        function onActiveChanged() {
            if (root.Window.window && !root.Window.window.active)
                root.resetPointerInteraction()
        }
    }

    Connections {
        target: MainWindow
        function onPageSerialChanged() { root.handlePageChanged() }
        function onFitRequested() { root.scheduleFitToWindow() }
        function onZoomInRequested() { root.zoomStep(1) }
        function onZoomOutRequested() { root.zoomStep(-1) }
        function onTextPanelChanged() {
            root.gridRefreshToken++
            if (root.inlineEditBlockId >= 0)
                root.inlineSyncFromModel()
        }
        function onBlocksChanged() { root.gridRefreshToken++ }
        function onSelectionChanged() {
            root.gridRefreshToken++
            root.finishGridDrag(false)
            if (root.gridModalActive)
                root.finishGridModal(false)
            if (root.projectiveModalActive)
                root.finishProjectiveModal(false)
            if (root.moveModalActive)
                root.finishMoveModal(false)
            if (root.inlineEditBlockId >= 0
                    && MainWindow.selectedBlockId !== root.inlineEditBlockId)
                root.endInlineEdit()
        }
        function onTextEditModeChanged() {
            if (!MainWindow.textEditMode) {
                root.endInlineEdit()
                if (root.moveModalActive)
                    root.finishMoveModal(false)
                if (root.gridModalActive)
                    root.finishGridModal(false)
                if (root.projectiveModalActive)
                    root.finishProjectiveModal(false)
            }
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
