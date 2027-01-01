pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0

// Right-click canvas menu, two-column layout (navigation | content).
// Left column lists the category groups as plain rows; the right column
// shows only the active group's items under a quiet caption.  This keeps the
// hierarchy structural (nav vs. content) instead of relying on font size
// differences between folded titles and child rows.
//
// Placement: to the right of the pointer (flipping left near the edge); the
// active row's vertical centre is pinned to the opening point's horizontal
// line ("dial" slot) and the nav column reflows when the active group changes.
// Open/close slides the whole panel sideways from the anchor with a fade.
// Nothing is ever scaled, so item positions stay predictable under the mouse.
Popup {
    id: menu

    objectName: "canvasContextMenu"
    parent: Overlay.overlay
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    modal: false
    // Take key focus while open so CloseOnEscape reaches the popup.
    focus: true
    padding: 0

    property var groups: []
    // Target active group (changes immediately on hover/click) vs. the group
    // whose rows are actually rendered: the content column fades the old
    // rows out, then swaps to shownKey and fades the new rows in.
    property string expandedKey: ""
    property string shownKey: ""
    property string pendingExpandKey: ""
    property bool hoverArmed: false
    property bool animateExpansion: false
    property bool flippedLeft: false
    property real anchorX: 0
    property real anchorY: 0
    property real boundsWidth: 0
    property real boundsHeight: 0
    // The panel is placed once when opened (active row centred on the anchor
    // line) and then stays put while groups change, so the rows never slide
    // out from under the pointer.  Only the bottom-edge clamp may nudge it.
    property int anchorRowIndex: -1
    property real pointerGateX: 0
    property real pointerGateY: 0
    property real lastPointerX: 0
    property real lastPointerY: 0
    // Horizontal slide-in offset applied to the panel content.
    property real slideOffset: 0
    signal commandTriggered(string cmdId)

    readonly property int count: groups.length
    readonly property int panelPadding: Theme.space1
    readonly property int navWidth: 88
    readonly property int navGap: Theme.spaceHalf
    readonly property int itemColumnWidth: 168
    readonly property int rowHeight: Theme.space8 - Theme.space1
    readonly property int rowGap: 2
    readonly property int captionHeight: Theme.space6
    readonly property int margin: Theme.space2
    readonly property int expandDuration: Theme.motionNormal
    readonly property int hoverExpandDelay: 120
    readonly property int dwellInterval: 1000
    readonly property int openSlideDistance: Theme.space2
    readonly property int openDuration: Theme.motionFast
    readonly property int fadeOutDuration: 70

    readonly property var activeGroup: {
        for (let i = 0; i < menu.groups.length; ++i) {
            if (String(menu.groups[i].key || "") === menu.expandedKey)
                return menu.groups[i]
        }
        return null
    }
    readonly property var shownGroup: {
        for (let i = 0; i < menu.groups.length; ++i) {
            if (String(menu.groups[i].key || "") === menu.shownKey)
                return menu.groups[i]
        }
        return null
    }
    readonly property int shownRowCount: shownGroup ? (shownGroup.items || []).length : 0
    readonly property int panelWidth: navWidth + 1 + itemColumnWidth + panelPadding
    // Nav column height is fixed by the group count; the content column is
    // as tall as its rows.  The panel is the taller of the two.
    readonly property int navColumnHeight: groups.length * rowHeight
                                           + Math.max(0, groups.length - 1) * navGap
    readonly property int contentColumnHeight: captionHeight + rowGap
                                                + shownRowCount * rowHeight
                                                + Math.max(0, shownRowCount - 1) * rowGap
    readonly property int targetSurfaceHeight: Math.max(navColumnHeight, contentColumnHeight)
                                                + 2 * panelPadding
    // Animated height: eases whenever the shown group changes row count.
    property real surfaceHeight: targetSurfaceHeight

    width: panelWidth + 2 * margin
    height: surfaceHeight + 2 * margin

    NumberAnimation {
        id: heightAnim
        target: menu
        property: "surfaceHeight"
        duration: menu.expandDuration
        easing.type: Easing.OutCubic
    }

    onTargetSurfaceHeightChanged: {
        if (!menu.animateExpansion || !Theme.animationEnabled) {
            heightAnim.stop()
            menu.surfaceHeight = menu.targetSurfaceHeight
            return
        }
        heightAnim.stop()
        heightAnim.from = menu.surfaceHeight
        heightAnim.to = menu.targetSurfaceHeight
        heightAnim.restart()
    }

    readonly property int slideDirection: flippedLeft ? 1 : -1

    enter: Transition {
        enabled: Theme.animationEnabled
        ParallelAnimation {
            NumberAnimation {
                property: "opacity"
                from: 0.0
                to: 1.0
                duration: menu.openDuration
                easing.type: Easing.OutCubic
            }
            NumberAnimation {
                property: "slideOffset"
                from: menu.slideDirection * menu.openSlideDistance
                to: 0
                duration: menu.openDuration
                easing.type: Easing.OutCubic
            }
        }
    }

    exit: Transition {
        enabled: Theme.animationEnabled
        ParallelAnimation {
            NumberAnimation {
                property: "opacity"
                from: 1.0
                to: 0.0
                duration: menu.openDuration
                easing.type: Easing.InCubic
            }
            NumberAnimation {
                property: "slideOffset"
                from: 0
                to: menu.slideDirection * menu.openSlideDistance
                duration: menu.openDuration
                easing.type: Easing.InCubic
            }
        }
    }

    function hasGroup(key) {
        for (let i = 0; i < groups.length; ++i) {
            if (String(groups[i].key || "") === key)
                return true
        }
        return false
    }

    function rowIndexForKey(key) {
        for (let i = 0; i < groups.length; ++i) {
            if (String(groups[i].key || "") === key)
                return i
        }
        return -1
    }

    // Vertical centre of the anchor row (the row that was active when the
    // menu opened) inside the surface, excl. margin.
    function anchorRowCenterInSurface() {
        const idx = menu.anchorRowIndex
        if (idx < 0)
            return surfaceHeight / 2
        return panelPadding + idx * (rowHeight + navGap) + rowHeight / 2
    }

    // Pin the panel so the anchor row sits on the anchor line, then clamp
    // inside the bounds.  Called once on open; later height changes only
    // re-clamp so the panel never slides out from under the pointer.
    function placeAroundAnchor() {
        if (menu.boundsHeight <= 0)
            return
        let px = menu.flippedLeft ? menu.anchorX - menu.width : menu.anchorX
        if (menu.flippedLeft)
            px = Math.min(px, menu.boundsWidth - menu.margin - menu.width)
        else
            px = Math.max(menu.margin, Math.min(px, menu.boundsWidth - menu.margin - menu.width))
        let py = menu.anchorY - (menu.margin + menu.anchorRowCenterInSurface())
        if (py < menu.margin)
            py = menu.margin
        const maxY = menu.boundsHeight - menu.margin - menu.height
        if (py > maxY)
            py = Math.max(menu.margin, maxY)
        menu.x = px
        menu.y = py
    }

    // Keep the panel on screen while its height animates; never re-centres.
    function clampInBounds() {
        if (!menu.opened || menu.boundsHeight <= 0)
            return
        const maxY = menu.boundsHeight - menu.margin - menu.height
        if (menu.y > maxY)
            menu.y = Math.max(menu.margin, maxY)
        else if (menu.y < menu.margin)
            menu.y = menu.margin
    }

    function cancelHoverExpand() {
        menu.pendingExpandKey = ""
        hoverExpandTimer.stop()
    }

    function scheduleExpand(key) {
        if (menu.expandedKey === key) {
            menu.cancelHoverExpand()
            return
        }
        if (menu.pendingExpandKey === key && hoverExpandTimer.running)
            return
        menu.pendingExpandKey = key
        hoverExpandTimer.restart()
    }

    function activateItem(item) {
        const cmdId = String(item.cmdId || "")
        menu.close()
        if (cmdId.length > 0)
            menu.commandTriggered(cmdId)
    }

    function openNear(anchorX, anchorY, boundsWidth, boundsHeight, defaultKey) {
        if (groups.length === 0)
            return
        menu.animateExpansion = false
        menu.hoverArmed = false
        menu.anchorX = anchorX
        menu.anchorY = anchorY
        menu.boundsWidth = boundsWidth
        menu.boundsHeight = boundsHeight
        menu.pointerGateX = anchorX
        menu.pointerGateY = anchorY
        menu.lastPointerX = anchorX
        menu.lastPointerY = anchorY
        menu.cancelHoverExpand()
        let key = String(defaultKey || "")
        if (!menu.hasGroup(key))
            key = String(groups[0].key || "")
        menu.expandedKey = key
        menu.shownKey = key
        menu.anchorRowIndex = menu.rowIndexForKey(key)
        // Snap to the initial height; the open transition owns motion now.
        heightAnim.stop()
        contentFade.stop()
        rowsColumn.opacity = 1
        menu.surfaceHeight = menu.targetSurfaceHeight
        menu.flippedLeft = anchorX + menu.width > boundsWidth - menu.margin
        menu.placeAroundAnchor()
        menu.open()
        animationGateTimer.restart()
    }

    onHeightChanged: menu.clampInBounds()

    // Cross-fade the content column: fade the old rows out, swap shownKey,
    // fade the new rows in.  Panel height eases in parallel via heightAnim.
    onExpandedKeyChanged: {
        if (menu.expandedKey === menu.shownKey)
            return
        if (!menu.animateExpansion || !Theme.animationEnabled) {
            contentFade.stop()
            rowsColumn.opacity = 1
            menu.shownKey = menu.expandedKey
            return
        }
        contentFade.stop()
        contentFade.restart()
    }

    onClosed: {
        menu.cancelHoverExpand()
        menu.animateExpansion = false
    }

    Timer {
        id: hoverExpandTimer
        interval: menu.hoverExpandDelay
        repeat: false
        onTriggered: {
            const key = menu.pendingExpandKey
            menu.pendingExpandKey = ""
            if (key.length > 0 && menu.hasGroup(key)) {
                menu.hoverArmed = false
                menu.pointerGateX = menu.lastPointerX
                menu.pointerGateY = menu.lastPointerY
                menu.expandedKey = key
            }
        }
    }

    Timer {
        id: animationGateTimer
        interval: 0
        repeat: false
        onTriggered: menu.animateExpansion = true
    }

    background: Rectangle {
        color: "transparent"

        // Clicking the transparent outer margin closes the menu.
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.LeftButton | Qt.RightButton
            onClicked: menu.close()
        }
    }

    contentItem: Item {
        // Two-layer solid offset shadow, no blur effect.
        Rectangle {
            x: menu.margin + menu.slideOffset
            y: menu.margin + 3
            width: menu.panelWidth
            height: menu.surfaceHeight
            radius: Theme.radiusMd
            color: Theme.shadowSoft
        }
        Rectangle {
            x: menu.margin + menu.slideOffset
            y: menu.margin + 1
            width: menu.panelWidth
            height: menu.surfaceHeight
            radius: Theme.radiusMd
            color: Theme.shadowStrong
        }

        Rectangle {
            id: surface
            objectName: "canvasContextMenuSurface"
            x: menu.margin + menu.slideOffset
            y: menu.margin
            width: menu.panelWidth
            height: menu.surfaceHeight
            radius: Theme.radiusMd
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.cardBorder
            clip: true

            // Blank clicks inside the panel must not close the menu.
            MouseArea {
                anchors.fill: parent
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                onPressed: function(mouse) { mouse.accepted = true }
            }

            // ── Left column: group navigation ──────────────────────
            Column {
                id: navColumn
                x: menu.panelPadding
                y: menu.panelPadding
                width: menu.navWidth
                spacing: menu.navGap

                Repeater {
                    model: menu.groups

                    delegate: Rectangle {
                        id: navRow
                        required property var modelData
                        required property int index
                        objectName: "canvasContextMenuPanel_" + navRow.groupKey

                        readonly property string groupKey: String(modelData.key || "")
                        readonly property bool active: menu.expandedKey === navRow.groupKey

                        width: menu.navWidth
                        height: menu.rowHeight
                        radius: Theme.radiusSm
                        color: navRow.active
                               ? Theme.accentSelected
                               : (navMouse.containsMouse
                                  ? Theme.accentSelected
                                  : Theme.withAlpha(Theme.accentSelected, 0))

                        Behavior on color {
                            enabled: Theme.animationEnabled
                            ColorAnimation { duration: Theme.motionFast }
                        }

                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: Theme.space2
                            anchors.right: parent.right
                            anchors.rightMargin: Theme.space1
                            anchors.verticalCenter: parent.verticalCenter
                            text: String(navRow.modelData.title || "")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            font.weight: navRow.active ? Font.DemiBold : Font.Normal
                            color: navRow.active || navMouse.containsMouse
                                   ? Theme.textPrimary : Theme.textSecondary
                            elide: Text.ElideRight
                        }

                        // Active-row marker: a thin bar just inside the panel edge.
                        Rectangle {
                            visible: navRow.active
                            x: -menu.panelPadding + 1
                            y: navRow.radius
                            width: 3
                            height: parent.height - 2 * navRow.radius
                            radius: 1.5
                            color: Theme.accent
                        }

                        MouseArea {
                            id: navMouse
                            objectName: "canvasContextMenuHeader_" + navRow.groupKey
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: navRow.active ? Qt.ArrowCursor : Qt.PointingHandCursor
                            onEntered: {
                                if (navRow.active) {
                                    menu.cancelHoverExpand()
                                } else if (menu.hoverArmed) {
                                    menu.scheduleExpand(navRow.groupKey)
                                }
                            }
                            onPositionChanged: function(mouse) {
                                const pt = navMouse.mapToItem(menu.parent, mouse.x, mouse.y)
                                menu.lastPointerX = pt.x
                                menu.lastPointerY = pt.y
                                if (navRow.active)
                                    return
                                if (!menu.hoverArmed) {
                                    const dx = pt.x - menu.pointerGateX
                                    const dy = pt.y - menu.pointerGateY
                                    if (dx * dx + dy * dy < 36)
                                        return
                                    menu.hoverArmed = true
                                }
                                menu.scheduleExpand(navRow.groupKey)
                            }
                            onExited: {
                                if (menu.pendingExpandKey === navRow.groupKey)
                                    menu.cancelHoverExpand()
                            }
                            onClicked: {
                                if (!navRow.active) {
                                    menu.cancelHoverExpand()
                                    menu.hoverArmed = false
                                    menu.pointerGateX = menu.lastPointerX
                                    menu.pointerGateY = menu.lastPointerY
                                    menu.expandedKey = navRow.groupKey
                                }
                            }
                        }
                    }
                }
            }

            // ── Right column: shown group's items ──────────────────
            // Geometry is derived from the panel so the column always ends
            // panelPadding inside the right border (no hover overflow).
            Column {
                id: contentColumn
                x: menu.panelPadding + menu.navWidth + 1
                y: menu.panelPadding
                width: menu.panelWidth - x - menu.panelPadding
                spacing: menu.rowGap
                // Whole column (caption + rows) fades on group switch.
                opacity: 1.0

                SequentialAnimation {
                    id: contentFade
                    // Fade the old rows out, swap to the new group, fade in.
                    NumberAnimation {
                        target: contentColumn
                        property: "opacity"
                        to: 0.0
                        duration: menu.fadeOutDuration
                        easing.type: Easing.InCubic
                    }
                    ScriptAction {
                        script: menu.shownKey = menu.expandedKey
                    }
                    NumberAnimation {
                        target: contentColumn
                        property: "opacity"
                        to: 1.0
                        duration: menu.openDuration
                        easing.type: Easing.OutCubic
                    }
                }

                // Quiet caption naming the shown group.
                Item {
                    width: parent.width
                    height: menu.captionHeight

                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.space2
                        anchors.verticalCenter: parent.verticalCenter
                        text: menu.shownGroup ? String(menu.shownGroup.title || "") : ""
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        font.weight: Font.DemiBold
                        color: Theme.textMuted
                    }
                }

                Column {
                    id: rowsColumn
                    width: parent.width
                    spacing: menu.rowGap

                    Repeater {
                        model: menu.shownGroup ? (menu.shownGroup.items || []) : []

                        delegate: Rectangle {
                            id: row
                            required property var modelData
                            property real dwellProgress: 0.0
                            objectName: "canvasContextMenuRow_" + String(row.modelData.cmdId || "")

                            function dwellAllowed() {
                                return Settings.contextMenuHoverApply
                                    && !!row.modelData.enabled
                                    && menu.opened
                            }

                            function startDwell() {
                                if (!dwellAllowed() || dwellTimer.running)
                                    return
                                row.dwellProgress = 0
                                dwellAnim.restart()
                                dwellTimer.restart()
                            }

                            function stopDwell() {
                                if (dwellTimer.running)
                                    dwellTimer.stop()
                                dwellAnim.stop()
                                row.dwellProgress = 0
                            }

                            width: menu.panelWidth - (menu.panelPadding + menu.navWidth + 1)
                                   - menu.panelPadding
                            height: menu.rowHeight
                            radius: Theme.radiusSm
                            color: rowMouse.containsMouse && row.modelData.enabled
                                   ? Theme.accentSelected
                                   : Theme.withAlpha(Theme.accentSelected, 0)
                            opacity: row.modelData.enabled ? 1.0 : 0.55

                            Behavior on color {
                                enabled: Theme.animationEnabled
                                ColorAnimation { duration: Theme.motionFast }
                            }

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: Theme.space2
                                anchors.rightMargin: Theme.space2
                                spacing: Theme.space1

                                Rectangle {
                                    visible: !!row.modelData.checkable
                                    Layout.preferredWidth: 12
                                    Layout.preferredHeight: 12
                                    Layout.alignment: Qt.AlignVCenter
                                    radius: 3
                                    color: row.modelData.checked
                                           ? (rowMouse.containsMouse && row.modelData.enabled
                                              ? Theme.inverseText : Theme.accent)
                                           : Theme.withAlpha(Theme.accent, 0)
                                    border.width: row.modelData.checked ? 0 : 1
                                    border.color: rowMouse.containsMouse && row.modelData.enabled
                                                  ? Theme.accent : Theme.textMuted

                                    Text {
                                        anchors.centerIn: parent
                                        visible: !!row.modelData.checked
                                        text: "✓"
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: Theme.inverseText
                                    }
                                }

                                Text {
                                    Layout.fillWidth: true
                                    text: String(row.modelData.label || "")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeBody
                                    color: row.modelData.enabled
                                           ? Theme.textPrimary : Theme.textDisabled
                                    elide: Text.ElideRight
                                    verticalAlignment: Text.AlignVCenter
                                }

                                Text {
                                    visible: String(row.modelData.shortcut || "").length > 0
                                    text: String(row.modelData.shortcut || "")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: row.modelData.enabled
                                           ? Theme.textSecondary : Theme.textDisabled
                                    verticalAlignment: Text.AlignVCenter
                                }
                            }

                            // Dwell-to-apply progress line (only when enabled in Settings).
                            Rectangle {
                                anchors.left: parent.left
                                anchors.bottom: parent.bottom
                                height: 2
                                width: parent.width * row.dwellProgress
                                radius: 1
                                color: Theme.accent
                                visible: row.dwellProgress > 0.001
                            }

                            Timer {
                                id: dwellTimer
                                interval: menu.dwellInterval
                                repeat: false
                                onTriggered: {
                                    const allowed = row.dwellAllowed()
                                    row.dwellProgress = 0
                                    if (allowed && rowMouse.containsMouse)
                                        menu.activateItem(row.modelData)
                                }
                            }

                            NumberAnimation {
                                id: dwellAnim
                                target: row
                                property: "dwellProgress"
                                from: 0.0
                                to: 1.0
                                duration: menu.dwellInterval
                                easing.type: Easing.Linear
                            }

                            Connections {
                                target: menu
                                function onOpenedChanged() {
                                    if (!menu.opened)
                                        row.stopDwell()
                                }
                            }

                            Connections {
                                target: Settings
                                function onContextMenuHoverApplyChanged() {
                                    if (!Settings.contextMenuHoverApply)
                                        row.stopDwell()
                                }
                            }

                            MouseArea {
                                id: rowMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                enabled: !!row.modelData.enabled
                                cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                onEnabledChanged: {
                                    if (!enabled)
                                        row.stopDwell()
                                }
                                onEntered: row.startDwell()
                                onPositionChanged: function(mouse) {
                                    row.startDwell()
                                }
                                onExited: row.stopDwell()
                                onCanceled: row.stopDwell()
                                onClicked: {
                                    row.stopDwell()
                                    menu.activateItem(row.modelData)
                                }
                            }
                        }
                    }
                }
            }
        }

        // Subtle vertical divider between nav and content columns.
        Rectangle {
            x: menu.margin + menu.slideOffset + menu.panelPadding + menu.navWidth + 0.5
            y: menu.margin + menu.panelPadding + Theme.space1
            width: 1
            height: menu.surfaceHeight - 2 * menu.panelPadding - 2 * Theme.space1
            color: Theme.cardBorder
        }
    }
}
