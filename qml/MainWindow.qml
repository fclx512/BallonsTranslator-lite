import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import Ballons.Pipeline 1.0
import "components"
import "shell"
import "canvas"

// Main window shell POC: frameless window with custom title bar, left rail
// (page list / global search panels), central canvas, right panel (drawing /
// text skeletons) and bottom toolbar.  Mirrors the visible layout of
// ui/mainwindow.py without importing legacy widgets into this process.
ApplicationWindow {
    id: window

    onClosing: function(close) {
        MainWindow.flushPendingConfigSave()
    }

    objectName: "mainWindow"
    width: 1280
    height: 820
    minimumWidth: 900
    minimumHeight: 600
    visible: true
    title: MainWindow.titleText
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody
    flags: Qt.Window | Qt.FramelessWindowHint

    readonly property int edgeResizeThickness: Theme.space1
    // Panel widths come from the shared design tokens (legacy MainWindow
    // PAGE_LIST_WIDTH / SEARCH_WIDTH and right panel 360px).
    readonly property int pageListWidth: Theme.panelWidthPageList
    readonly property int searchPanelWidth: Theme.panelWidthSearch
    readonly property int rightPanelWidth: Theme.panelWidthRight
    readonly property var shortcutMap: MainWindow.shortcutMap
    function isEditableFocusItem(item) {
        return item !== null
            && (item.cursorPosition !== undefined || item.editable === true)
    }
    readonly property bool editingText: window.isEditableFocusItem(window.activeFocusItem)
    property real pageListAnimatedWidth: MainWindow.pageListVisible ? pageListWidth : 0
    property real searchPanelAnimatedWidth: MainWindow.searchPanelVisible ? searchPanelWidth : 0
    property bool leftPanelTransitionAnimated: true
    readonly property int leftRailWidth: Theme.space10 + Theme.space2
    readonly property int leftPanelsRawWidth: leftRailWidth + Theme.space1
        + (MainWindow.pageListVisible ? pageListWidth : 0)
        + (MainWindow.searchPanelVisible ? searchPanelWidth : 0)
    readonly property bool sectionOverlayNeedsLeftYield: {
        if (!sectionOverlay.anyPopupOpen)
            return false
        if (!MainWindow.pageListVisible && !MainWindow.searchPanelVisible)
            return false
        var popupWidth = sectionOverlay.reservedWidth
        if (!(popupWidth > 0))
            return false
        var host = sectionOverlay.hostMetrics
        var available = host.sidebarLeft - host.rightGap - leftPanelsRawWidth
        return popupWidth > available + 0.5
    }

    function syncLeftPanelWidths(instant) {
        window.leftPanelTransitionAnimated = !instant
        window.pageListAnimatedWidth = (MainWindow.pageListVisible
            && !window.sectionOverlayNeedsLeftYield) ? window.pageListWidth : 0
        window.searchPanelAnimatedWidth = (MainWindow.searchPanelVisible
            && !window.sectionOverlayNeedsLeftYield) ? window.searchPanelWidth : 0
    }

    onSectionOverlayNeedsLeftYieldChanged: {
        window.syncLeftPanelWidths(window.sectionOverlayNeedsLeftYield)
    }

    Connections {
        target: MainWindow
        function onLeftPanelChanged() {
            window.syncLeftPanelWidths(false)
        }
    }

    Behavior on pageListAnimatedWidth {
        enabled: Theme.animationEnabled && window.leftPanelTransitionAnimated
        NumberAnimation { duration: Theme.motionNormal; easing.type: Easing.OutCubic }
    }
    Behavior on searchPanelAnimatedWidth {
        enabled: Theme.animationEnabled && window.leftPanelTransitionAnimated
        NumberAnimation { duration: Theme.motionNormal; easing.type: Easing.OutCubic }
    }

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    // ── title-bar menu keyboard access ───────────────────────
    // Title-bar menus live inside TitleBar.qml; expose Alt+E/V/T/H to open them
    // and force Esc/outside-click closing from the shell root.  The button
    // components themselves are not focusable (focus ring lives in TitleBar).
    function _findChildItem(rootItem, name) {
        if (!rootItem || !rootItem.children)
            return null
        for (var i = 0; i < rootItem.children.length; ++i) {
            var child = rootItem.children[i]
            if (child.objectName === name)
                return child
            var found = _findChildItem(child, name)
            if (found)
                return found
        }
        return null
    }

    function _titleMenus() {
        var menus = []
        if (!titleBar)
            return menus
        var resources = titleBar.resources
        for (var i = 0; i < resources.length; ++i) {
            var res = resources[i]
            if (res && typeof res.open === "function" && typeof res.close === "function")
                menus.push(res)
        }
        return menus
    }

    function openTitleMenu(index) {
        var menus = _titleMenus()
        if (index < 0 || index >= menus.length)
            return
        var menu = menus[index]
        for (var i = 0; i < menus.length; ++i) {
            if (menus[i] !== menu && menus[i].opened)
                menus[i].close()
        }
        if (menu.opened) {
            menu.close()
            return
        }
        var buttonNames = ["titleEditButton", "titleViewButton", "titleToolsButton", "titleHelpButton"]
        var button = _findChildItem(titleBar, buttonNames[index])
        if (button) {
            var pos = button.mapToItem(titleBar, 0, button.height)
            menu.x = pos.x
            menu.y = pos.y
        }
        menu.open()
        if (typeof menu.forceActiveFocus === "function")
            menu.forceActiveFocus()
    }

    Component.onCompleted: {
        var menus = _titleMenus()
        for (var i = 0; i < menus.length; ++i) {
            menus[i].closePolicy = Popup.CloseOnEscape | Popup.CloseOnPressOutside
            menus[i].focus = true
        }
    }

    Shortcut {
        sequence: "Alt+E"
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: window.openTitleMenu(0)
    }
    Shortcut {
        sequence: "Alt+V"
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: window.openTitleMenu(1)
    }
    Shortcut {
        sequence: "Alt+T"
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: window.openTitleMenu(2)
    }
    Shortcut {
        sequence: "Alt+H"
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: window.openTitleMenu(3)
    }

    // Section floating-card host hooks (TypingPanel / TextListPanel bind these
    // through hostWindow).
    function isSectionOpen(key) {
        return sectionOverlay ? sectionOverlay.isSectionOpen(key) : false
    }

    function toggleSection(key) {
        if (sectionOverlay)
            sectionOverlay.toggleSection(key)
    }

    function closeSection(key) {
        if (sectionOverlay)
            sectionOverlay.closeSection(key)
    }

    function closeReviewOverlay() {
        if (typeof reviewTranslateOverlay !== "undefined"
                && reviewTranslateOverlay.visible)
            reviewTranslateOverlay.requestClose()
        else if (MainWindow.sentenceTranslateVisible)
            MainWindow.closeSentenceTranslate()
    }

    function statusToneFor(message) {
        var text = String(message || "").toLowerCase()
        if (text.indexOf("fail") >= 0 || text.indexOf("error") >= 0
                || text.indexOf("invalid") >= 0 || text.indexOf("unsupported") >= 0
                || text.indexOf("cannot") >= 0 || text.indexOf("错误") >= 0
                || text.indexOf("失败") >= 0)
            return "danger"
        if (text.indexOf("no project") >= 0 || text.indexOf("no save") >= 0
                || text.indexOf("no export") >= 0 || text.indexOf("no target") >= 0
                || text.indexOf("select") >= 0 || text.indexOf("missing") >= 0)
            return "warning"
        return "neutral"
    }

    // ── command palette (Ctrl+K) ─────────────────────────────
    function paletteKey(actionId) {
        var keys = window.shortcutMap[actionId]
        return (keys && keys.length > 0) ? String(keys[0]) : ""
    }
    function paletteEntry(id, title, group, keys, enabled) {
        return {
            "id": id,
            "title": title,
            "group": group,
            "keys": keys || "",
            "enabled": enabled !== false
        }
    }
    function commandPaletteEntries() {
        var canEdit = !Pipeline.isRunning && !MainWindow.inpaintBusy
                && !MainWindow.inpaintConfirmPending
        var notEditing = canEdit && !window.editingText
        var entries = []
        function add(id, title, group, keys, enabled) {
            entries.push(window.paletteEntry(id, title, group, keys, enabled))
        }
        var navGroup = qsTranslate("CommandPalette", "Navigate")
        add("prev_page", qsTranslate("_ShortcutRow", "Page Up"), navGroup, window.paletteKey("prev_page"), MainWindow.pageCount > 1)
        add("next_page", qsTranslate("_ShortcutRow", "Page Down"), navGroup, window.paletteKey("next_page"), MainWindow.pageCount > 1)
        add("page_search", qsTranslate("_ShortcutRow", "Page Search"), navGroup, window.paletteKey("page_search"), canEdit)
        add("global_search", qsTranslate("_ShortcutRow", "Global Search"), navGroup, window.paletteKey("global_search"), canEdit)
        add("toggle_page_list", qsTranslate("CommandPalette", "Toggle Page List"), navGroup, "", canEdit)
        add("toggle_search_panel", qsTranslate("CommandPalette", "Toggle Search Panel"), navGroup, "", canEdit)

        var editGroup = qsTranslate("CommandPalette", "Edit")
        add("undo", qsTranslate("_ShortcutRow", "Undo"), editGroup, window.paletteKey("undo"), MainWindow.canUndo && notEditing)
        add("redo", qsTranslate("_ShortcutRow", "Redo"), editGroup, window.paletteKey("redo"), MainWindow.canRedo && notEditing)
        add("save_project", qsTranslate("CommandPalette", "Save Project"), editGroup, "Ctrl+S", canEdit)
        add("select_all", qsTranslate("_ShortcutRow", "Select All"), editGroup, window.paletteKey("select_all"), MainWindow.textEditMode && notEditing)
        add("merge_blks", qsTranslate("_ShortcutRow", "Merge Text Blocks"), editGroup, window.paletteKey("merge_blks"), MainWindow.textEditMode && notEditing)
        add("delete_blks", qsTranslate("_ShortcutRow", "Delete"), editGroup, window.paletteKey("delete_blks"), notEditing)
        add("textedit_mode", qsTranslate("_ShortcutRow", "Text Editor"), editGroup, window.paletteKey("textedit_mode"), notEditing)
        add("drawboard_mode", qsTranslate("_ShortcutRow", "Draw Board"), editGroup, window.paletteKey("drawboard_mode"), notEditing)
        add("textblock_mode", qsTranslate("_ShortcutRow", "Text Block"), editGroup, window.paletteKey("textblock_mode"), MainWindow.textEditMode && notEditing)
        add("italic", qsTranslate("_ShortcutRow", "Italic"), editGroup, window.paletteKey("italic"), MainWindow.selectedBlockCount > 0 && !Pipeline.isRunning)
        add("strike", qsTranslate("_ShortcutRow", "Strike-through"), editGroup, window.paletteKey("strike"), MainWindow.selectedBlockCount > 0 && !Pipeline.isRunning)
        add("underline", qsTranslate("_ShortcutRow", "Underline"), editGroup, window.paletteKey("underline"), MainWindow.selectedBlockCount > 0 && !Pipeline.isRunning)

        var toolsGroup = qsTranslate("CommandPalette", "Tools")
        add("hand_tool", qsTranslate("_ShortcutRow", "Hand Tool"), toolsGroup, window.paletteKey("hand_tool"), MainWindow.paintMode && notEditing)
        add("rect_tool", qsTranslate("_ShortcutRow", "Rect Tool"), toolsGroup, window.paletteKey("rect_tool"), MainWindow.paintMode && notEditing)
        add("inpaint_tool", qsTranslate("_ShortcutRow", "Inpaint Tool"), toolsGroup, window.paletteKey("inpaint_tool"), MainWindow.paintMode && notEditing)
        add("ai_tool", qsTranslate("_ShortcutRow", "AI Inpaint"), toolsGroup, window.paletteKey("ai_tool"), MainWindow.paintMode && notEditing)
        add("quick_symbol", qsTranslate("_ShortcutRow", "Soft Keyboard"), toolsGroup, window.paletteKey("quick_symbol"), canEdit)
        add("path_reorder", qsTranslate("_ShortcutRow", "Path Reorder"), toolsGroup, window.paletteKey("path_reorder"), canEdit)

        var viewGroup = qsTranslate("CommandPalette", "View")
        add("zoom_in", qsTranslate("_ShortcutRow", "Zoom In"), viewGroup, window.paletteKey("zoom_in"), canEdit)
        add("zoom_out", qsTranslate("_ShortcutRow", "Zoom Out"), viewGroup, window.paletteKey("zoom_out"), canEdit)
        add("fit_window", qsTranslate("CommandPalette", "Fit to Window"), viewGroup, "Ctrl+0", canEdit)
        add("toggle_original_opacity", qsTranslate("_ShortcutRow", "Toggle Original Compare"), viewGroup, window.paletteKey("toggle_original_opacity"), canEdit)

        var panelsGroup = qsTranslate("CommandPalette", "Panels")
        add("section:effects", qsTranslate("FontFormatPanel", "Text Effect"), panelsGroup, "", canEdit)
        add("section:transform", qsTranslate("FontFormatPanel", "Text Transform"), panelsGroup, "", canEdit)
        add("section:bubble", qsTranslate("FontFormatPanel", "Bubble"), panelsGroup, "", canEdit)
        add("section:emphasis", qsTranslate("FontFormatPanel", "Emphasis Marks"), panelsGroup, "", canEdit)
        add("section:advanced", qsTranslate("FontFormatPanel", "Advanced Text Format"), panelsGroup, "", canEdit)
        add("section:history", qsTranslate("FontFormatPanel", "History"), panelsGroup, "", canEdit)

        var windowGroup = qsTranslate("CommandPalette", "Window")
        add("open_settings", qsTranslate("CommandPalette", "Open Settings"), windowGroup, "", true)
        add("run_pipeline", qsTranslate("CommandPalette", "Run Pipeline"), windowGroup, "", true)
        add("font_style_manager", qsTranslate("CommandPalette", "Font Style Manager"), windowGroup, "", canEdit)
        add("workbench_merge", qsTranslate("CommandPalette", "Workbench: Merge Text Blocks"), windowGroup, "", canEdit)
        add("workbench_simple_inpaint", qsTranslate("CommandPalette", "Workbench: Simple Background Fill"), windowGroup, "", canEdit)
        add("about", qsTranslate("CommandPalette", "About"), windowGroup, "", true)
        return entries
    }
    function openCommandPalette() {
        if (Pipeline.isRunning || MainWindow.inpaintBusy || MainWindow.inpaintConfirmPending)
            return
        commandPalette.entries = window.commandPaletteEntries()
        commandPalette.open()
    }
    function runPaletteCommand(id) {
        if (id === "prev_page") {
            window.navigatePrev(false)
        } else if (id === "next_page") {
            window.navigateNext(false)
        } else if (id === "toggle_page_list") {
            MainWindow.togglePageList()
        } else if (id === "toggle_search_panel") {
            MainWindow.toggleSearchPanel()
        } else if (id === "zoom_in") {
            MainWindow.requestZoomIn()
        } else if (id === "zoom_out") {
            MainWindow.requestZoomOut()
        } else if (id === "fit_window") {
            MainWindow.requestFitToWindow()
        } else if (id === "open_settings") {
            MainWindow.toggleConfigPanel()
        } else if (id === "run_pipeline") {
            MainWindow.triggerAction("run")
        } else if (id === "select_all") {
            MainWindow.selectAllBlocks()
        } else if (id === "merge_blks") {
            MainWindow.mergeSelectedBlocks()
        } else if (id === "delete_blks") {
            MainWindow.deleteSelectedBlocks(1)
        } else if (id === "textedit_mode") {
            MainWindow.setTextEditMode(!MainWindow.textEditMode)
        } else if (id === "drawboard_mode") {
            MainWindow.setPaintMode(!MainWindow.paintMode)
        } else if (id === "textblock_mode") {
            MainWindow.setTextBlockMode(!MainWindow.textBlockMode)
        } else if (id === "italic") {
            MainWindow.setSelectedItalic(!MainWindow.selectedItalic)
        } else if (id === "strike") {
            MainWindow.setSelectedStrikeout(!MainWindow.selectedStrikeout)
        } else if (id === "underline") {
            MainWindow.setSelectedUnderline(!MainWindow.selectedUnderline)
        } else if (id === "hand_tool") {
            MainWindow.setDrawingTool("hand")
        } else if (id === "rect_tool") {
            MainWindow.setDrawingTool("rect")
        } else if (id === "inpaint_tool") {
            MainWindow.setDrawingTool("inpaint")
        } else if (id === "ai_tool") {
            MainWindow.setDrawingTool("ai")
        } else if (id === "quick_symbol") {
            MainWindow.setSoftKeyboardEnabled(!MainWindow.softKeyboardEnabled)
        } else if (id.indexOf("section:") === 0) {
            var key = id.substring(8)
            if (sectionOverlay) {
                if (sectionOverlay.isSectionOpen(key))
                    sectionOverlay.closeSection(key)
                else
                    sectionOverlay.openSection(key)
            }
        } else {
            MainWindow.triggerAction(id)
        }
    }

    Item {
        id: contentRoot
        anchors.fill: parent

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            TitleBar {
                id: titleBar
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.space8
            }

            RowLayout {
                objectName: "mainContentRow"
                enabled: !Pipeline.isRunning
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 0

                LeftBar {
                    enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                             && !MainWindow.inpaintConfirmPending
                }

                // Legacy leftStackWidget / global_search_widget are embedded in
                // the main row (push the canvas right rather than overlaying it).
                Item {
                    Layout.preferredWidth: window.pageListAnimatedWidth
                    Layout.fillHeight: true
                    clip: true
                    visible: MainWindow.pageListVisible || window.pageListAnimatedWidth > 1
                    PageListPanel {
                        anchors.fill: parent
                    }
                }

                Item {
                    Layout.preferredWidth: window.searchPanelAnimatedWidth
                    Layout.fillHeight: true
                    clip: true
                    visible: MainWindow.searchPanelVisible || window.searchPanelAnimatedWidth > 1
                    SearchPanel {
                        anchors.fill: parent
                    }
                }

                // Legacy mainHLayout.addSpacing(SPACE_1) before centralStack.
                Item {
                    Layout.preferredWidth: Theme.space1
                    Layout.fillHeight: true
                }

                // Legacy right panel container: canvas | 4px | right panel | 4px margin.
                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: Theme.space1

                    CanvasView {
                        id: canvasView
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                    }

                    // Layout slot only; RightPanel is hosted in rightPanelMask
                    // above the section overlay so cards slide out from behind it.
                    Item {
                        id: rightPanelSlot
                        Layout.preferredWidth: MainWindow.rightPanelVisible ? window.rightPanelWidth : 0
                        Layout.fillHeight: true
                    }

                    Item {
                        Layout.preferredWidth: Theme.space1
                        Layout.fillHeight: true
                    }
                }
            }

            BottomBar {
                enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                         && !MainWindow.inpaintConfirmPending
            }
        }

        // Typing section floating cards sit above the shell content and below
        // pipeline/status overlays; cards slide horizontally from the
        // column side rather than scaling out of their trigger icon.
        TypingSectionOverlay {
            id: sectionOverlay
            anchors.fill: parent
            z: 70
            panel: rightPanel.typingPanel
            canvasItem: canvasView
        }

        // Right text/edit panel is a higher-layer mask: floating cards slide
        // out from behind it instead of covering it.
        Item {
            id: rightPanelMask
            z: 72
            visible: MainWindow.rightPanelVisible
            enabled: !Pipeline.isRunning
            readonly property point slotPos: {
                rightPanelSlot.x
                rightPanelSlot.y
                rightPanelSlot.width
                rightPanelSlot.height
                return rightPanelSlot.mapToItem(contentRoot, 0, 0)
            }
            x: slotPos.x
            y: slotPos.y
            width: rightPanelSlot.width
            height: rightPanelSlot.height
            clip: true

            Rectangle {
                anchors.fill: parent
                color: Theme.bgWindow
            }

            RightPanel {
                id: rightPanel
                anchors.fill: parent
                visible: true
                openSections: sectionOverlay.openSections
            }

            // While the symbol keyboard card is open, a click on the right
            // panel dismisses it and consumes that press (legacy popup rule).
            MouseArea {
                anchors.fill: parent
                z: 1
                visible: sectionOverlay.isSectionOpen("symbol")
                acceptedButtons: Qt.AllButtons
                onPressed: function(mouse) {
                    sectionOverlay.closeSection("symbol")
                    mouse.accepted = true
                }
            }
        }

        // Translate Page floating column: inside the canvas area, below the
        // right edit panel layer (z=72) so it never covers the edit panel.
        ReviewTranslateOverlay {
            id: reviewTranslateOverlay
            anchors.fill: parent
            canvasItem: canvasView
            panelItem: rightPanel
        }

        // Pipeline run scrim/progress card over the shell content below the
        // title bar; title-bar close/minimize stay clickable while running.
        RunProgressOverlay {
            anchors.fill: contentRoot
            anchors.topMargin: titleBar.height
            z: 80
        }

        // Transient status/error toasts (redetect/Photoshop prompts etc.).
        ToastHost {
            id: statusToastHost
            anchors.fill: parent
            z: 75
        }

        Connections {
            target: MainWindow
            function onStatusChanged() {
                var message = String(MainWindow.statusMessage || "")
                if (message.length > 0)
                    statusToastHost.show(message, window.statusToneFor(message), "", 5000)
            }
        }

        // ── frameless edge resize handles ────────────────────
        MouseArea {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            height: window.edgeResizeThickness
            z: 100
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeVerCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.TopEdge)
            }
        }
        MouseArea {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: window.edgeResizeThickness
            z: 100
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeVerCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.BottomEdge)
            }
        }
        MouseArea {
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: window.edgeResizeThickness
            z: 100
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeHorCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.LeftEdge)
            }
        }
        MouseArea {
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: window.edgeResizeThickness
            z: 100
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeHorCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.RightEdge)
            }
        }
        MouseArea {
            anchors.left: parent.left
            anchors.top: parent.top
            width: window.edgeResizeThickness
            height: window.edgeResizeThickness
            z: 101
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeFDiagCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.LeftEdge | Qt.TopEdge)
            }
        }
        MouseArea {
            anchors.right: parent.right
            anchors.top: parent.top
            width: window.edgeResizeThickness
            height: window.edgeResizeThickness
            z: 101
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeBDiagCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.RightEdge | Qt.TopEdge)
            }
        }
        MouseArea {
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            width: window.edgeResizeThickness
            height: window.edgeResizeThickness
            z: 101
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeBDiagCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.LeftEdge | Qt.BottomEdge)
            }
        }
        MouseArea {
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            width: window.edgeResizeThickness
            height: window.edgeResizeThickness
            z: 101
            enabled: window.visibility !== Window.Maximized
            cursorShape: Qt.SizeFDiagCursor
            onPressed: function(mouse) {
                if (mouse.button === Qt.LeftButton)
                    window.startSystemResize(Qt.RightEdge | Qt.BottomEdge)
            }
        }
    }

    // ── shortcuts mirroring the legacy defaults used by the POC ──
    // Sequences resolve through MainWindow.shortcutMap (pcfg.shortcuts):
    // edits made in Settings → Shortcuts apply live without a restart.
    // Disabled while the pipeline runs: QShortcut/QML Shortcut bypasses mouse
    // scrims, and legacy PipelineTasks disables shortcuts during a run too.
    function previousPage() {
        if (MainWindow.pageCount <= 1)
            return
        if (MainWindow.currentPageIndex > 0)
            MainWindow.selectPage(MainWindow.currentPageIndex - 1)
        else
            MainWindow.selectPage(MainWindow.pageCount - 1)
    }

    function nextPage() {
        if (MainWindow.pageCount <= 1)
            return
        if (MainWindow.currentPageIndex + 1 < MainWindow.pageCount)
            MainWindow.selectPage(MainWindow.currentPageIndex + 1)
        else
            MainWindow.selectPage(0)
    }

    function navigatePrev(altKey) {
        if (MainWindow.switchBlockFromPanelEditor(-1))
            return
        if (!altKey && MainWindow.inlineEditing)
            return
        window.previousPage()
    }

    function navigateNext(altKey) {
        if (MainWindow.switchBlockFromPanelEditor(1))
            return
        if (!altKey && MainWindow.inlineEditing)
            return
        window.nextPage()
    }

    Shortcut {
        sequences: window.shortcutMap["undo"] || []
        enabled: MainWindow.canUndo && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.triggerAction("undo")
    }
    Shortcut {
        sequences: window.shortcutMap["redo"] || []
        enabled: MainWindow.canRedo && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.triggerAction("redo")
    }
    Shortcut {
        sequences: window.shortcutMap["zoom_in"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.requestZoomIn()
    }
    Shortcut {
        sequences: window.shortcutMap["zoom_out"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.requestZoomOut()
    }
    Shortcut {
        sequences: window.shortcutMap["prev_page"] || []
        enabled: (MainWindow.pageCount > 1 || MainWindow.textEditMode)
                 && !Pipeline.isRunning && !window.editingText
        onActivated: window.navigatePrev(false)
    }
    Shortcut {
        sequences: window.shortcutMap["next_page"] || []
        enabled: (MainWindow.pageCount > 1 || MainWindow.textEditMode)
                 && !Pipeline.isRunning && !window.editingText
        onActivated: window.navigateNext(false)
    }
    Shortcut {
        sequences: window.shortcutMap["prev_page_alt"] || []
        enabled: !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: window.navigatePrev(true)
    }
    Shortcut {
        sequences: window.shortcutMap["next_page_alt"] || []
        enabled: !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: window.navigateNext(true)
    }
    Shortcut {
        sequences: window.shortcutMap["textedit_mode"] || []
        enabled: !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setTextEditMode(!MainWindow.textEditMode)
    }
    Shortcut {
        sequences: window.shortcutMap["drawboard_mode"] || []
        enabled: !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setPaintMode(!MainWindow.paintMode)
    }
    Shortcut {
        sequences: window.shortcutMap["textblock_mode"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setTextBlockMode(!MainWindow.textBlockMode)
    }
    Shortcut {
        sequences: window.shortcutMap["delete_blks"] || []
        enabled: !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: {
            if (MainWindow.paintMode && MainWindow.drawingTool === "rect")
                MainWindow.cancelStagedRect()
            else
                MainWindow.deleteSelectedBlocks(1)
        }
    }
    Shortcut {
        sequences: window.shortcutMap["delete_blks_alt"] || []
        enabled: !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: {
            if (MainWindow.paintMode && MainWindow.drawingTool === "rect")
                MainWindow.cancelStagedRect()
            else if (MainWindow.textEditMode)
                MainWindow.deleteSelectedBlocks(0)
        }
    }
    Shortcut {
        sequence: "Ctrl+Shift+D"
        enabled: MainWindow.textEditMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.deleteSelectedBlocks(1)
    }
    Shortcut {
        sequences: window.shortcutMap["select_all"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.selectAllBlocks()
    }
    Shortcut {
        sequences: window.shortcutMap["strike"] || []
        enabled: MainWindow.rightPanelIndex !== 0 && MainWindow.selectedBlockCount > 0
                 && !Pipeline.isRunning
        onActivated: MainWindow.setSelectedStrikeout(!MainWindow.selectedStrikeout)
    }
    Shortcut {
        sequences: window.shortcutMap["italic"] || []
        enabled: MainWindow.rightPanelIndex !== 0 && MainWindow.selectedBlockCount > 0
                 && !Pipeline.isRunning
        onActivated: MainWindow.setSelectedItalic(!MainWindow.selectedItalic)
    }
    Shortcut {
        sequences: window.shortcutMap["underline"] || []
        enabled: MainWindow.rightPanelIndex !== 0 && MainWindow.selectedBlockCount > 0
                 && !Pipeline.isRunning
        onActivated: MainWindow.setSelectedUnderline(!MainWindow.selectedUnderline)
    }
    Shortcut {
        sequences: window.shortcutMap["merge_blks"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.mergeSelectedBlocks()
    }
    Shortcut {
        sequences: window.shortcutMap["move_up"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.moveSelectedBlocks("up")
    }
    Shortcut {
        sequences: window.shortcutMap["move_down"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.moveSelectedBlocks("down")
    }
    Shortcut {
        sequences: window.shortcutMap["move_top"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.moveSelectedBlocks("top")
    }
    Shortcut {
        sequences: window.shortcutMap["move_bottom"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.moveSelectedBlocks("bottom")
    }
    Shortcut {
        sequences: window.shortcutMap["page_search"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.triggerAction("page_search")
    }
    Shortcut {
        sequences: window.shortcutMap["global_search"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.triggerAction("global_search")
    }
    Shortcut {
        sequences: window.shortcutMap["space_inpaint"] || []
        enabled: MainWindow.paintMode && MainWindow.drawingTool === "rect"
                 && !Pipeline.isRunning && !window.editingText
        onActivated: MainWindow.inpaintCurrentMask()
    }
    Shortcut {
        sequences: window.shortcutMap["hand_tool"] || []
        enabled: MainWindow.paintMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setDrawingTool("hand")
    }
    Shortcut {
        sequences: window.shortcutMap["rect_tool"] || []
        enabled: MainWindow.paintMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setDrawingTool("rect")
    }
    Shortcut {
        sequences: window.shortcutMap["inpaint_tool"] || []
        enabled: MainWindow.paintMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setDrawingTool("inpaint")
    }
    Shortcut {
        sequences: window.shortcutMap["ai_tool"] || []
        enabled: MainWindow.paintMode && !Pipeline.isRunning && !window.editingText
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setDrawingTool("ai")
    }
    Shortcut {
        sequences: window.shortcutMap["quick_symbol"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setSoftKeyboardEnabled(!MainWindow.softKeyboardEnabled)
    }
    Shortcut {
        sequences: window.shortcutMap["toggle_original_opacity"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.toggleOriginalOpacity()
    }
    Shortcut {
        sequences: window.shortcutMap["path_reorder"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.triggerAction("path_reorder")
    }
    Shortcut {
        sequence: "Esc"
        enabled: MainWindow.sentenceTranslateVisible || MainWindow.pageTranslateVisible
        onActivated: window.closeReviewOverlay()
    }

    // QML-only convenience (legacy exposes fit-to-window via the pie menu).
    Shortcut {
        sequence: "Ctrl+0"
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.requestFitToWindow()
    }

    Shortcut {
        sequence: "Ctrl+K"
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: window.openCommandPalette()
    }

    CommandPalette {
        id: commandPalette
        onCommandActivated: function(id) { window.runPaletteCommand(id) }
    }

    DropArea {
        id: windowDropArea
        anchors.fill: parent
        z: 200
        onEntered: function(drag) {
            if (drag.hasUrls)
                drag.accepted = true
        }
        onDropped: function(drop) {
            if (!drop.hasUrls)
                return
            if (MainWindow.openDroppedUrls(drop.urls))
                drop.accept()
        }
    }

}
