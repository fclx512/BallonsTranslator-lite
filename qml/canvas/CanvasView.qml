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
    property string lastProjectPath: ""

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

    // Status pill: current page / total pages + zoom percentage.
    Rectangle {
        id: statusPill
        objectName: "canvasStatusPill"
        visible: root.pageCount > 0
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: Theme.space2
        height: Theme.controlHeightSm - Theme.spaceHalf
        width: statusText.implicitWidth + 2 * Theme.space2
        radius: Theme.radiusMd
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.border
        opacity: 0.94

        Text {
            id: statusText
            anchors.centerIn: parent
            text: (root.pageIndex + 1) + " / " + root.pageCount + "   " + Math.round(root.zoom * 100) + "%"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
        }
    }

    // ── mouse / wheel interaction ─────────────────────────────
    MouseArea {
        id: canvasMouse
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.MiddleButton | Qt.RightButton
        cursorShape: root.panning ? Qt.ClosedHandCursor : Qt.ArrowCursor

        onPressed: function(mouse) {
            if (mouse.button === Qt.MiddleButton) {
                root.panning = true
                root.pressX = mouse.x
                root.pressY = mouse.y
                root.startPanX = root.panX
                root.startPanY = root.panY
                mouse.accepted = true
                return
            }
            if (mouse.button !== Qt.LeftButton)
                return
            if (!MainWindow.textEditMode || root.pageWidth <= 0)
                return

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

        onWheel: function(wheel) {
            root.handleWheel(wheel)
        }

        onCanceled: {
            root.panning = false
            root.draggingBlock = false
            root.dragMoved = false
            root.dragDx = 0
            root.dragDy = 0
            root.rubberBandActive = false
            root.resizingBlock = false
            root.resizePreviewActive = false
            root.resizeHandle = -1
            root.pressBlockId = -1
        }
    }

    // ── view helpers ──────────────────────────────────────────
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

    function fitToWindow() {
        if (root.pageWidth <= 0 || root.pageHeight <= 0 || root.width <= 0 || root.height <= 0)
            return
        // Legacy _fitToWindow: min(view/image) * 0.95, clamped to 0.01..10.
        const fit = Math.min(root.width / root.pageWidth, root.height / root.pageHeight) * 0.95
        root.zoom = root.clampZoom(fit)
        root.centerImage()
    }

    function resetToActualSize() {
        root.zoom = 1.0
        root.centerImage()
    }

    function zoomStep(direction) {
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
        root.pressBlockId = -1
        root.resizingBlock = false
        root.resizePreviewActive = false
        root.resizeHandle = -1
        if (MainWindow.projectPath !== root.lastProjectPath) {
            root.lastProjectPath = MainWindow.projectPath
            root.viewInitialized = false
        }
        root.needInitialView = true
        root.tryApplyInitialView()
    }

    onWidthChanged: root.tryApplyInitialView()
    onHeightChanged: root.tryApplyInitialView()
    onPageWidthChanged: root.tryApplyInitialView()
    onPageHeightChanged: root.tryApplyInitialView()
    Component.onCompleted: root.handlePageChanged()

    Connections {
        target: MainWindow
        function onPageSerialChanged() { root.handlePageChanged() }
        function onFitRequested() { root.fitToWindow() }
        function onZoomInRequested() { root.zoomStep(1) }
        function onZoomOutRequested() { root.zoomStep(-1) }
    }
}
