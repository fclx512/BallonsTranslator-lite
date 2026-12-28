pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import Ballons.Shell 1.0

// QML block layer: native GPU nodes for boxes / handles plus per-block
// translation textures from QQuickImageProvider ("image://blocktext/...").
// Keeps the drag offset local to QML (selected blocks move by dragDx/dragDy
// until CanvasView commits once on release).
Item {
    id: root

    property real zoom: 1.0
    property real panX: 0.0
    property real panY: 0.0
    property real imageWidth: 0.0
    property real imageHeight: 0.0
    property real dragDx: 0.0
    property real dragDy: 0.0
    property real textOpacity: 1.0
    property bool showContent: false
    property bool showOutlines: true
    property bool previewActive: false
    property int previewBlockId: -1
    property real previewX: 0.0
    property real previewY: 0.0
    property real previewW: 0.0
    property real previewH: 0.0
    property real previewAngle: 0.0
    // Block currently being edited inline on the canvas; its baked translation
    // texture is hidden so the live TextEdit overlay is the only text shown.
    // Vertical blocks keep the texture visible because the QML inline editor
    // is transparent and the renderer texture is the live vertical display.
    property int editingBlockId: -1
    property bool editingVertical: false
    // Single selected block currently owning the resize/rotate handles.
    property int handleBlockId: -1
    // Selected block whose bubble anchors are being edited on the canvas;
    // legacy hides the 8 rectangle resize handles while the bubble control
    // owns the block's geometry.
    property int bubbleEditBlockId: -1
    property int hoveredBlockId: -1

    readonly property real invZoom: zoom > 0.0001 ? 1.0 / zoom : 1.0
    // Legacy TextBlkItem guide colors (ui/textitem.py TEXTRECT_*).
    readonly property color guideSelectedColor: Qt.rgba(248 / 255.0, 64 / 255.0, 147 / 255.0, 170 / 255.0)
    readonly property color guideShowColor: Qt.rgba(30 / 255.0, 147 / 255.0, 229 / 255.0, 170 / 255.0)

    // Legacy bubble_shape nodes are normalized to the block rect; build the
    // SVG path in block-local coordinates so it scales with resize previews.
    function outlinePathFor(nodes, width, height) {
        if (!nodes || nodes.length < 3)
            return "M 0 0 L " + width + " 0 L " + width + " " + height
                    + " L 0 " + height + " Z"
        var path = "M " + (nodes[0][0] * width) + " " + (nodes[0][1] * height)
        for (var i = 0; i < nodes.length; ++i) {
            var previous = nodes[i]
            var node = nodes[(i + 1) % nodes.length]
            path += " C " + (previous[4] * width) + " " + (previous[5] * height)
                    + " " + (node[2] * width) + " " + (node[3] * height)
                    + " " + (node[0] * width) + " " + (node[1] * height)
        }
        return path + " Z"
    }

    visible: showContent
    clip: false

    Item {
        id: pageLayer
        x: root.panX
        y: root.panY
        width: root.imageWidth
        height: root.imageHeight
        scale: root.zoom
        transformOrigin: Item.TopLeft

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
                required property real blockX
                required property real blockY
                required property real blockW
                required property real blockH
                required property real blockAngle
                required property string textImageUrl
                required property bool textOverflows
                required property real textRenderW
                required property real textRenderH
                required property real textPadding
                required property var outlineNodes
                required property bool hasLowConfTag

                readonly property bool usePreview: root.previewActive && root.previewBlockId === blockDelegate.blockId
                readonly property real effectiveX: usePreview ? root.previewX : blockX
                readonly property real effectiveY: usePreview ? root.previewY : blockY
                readonly property real effectiveW: usePreview ? root.previewW : blockW
                readonly property real effectiveH: usePreview ? root.previewH : blockH

                x: effectiveX + (selected ? root.dragDx : 0)
                y: effectiveY + (selected ? root.dragDy : 0)
                width: effectiveW
                height: effectiveH
                rotation: usePreview ? root.previewAngle : blockAngle
                transformOrigin: Item.Center

                // Translation texture: with Overflow Clip on, text is clipped
                // to the block box (yellow warning border when it overflows);
                // with it off, the texture auto-grows to show the full text.
                // During a resize/rotate preview keep the committed texture at
                // its real size until the debounced relayout arrives, instead
                // of stretching the old bitmap with the outline.
                Item {
                    anchors.fill: parent
                    clip: root.previewActive
                    Image {
                        objectName: "blockTextImage_" + blockDelegate.blockId
                        readonly property real pad: Math.max(0, blockDelegate.textPadding || 0)
                        x: (blockDelegate.blockX - blockDelegate.effectiveX) - pad
                        y: (blockDelegate.blockY - blockDelegate.effectiveY) - pad
                        width: ((!Settings.clipTextOverflow && blockDelegate.textOverflows)
                                ? Math.max(blockDelegate.blockW, blockDelegate.textRenderW)
                                : blockDelegate.blockW) + 2 * pad
                        height: ((!Settings.clipTextOverflow && blockDelegate.textOverflows)
                                 ? Math.max(blockDelegate.blockH, blockDelegate.textRenderH)
                                 : blockDelegate.blockH) + 2 * pad
                        visible: blockDelegate.translationText.length > 0
                                 && (blockDelegate.blockId !== root.editingBlockId
                                     || root.editingVertical)
                        source: blockDelegate.translationText.length > 0
                                ? blockDelegate.textImageUrl : ""
                        asynchronous: blockDelegate.blockId !== root.editingBlockId
                        cache: true
                        smooth: true
                        fillMode: Image.Stretch
                        opacity: root.textOpacity
                    }
                }

                Rectangle {
                    anchors.fill: parent
                    visible: blockDelegate.textOverflows && Settings.clipTextOverflow
                    color: "transparent"
                    border.width: Math.max(1, 2 * root.invZoom)
                    border.color: "#ffc800"
                }

                // Selection / text-block-mode guide: legacy draws the active
                // bubble contour (pink dashed when selected, blue solid for
                // show-rect mode) and falls back to the block rectangle.
                Shape {
                    id: outlineShape
                    anchors.fill: parent
                    visible: blockDelegate.selected || root.showOutlines
                             || blockDelegate.blockId === root.hoveredBlockId
                    opacity: blockDelegate.selected
                             || blockDelegate.blockId === root.hoveredBlockId
                             ? 1.0 : root.textOpacity

                    ShapePath {
                        strokeColor: blockDelegate.selected
                                     ? root.guideSelectedColor : root.guideShowColor
                        strokeWidth: (blockDelegate.selected ? 3.5 : 3.0) * root.invZoom
                        fillColor: "transparent"
                        strokeStyle: blockDelegate.selected
                                     ? ShapePath.DashLine : ShapePath.SolidLine
                        dashPattern: [4.0, 2.0]
                        capStyle: ShapePath.FlatCap
                        joinStyle: ShapePath.MiterJoin
                        PathSvg {
                            path: root.outlinePathFor(
                                blockDelegate.outlineNodes,
                                blockDelegate.effectiveW,
                                blockDelegate.effectiveH
                            )
                        }
                    }
                }

                // 8 resize/rotate handles for the active single selection.
                Repeater {
                    model: [
                        [0.0, 0.0], [0.5, 0.0], [1.0, 0.0],
                        [1.0, 0.5], [1.0, 1.0], [0.5, 1.0],
                        [0.0, 1.0], [0.0, 0.5]
                    ]

                    Rectangle {
                        id: handleRect
                        required property var modelData
                        visible: blockDelegate.blockId === root.handleBlockId
                                 && blockDelegate.blockId !== root.editingBlockId
                                 && blockDelegate.blockId !== root.bubbleEditBlockId
                        width: Theme.space2 * root.invZoom
                        height: width
                        x: modelData[0] * blockDelegate.width - width / 2
                        y: modelData[1] * blockDelegate.height - height / 2
                        color: Theme.bgCard
                        border.width: Math.max(1, Theme.spaceHalf * 0.5 * root.invZoom)
                        border.color: Theme.textPrimary
                    }
                }

                Rectangle {
                    id: tagBadge
                    objectName: "tagBadge"
                    visible: Settings.showTagBadge && blockDelegate.hasLowConfTag
                    width: tagText.implicitWidth + 8 * root.invZoom
                    height: tagText.implicitHeight + 4 * root.invZoom
                    x: blockDelegate.effectiveW - width
                    y: -height
                    radius: 3 * root.invZoom
                    color: blockDelegate.selected
                           ? Theme.accent
                           : Qt.rgba(225 / 255.0, 88 / 255.0, 62 / 255.0, 220 / 255.0)
                    opacity: blockDelegate.selected ? 0.85 : 1.0
                    z: 2

                    Text {
                        id: tagText
                        anchors.centerIn: parent
                        text: "!"
                        font.family: Theme.fontFamily
                        font.pixelSize: Math.max(1, Math.round(11 * root.invZoom))
                        font.bold: true
                        color: Theme.inverseText
                    }
                }

                Rectangle {
                    id: seqBadge
                    visible: Settings.showSeqBadge
                             && blockDelegate.blockId !== root.editingBlockId
                    height: Theme.space4 * root.invZoom
                    width: Math.max((Theme.space4 + Theme.spaceHalf) * root.invZoom, seqText.implicitWidth + Theme.space2 * root.invZoom)
                    radius: Theme.radiusSm * root.invZoom
                    color: Theme.accent

                    Text {
                        id: seqText
                        anchors.centerIn: parent
                        text: String(blockDelegate.order)
                        font.family: Theme.fontFamily
                        font.pixelSize: Math.max(1, Math.round(Theme.fontSizeSmall * root.invZoom))
                        font.weight: Font.DemiBold
                        color: Theme.inverseText
                    }
                }
            }
        }
    }
}
