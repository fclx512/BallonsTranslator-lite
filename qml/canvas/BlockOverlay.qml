pragma ComponentBehavior: Bound
import QtQuick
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
    // Block currently being edited inline on the canvas; its baked translation
    // texture is hidden so the live TextEdit overlay is the only text shown.
    property int editingBlockId: -1

    readonly property real invZoom: zoom > 0.0001 ? 1.0 / zoom : 1.0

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

                readonly property bool usePreview: root.previewActive && root.previewBlockId === blockDelegate.blockId
                readonly property real effectiveX: usePreview ? root.previewX : blockX
                readonly property real effectiveY: usePreview ? root.previewY : blockY
                readonly property real effectiveW: usePreview ? root.previewW : blockW
                readonly property real effectiveH: usePreview ? root.previewH : blockH

                x: effectiveX + (selected ? root.dragDx : 0)
                y: effectiveY + (selected ? root.dragDy : 0)
                width: effectiveW
                height: effectiveH
                rotation: blockAngle
                transformOrigin: Item.Center

                // Translation texture: with Overflow Clip on, text is clipped
                // to the block box (yellow warning border when it overflows);
                // with it off, the texture auto-grows to show the full text.
                Image {
                    x: 0
                    y: 0
                    width: (!Settings.clipTextOverflow && blockDelegate.textOverflows)
                           ? Math.max(blockDelegate.effectiveW, blockDelegate.textRenderW)
                           : blockDelegate.effectiveW
                    height: (!Settings.clipTextOverflow && blockDelegate.textOverflows)
                            ? Math.max(blockDelegate.effectiveH, blockDelegate.textRenderH)
                            : blockDelegate.effectiveH
                    visible: blockDelegate.translationText.length > 0
                             && blockDelegate.blockId !== root.editingBlockId
                    source: blockDelegate.translationText.length > 0
                            ? blockDelegate.textImageUrl : ""
                    asynchronous: true
                    cache: true
                    smooth: true
                    fillMode: Image.Stretch
                    opacity: root.textOpacity
                }

                Rectangle {
                    anchors.fill: parent
                    visible: blockDelegate.textOverflows && Settings.clipTextOverflow
                    color: "transparent"
                    border.width: Math.max(1, 2 * root.invZoom)
                    border.color: "#ffc800"
                }

                Rectangle {
                    anchors.fill: parent
                    visible: blockDelegate.selected || root.showOutlines
                    color: "transparent"
                    border.width: (blockDelegate.selected ? Theme.spaceHalf * 1.5 : Theme.spaceHalf) * root.invZoom
                    border.color: blockDelegate.selected ? Theme.danger : Theme.textSecondary
                    opacity: blockDelegate.selected ? 1.0 : root.textOpacity
                }

                // 8 resize handles (visual for the POC; interaction wired later).
                Repeater {
                    model: [
                        [0.0, 0.0], [0.5, 0.0], [1.0, 0.0],
                        [1.0, 0.5], [1.0, 1.0], [0.5, 1.0],
                        [0.0, 1.0], [0.0, 0.5]
                    ]

                    Rectangle {
                        id: handleRect
                        required property var modelData
                        visible: blockDelegate.selected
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
                    id: seqBadge
                    visible: Settings.showSeqBadge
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
