pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0

// Runtime quick-menu overlay (legacy ui/pie_menu.py): ring or vertical-list
// layout anchored at the cursor, driven by MainWindow.pieMenuData.  Keeps the
// visual language of the Quick Menus settings preview (cards, center ring,
// command labels / checkboxes) so editing and runtime read the same.
Item {
    id: root

    objectName: "pieMenuOverlay"
    visible: MainWindow.pieMenuState !== "hidden"
    enabled: visible
    z: 95

    readonly property var pieData: MainWindow.pieMenuData
    readonly property string layout: visible && pieData
                                    ? String(pieData.layout || "ring") : "ring"
    readonly property var groups: visible && pieData && pieData.groups
                                ? pieData.groups : []
    readonly property string title: visible && pieData
                                  ? String(pieData.title || "") : ""
    readonly property real anchorX: visible && pieData
                                  ? Number(pieData.anchorX || 0) : 0
    readonly property real anchorY: visible && pieData
                                  ? Number(pieData.anchorY || 0) : 0
    readonly property int token: visible && pieData
                               ? Number(pieData.token || 0) : 0
    readonly property string direction: visible && pieData
                                      ? String(pieData.direction || "right") : "right"
    readonly property real centerRadius: 42

    property var panels: []
    property var cards: []
    property int hoverGroup: -1
    property int hoverIndex: -1
    property int lastToken: -1

    // Legacy ui/pie_menu.py pop-in: fade + slight scale from the menu center
    // (skipped when the theme disables animation / pcfg.animation_fps < 0).
    readonly property real openScaleFrom: 0.92
    property real openProgress: 1.0
    readonly property real openScale: openScaleFrom + (1.0 - openScaleFrom) * openProgress
    readonly property bool animationsEnabled: Theme.animationEnabled
    property real menuCenterX: 0
    property real menuCenterY: 0

    NumberAnimation {
        id: openAnim
        target: root
        property: "openProgress"
        from: 0.0
        to: 1.0
        duration: Theme.motionFast
        easing.type: Easing.OutCubic
    }

    Connections {
        target: Theme
        function onAnimationEnabledChanged() {
            if (!Theme.animationEnabled) {
                openAnim.stop()
                root.openProgress = 1.0
            }
        }
    }

    TextMetrics {
        id: textMetric
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
    }

    function measureText(value) {
        textMetric.text = String(value || "")
        return textMetric.advanceWidth
    }

    function ringCardRawWidth(cmd, numberText) {
        const textW = measureText(cmd.label)
        const numW = measureText(numberText) + 2
        const toggleW = cmd.isToggle ? 18 : 0
        return 16 + textW + 6 + numW + toggleW
    }

    function ringCardWidth(cmd, numberText) {
        return Math.max(72, Math.min(240, ringCardRawWidth(cmd, numberText)))
    }

    function startOpenAnimation() {
        if (!Theme.animationEnabled) {
            openAnim.stop()
            root.openProgress = 1.0
            return
        }
        root.openProgress = 0.0
        openAnim.restart()
    }

    function listPanelWidth(groupList) {
        let width = 120
        for (let i = 0; i < groupList.length; ++i) {
            const group = groupList[i] || []
            for (let j = 0; j < group.length; ++j) {
                const cmd = group[j]
                const needed = measureText(cmd.label) + 28 + (cmd.isToggle ? 18 : 0)
                if (needed > width)
                    width = needed
            }
        }
        return Math.min(240, width)
    }

    function rebuildLayout() {
        if (!visible || !pieData) {
            root.panels = []
            root.cards = []
            return
        }
        const groups = root.groups || []
        const ax = root.anchorX
        const ay = root.anchorY
        const nextCards = []
        const nextPanels = []
        if (root.layout === "list") {
            const five = []
            for (let i = 0; i < 5; ++i)
                five.push(groups[i] || [])
            const rowH = 26
            const padY = 4
            const panelW = root.listPanelWidth(five)
            const heights = []
            for (let i = 0; i < 5; ++i)
                heights.push(2 * padY + Math.max(1, five[i].length) * rowH)
            const yLat = -heights[2] / 2
            const y1 = yLat - 6 - heights[1]
            const y0 = y1 - 6 - heights[0]
            const y3 = yLat + heights[2] + 6
            const y4 = y3 + heights[3] + 6
            const rects = [
                { x: 0, y: y0, w: panelW, h: heights[0] },
                { x: 5, y: y1, w: panelW, h: heights[1] },
                { x: 10, y: yLat, w: panelW, h: heights[2] },
                { x: 5, y: y3, w: panelW, h: heights[3] },
                { x: 0, y: y4, w: panelW, h: heights[4] }
            ]
            if (root.direction === "left") {
                for (let i = 0; i < rects.length; ++i) {
                    rects[i].x = -rects[i].x - rects[i].w
                }
            }
            let minX = 1e9
            let maxX = -1e9
            let minY = 1e9
            let maxY = -1e9
            for (let i = 0; i < rects.length; ++i) {
                const r = rects[i]
                minX = Math.min(minX, r.x)
                maxX = Math.max(maxX, r.x + r.w)
                minY = Math.min(minY, r.y)
                maxY = Math.max(maxY, r.y + r.h)
            }
            const margin = 8
            let shiftX = 0
            let shiftY = 0
            if (ax + minX < margin)
                shiftX = margin - (ax + minX)
            else if (ax + maxX > root.width - margin)
                shiftX = (root.width - margin) - (ax + maxX)
            if (ay + minY < margin)
                shiftY = margin - (ay + minY)
            else if (ay + maxY > root.height - margin)
                shiftY = (root.height - margin) - (ay + maxY)
            root.menuCenterX = ax + (minX + maxX) / 2 + shiftX
            root.menuCenterY = ay + (minY + maxY) / 2 + shiftY
            for (let i = 0; i < five.length; ++i) {
                const group = five[i]
                if (!group.length)
                    continue
                const px = ax + rects[i].x + shiftX
                const py = ay + rects[i].y + shiftY
                nextPanels.push({ x: px, y: py, w: panelW, h: rects[i].h })
                for (let row = 0; row < group.length; ++row) {
                    const cmd = group[row]
                    nextCards.push({
                        group: i,
                        index: row,
                        cmdId: cmd.cmdId,
                        label: cmd.label,
                        enabled: !!cmd.enabled,
                        isToggle: !!cmd.isToggle,
                        checked: !!cmd.checked,
                        showNumber: false,
                        number: 0,
                        x: px + 1,
                        y: py + padY + row * rowH,
                        w: panelW - 2,
                        h: rowH,
                        fullW: panelW - 2,
                        centerX: px + panelW / 2
                    })
                }
            }
        } else {
            const radius = 142
            const cardH = 26
            const gap = 4
            root.menuCenterX = ax
            root.menuCenterY = ay
            const sectorCount = Math.max(
                1, Math.min(8, Number(pieData.sectors || groups.length || 8))
            )
            for (let s = 0; s < sectorCount; ++s) {
                const cmds = groups[s] || []
                if (!cmds.length)
                    continue
                const base = -Math.PI / 2 + s * 2 * Math.PI / sectorCount
                const stackVertical = Math.abs(-Math.sin(base)) > Math.abs(Math.cos(base))
                const count = cmds.length
                for (let idx = 0; idx < count; ++idx) {
                    const cmd = cmds[idx]
                    const number = s + 1
                    const rawW = root.ringCardRawWidth(cmd, String(number))
                    const w = root.ringCardWidth(cmd, String(number))
                    const fullW = Math.max(w, rawW)
                    const offset = (idx - (count - 1) / 2) * (cardH + gap)
                    let bx = ax + radius * Math.cos(base)
                    let by = ay + radius * Math.sin(base)
                    if (count > 1) {
                        if (stackVertical) {
                            by += offset
                        } else {
                            bx += offset * (-Math.sin(base))
                            by += offset * Math.cos(base)
                        }
                    }
                    bx = Math.max(w / 2 + 4, Math.min(root.width - w / 2 - 4, bx))
                    by = Math.max(cardH / 2 + 4, Math.min(root.height - cardH / 2 - 4, by))
                    nextCards.push({
                        group: s,
                        index: idx,
                        cmdId: cmd.cmdId,
                        label: cmd.label,
                        enabled: !!cmd.enabled,
                        isToggle: !!cmd.isToggle,
                        checked: !!cmd.checked,
                        showNumber: true,
                        number: number,
                        x: bx - w / 2,
                        y: by - cardH / 2,
                        w: w,
                        h: cardH,
                        fullW: fullW,
                        centerX: bx
                    })
                }
            }
        }
        root.panels = nextPanels
        root.cards = nextCards
    }

    function cardAt(px, py) {
        let best = null
        let bestDist = 1e18
        for (let i = 0; i < root.cards.length; ++i) {
            const card = root.cards[i]
            if (px >= card.x && px <= card.x + card.w
                    && py >= card.y && py <= card.y + card.h) {
                const cx = card.x + card.w / 2
                const cy = card.y + card.h / 2
                const d = (px - cx) * (px - cx) + (py - cy) * (py - cy)
                if (d < bestDist) {
                    bestDist = d
                    best = card
                }
            }
        }
        if (best)
            return best
        if (root.layout !== "ring")
            return null
        // Directional fallback: the whole sector wedge stays hot so a
        // spring-loaded flick can commit without landing on a card.
        const dx = px - root.anchorX
        const dy = py - root.anchorY
        const dist = Math.sqrt(dx * dx + dy * dy)
        if (dist < root.centerRadius || dist > 210)
            return null
        const angle = (Math.atan2(dy, dx) * 180 / Math.PI + 450) % 360
        const count = Math.max(
            1, Math.min(8, Number(pieData.sectors || root.groups.length || 8))
        )
        const span = 360 / count
        const sector = Math.floor((angle + span / 2) / span) % count
        let nearest = null
        let nearestDist = 1e18
        for (let i = 0; i < root.cards.length; ++i) {
            const card = root.cards[i]
            if (card.group !== sector)
                continue
            const cx = card.x + card.w / 2
            const cy = card.y + card.h / 2
            const d = (px - cx) * (px - cx) + (py - cy) * (py - cy)
            if (d < nearestDist) {
                nearestDist = d
                nearest = card
            }
        }
        return nearest
    }

    function updateHover(px, py) {
        if (!root.visible)
            return
        const hit = root.cardAt(px, py)
        let group = -1
        let index = -1
        let cmdId = ""
        if (hit && hit.enabled) {
            group = hit.group
            index = hit.index
            cmdId = hit.cmdId
        }
        if (group !== root.hoverGroup || index !== root.hoverIndex) {
            root.hoverGroup = group
            root.hoverIndex = index
            MainWindow.setPieMenuHover(cmdId)
        }
    }

    function clearHover() {
        if (root.hoverGroup === -1 && root.hoverIndex === -1)
            return
        root.hoverGroup = -1
        root.hoverIndex = -1
        MainWindow.setPieMenuHover("")
    }

    onVisibleChanged: {
        if (!visible) {
            openAnim.stop()
            root.openProgress = 1.0
            root.panels = []
            root.cards = []
            root.clearHover()
        } else {
            root.rebuildLayout()
            root.startOpenAnimation()
        }
    }
    onPieDataChanged: {
        if (root.token !== root.lastToken) {
            root.lastToken = root.token
            root.hoverGroup = -1
            root.hoverIndex = -1
            MainWindow.setPieMenuHover("")
        }
        root.rebuildLayout()
    }
    onWidthChanged: root.rebuildLayout()
    onHeightChanged: root.rebuildLayout()

    // Single input layer: cards are visual only so one MouseArea can handle
    // hover, pin clicks, click-outside cancel and holding-state cancel.
    MouseArea {
        id: inputArea
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        z: 0

        onPositionChanged: function(mouse) {
            root.updateHover(mouse.x, mouse.y)
        }
        onExited: root.clearHover()
        onPressed: function(mouse) {
            mouse.accepted = true
            if (MainWindow.pieMenuState === "holding") {
                MainWindow.cancelPieMenu()
                return
            }
            if (MainWindow.pieMenuState !== "pin")
                return
            const hit = root.cardAt(mouse.x, mouse.y)
            if (mouse.button === Qt.LeftButton && hit && hit.enabled)
                MainWindow.activatePieCommand(hit.cmdId)
            else
                MainWindow.cancelPieMenu()
        }
        onDoubleClicked: function(mouse) {
            mouse.accepted = true
        }
        onWheel: function(wheel) {
            wheel.accepted = true
        }
    }

    Item {
        id: contentLayer
        anchors.fill: parent
        opacity: root.openProgress
        z: 1
        transform: Scale {
            origin.x: root.menuCenterX
            origin.y: root.menuCenterY
            xScale: root.openScale
            yScale: root.openScale
        }

        Rectangle {
            id: centerRing
            visible: root.visible && root.layout === "ring"
            x: root.anchorX - root.centerRadius
            y: root.anchorY - root.centerRadius
            width: root.centerRadius * 2
            height: width
            radius: width / 2
            color: "transparent"
            border.width: 2
            border.color: Theme.border
            opacity: 0.8
            z: 1
        }

        Text {
            id: titleText
            visible: root.visible && root.layout === "ring" && text.length > 0
            width: Math.min(240, root.width - 16)
            x: Math.max(8, Math.min(root.width - width - 8, root.anchorX - width / 2))
            y: Math.max(4, root.anchorY - root.centerRadius - 26 - height)
            horizontalAlignment: Text.AlignHCenter
            text: root.title
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            elide: Text.ElideRight
            z: 4
        }

        Repeater {
            model: root.panels

            delegate: Rectangle {
                id: panelRect
                required property var modelData

                x: modelData.x
                y: modelData.y
                width: modelData.w
                height: modelData.h
                radius: 6
                color: Theme.bgCard
                border.width: 1
                border.color: Theme.border
                z: 1
            }
        }

        Repeater {
            model: root.cards

            delegate: Rectangle {
                id: cardRect
                required property var modelData

                readonly property bool hovered: root.hoverGroup === modelData.group
                                                && root.hoverIndex === modelData.index
                // Legacy hover expand: ring cards capped at 240px widen to the
                // full label width while hovered (140ms OutCubic in legacy).
                property real expandProgress: 0.0
                readonly property real fullWidth: Number(modelData.fullW || modelData.w)
                readonly property real currentWidth: modelData.w
                                                     + (fullWidth - modelData.w) * expandProgress

                Component.onCompleted: expandProgress = hovered ? 1.0 : 0.0
                onHoveredChanged: expandProgress = hovered ? 1.0 : 0.0
                Behavior on expandProgress {
                    enabled: Theme.animationEnabled
                    NumberAnimation { duration: Theme.motionFast; easing.type: Easing.OutCubic }
                }

                x: root.layout === "ring"
                   ? Math.max(currentWidth / 2 + 4,
                              Math.min(root.width - currentWidth / 2 - 4, modelData.centerX))
                     - currentWidth / 2
                   : modelData.x
                y: modelData.y
                width: root.layout === "ring" ? currentWidth : modelData.w
                height: modelData.h
                radius: root.layout === "ring" ? 8 : 4
                color: hovered
                       ? Theme.accent
                       : (root.layout === "ring" ? Theme.bgCard : "transparent")
                border.width: root.layout === "ring" && !hovered ? 1 : 0
                border.color: hovered ? Theme.accent : Theme.border
                opacity: modelData.enabled ? 1.0 : 0.45
                z: hovered ? 3 : 2

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 8
                    anchors.rightMargin: 8
                    spacing: 6

                    Rectangle {
                        visible: cardRect.modelData.isToggle
                        Layout.preferredWidth: 12
                        Layout.preferredHeight: 12
                        Layout.alignment: Qt.AlignVCenter
                        radius: 3
                        color: cardRect.modelData.checked
                               ? (cardRect.hovered ? Theme.inverseText : Theme.accent)
                               : "transparent"
                        border.width: cardRect.modelData.checked ? 0 : 1
                        border.color: cardRect.hovered ? Theme.inverseText : Theme.textMuted

                        Rectangle {
                            visible: cardRect.modelData.checked
                            anchors.centerIn: parent
                            width: 5
                            height: 5
                            radius: 1
                            color: cardRect.hovered ? Theme.accent : Theme.inverseText
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        text: cardRect.modelData.label
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: cardRect.hovered ? Theme.inverseText : Theme.textPrimary
                        elide: Text.ElideRight
                    }

                    Text {
                        visible: cardRect.modelData.showNumber
                        text: String(cardRect.modelData.number)
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: cardRect.hovered ? Theme.inverseText : Theme.textMuted
                    }
                }
            }
        }
    }
}
