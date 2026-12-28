import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import Ballons.Pipeline 1.0
import Ballons.Prototype 1.0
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
    // Legacy MainWindow.PAGE_LIST_WIDTH / SEARCH_WIDTH and right panel 360px;
    // local constants until Theme gains panel tokens.
    readonly property int pageListWidth: Theme.space10 * 6 + Theme.space2
    readonly property int searchPanelWidth: Theme.space10 * 7 + Theme.space5
    readonly property int rightPanelWidth: Theme.space10 * 9
    readonly property var shortcutMap: MainWindow.shortcutMap
    property real pageListAnimatedWidth: MainWindow.pageListVisible ? pageListWidth : 0
    property real searchPanelAnimatedWidth: MainWindow.searchPanelVisible ? searchPanelWidth : 0

    Behavior on pageListAnimatedWidth {
        enabled: Theme.animationEnabled
        NumberAnimation { duration: 350; easing.type: Easing.InOutExpo }
    }
    Behavior on searchPanelAnimatedWidth {
        enabled: Theme.animationEnabled
        NumberAnimation { duration: 350; easing.type: Easing.InOutExpo }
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

    // ── typing section popups (prototype right panel) ──────
    property var openSections: []
    property var popupKeys: []
    property var sectionMetrics: ({})
    property real sectionPopupOffsetX: 0
    property real sectionPopupOffsetY: 0
    readonly property bool anyPopupOpen: (rightPanel ? rightPanel.fixedControlsPopupOpen : false)
        || window.popupKeys.length > 0
    readonly property bool editingText: {
        var item = window.activeFocusItem
        if (!item)
            return false
        var name = String(item.objectName || "")
        if (name.indexOf("translationEditor_") === 0)
            return true
        if (item.cursorPosition !== undefined)
            return true
        if (item.editable === true)
            return true
        return false
    }
    readonly property bool inlineSectionEditing: {
        var item = window.activeFocusItem
        if (!item)
            return false
        if (item.cursorPosition === undefined && item.editable !== true)
            return false
        while (item) {
            if (String(item.objectName || "").indexOf("sectionPopupContent_") === 0)
                return true
            item = item.parent ? item.parent : null
        }
        return false
    }

    function sectionTitle(key) {
        if (key === "style")
            return qsTranslate("FontFormatPanel", "Global Font Format")
        if (key === "advanced")
            return qsTranslate("FontFormatPanel", "Advanced Text Format")
        if (key === "effects")
            return qsTranslate("FontFormatPanel", "Text Effect")
        if (key === "transform")
            return qsTranslate("FontFormatPanel", "Text Transform")
        if (key === "bubble")
            return qsTranslate("FontFormatPanel", "Bubble")
        if (key === "emphasis")
            return qsTranslate("FontFormatPanel", "Emphasis Marks")
        if (key === "history")
            return qsTranslate("FontFormatPanel", "History")
        if (key === "symbol")
            return qsTranslate("FontFormatPanel", "Soft Keyboard")
        if (key === "convert")
            return qsTranslate("FontFormatPanel", "Auto Symbol Conversion")
        return ""
    }

    function sectionIconSource(key) {
        if (key === "advanced")
            return "../shell/assets/rail_annotation.svg"
        if (key === "emphasis")
            return "../shell/assets/rail_emphasis.svg"
        if (key === "effects")
            return "../shell/assets/rail_effects.svg"
        if (key === "transform")
            return "../shell/assets/rail_transform.svg"
        if (key === "bubble")
            return "../shell/assets/rail_bubble.svg"
        if (key === "history")
            return "../shell/assets/rail_history.svg"
        if (key === "symbol")
            return "../shell/assets/rail_symbol.svg"
        if (key === "convert")
            return "../shell/assets/rail_convert.svg"
        return ""
    }

    function isSectionOpen(key) {
        return window.openSections.indexOf(key) >= 0
    }

    function toggleSection(key) {
        if (window.isSectionOpen(key))
            window.closeSection(key)
        else
            window.openSection(key)
    }

    function openSection(key) {
        if (!key || key === "style" || window.isSectionOpen(key))
            return
        for (var i = 0; i < sectionPopupModel.count; ++i) {
            var row = sectionPopupModel.get(i)
            if (row.sectionKey !== key)
                continue
            if (i !== sectionPopupModel.count - 1)
                sectionPopupModel.move(i, sectionPopupModel.count - 1)
            sectionPopupModel.setProperty(sectionPopupModel.count - 1, "closing", false)
            window.syncPopupKeys()
            window.openSections = window.openSections.concat([key])
            return
        }
        sectionPopupModel.append({ "sectionKey": key, "closing": false })
        window.syncPopupKeys()
        window.openSections = window.openSections.concat([key])
    }

    function closeSection(key) {
        var index = window.openSections.indexOf(key)
        if (index < 0)
            return
        var next = window.openSections.slice()
        next.splice(index, 1)
        window.openSections = next
        for (var i = 0; i < sectionPopupModel.count; ++i) {
            var row = sectionPopupModel.get(i)
            if (row.sectionKey === key && !row.closing) {
                sectionPopupModel.setProperty(i, "closing", true)
                break
            }
        }
    }

    function closeLastSection() {
        if (window.openSections.length === 0)
            return
        window.closeSection(window.openSections[window.openSections.length - 1])
    }

    function removeClosedSection(key) {
        for (var i = 0; i < sectionPopupModel.count; ++i) {
            var row = sectionPopupModel.get(i)
            if (row.sectionKey === key && row.closing) {
                sectionPopupModel.remove(i)
                window.syncPopupKeys()
                return
            }
        }
    }

    function syncPopupKeys() {
        var keys = []
        for (var i = 0; i < sectionPopupModel.count; ++i)
            keys.push(sectionPopupModel.get(i).sectionKey)
        window.popupKeys = keys
    }

    function reportSectionMetrics(key, naturalWidth, naturalHeight) {
        var width = Math.max(0, Math.round(naturalWidth))
        var height = Math.max(0, Math.round(naturalHeight))
        var current = window.sectionMetrics[key]
        if (current && current.width === width && current.height === height)
            return
        var next = {}
        for (var existing in window.sectionMetrics) {
            if (existing !== key)
                next[existing] = window.sectionMetrics[existing]
        }
        next[key] = { "width": width, "height": height }
        window.sectionMetrics = next
    }

    function setSectionPopupOffset(x, y) {
        window.sectionPopupOffsetX = Number(x) || 0
        window.sectionPopupOffsetY = Number(y) || 0
    }

    function handleEscape() {
        if (MainWindow.colorSampleMode) {
            MainWindow.cancelColorSample()
            return
        }
        if (Prototype.isAdjusting) {
            Prototype.cancelAdjust()
            return
        }
        if (window.openSections.length > 0) {
            window.closeLastSection()
            return
        }
    }

    function applyPresetByKey(digit) {
        var index = digit === 0 ? 9 : digit - 1
        var presets = MainWindow.stylePresets
        if (index >= 0 && index < presets.length)
            MainWindow.activateStylePreset(presets[index].index)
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
                // Page clicks stay enabled during repair so selectPage() reports
                // "cancel the repair first" instead of failing silently.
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
                    enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                             && !MainWindow.inpaintConfirmPending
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

                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true

                        CanvasView {
                            anchors.fill: parent
                        }

                        // Section popups overlay only the canvas cell.  The
                        // right text-edit panel is a later sibling column, so
                        // it can never be covered and always stays on top.
                        TypingSectionOverlay {
                            id: sectionOverlay
                            objectName: "sectionPopupLayer"
                            anchors.fill: parent
                            z: 10
                            hostWindow: window
                            popupModel: sectionPopupModel
                            anchorItem: rightPanel ? rightPanel.formatGroupItem : null
                            listOps: rightPanel ? rightPanel.textListPanel : null
                            visible: MainWindow.rightPanelVisible
                                     && MainWindow.rightPanelIndex !== 0
                                     && window.popupKeys.length > 0
                        }
                    }

                    Item {
                        Layout.preferredWidth: MainWindow.rightPanelVisible ? window.rightPanelWidth : 0
                        Layout.fillHeight: true
                        clip: true
                        RightPanel {
                            id: rightPanel
                            anchors.fill: parent
                            visible: MainWindow.rightPanelVisible
                            hostWindow: window
                        }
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

        // Pipeline run scrim/progress card over the shell content below the
        // title bar; title-bar close/minimize stay clickable while running.
        RunProgressOverlay {
            anchors.fill: contentRoot
            anchors.topMargin: titleBar.height
            z: 80
        }

        // Runtime quick-menu overlay (legacy ui/pie_menu.py).
        PieMenuOverlay {
            anchors.fill: parent
            z: 95
        }

        // Transient status/error banner (redetect/Photoshop prompts etc.).
        Rectangle {
            id: statusToast
            objectName: "statusToast"
            property bool active: false
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: Theme.space8 + Theme.space2
            width: Math.min(statusToastText.implicitWidth + 2 * Theme.space3, parent.width - 2 * Theme.space4)
            height: statusToastText.implicitHeight + 2 * Theme.space1
            radius: Theme.radiusMd
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            opacity: 0.96
            visible: active && MainWindow.statusMessage.length > 0
            z: 90

            Text {
                id: statusToastText
                anchors.centerIn: parent
                width: Math.min(implicitWidth, statusToast.width - 2 * Theme.space3)
                text: MainWindow.statusMessage
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textPrimary
                elide: Text.ElideRight
                wrapMode: Text.NoWrap
                horizontalAlignment: Text.AlignHCenter
            }

            Timer {
                id: statusToastTimer
                interval: 5000
                repeat: false
                onTriggered: statusToast.active = false
            }

            Connections {
                target: MainWindow
                function onStatusChanged() {
                    statusToast.active = MainWindow.statusMessage.length > 0
                    if (statusToast.active)
                        statusToastTimer.restart()
                }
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
        enabled: MainWindow.canUndo && !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.triggerAction("undo")
    }
    Shortcut {
        sequences: window.shortcutMap["redo"] || []
        enabled: MainWindow.canRedo && !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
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
                 && !Pipeline.isRunning && !MainWindow.inlineEditing
        onActivated: window.navigatePrev(false)
    }
    Shortcut {
        sequences: window.shortcutMap["next_page"] || []
        enabled: (MainWindow.pageCount > 1 || MainWindow.textEditMode)
                 && !Pipeline.isRunning && !MainWindow.inlineEditing
        onActivated: window.navigateNext(false)
    }
    Shortcut {
        sequences: window.shortcutMap["prev_page_alt"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: window.navigatePrev(true)
    }
    Shortcut {
        sequences: window.shortcutMap["next_page_alt"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: window.navigateNext(true)
    }
    Shortcut {
        sequences: window.shortcutMap["textedit_mode"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setTextEditMode(!MainWindow.textEditMode)
    }
    Shortcut {
        sequences: window.shortcutMap["drawboard_mode"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setPaintMode(!MainWindow.paintMode)
    }
    Shortcut {
        sequences: window.shortcutMap["textblock_mode"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setTextBlockMode(!MainWindow.textBlockMode)
    }
    Shortcut {
        sequences: window.shortcutMap["delete_blks"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: {
            if (MainWindow.paintMode && MainWindow.drawingTool === "rect")
                MainWindow.cancelStagedRect()
            else
                MainWindow.deleteSelectedBlocks(1)
        }
    }
    Shortcut {
        sequences: window.shortcutMap["delete_blks_alt"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: {
            if (MainWindow.paintMode && MainWindow.drawingTool === "rect")
                MainWindow.cancelStagedRect()
            else if (MainWindow.textEditMode)
                MainWindow.deleteSelectedBlocks(0)
        }
    }
    Shortcut {
        sequence: "Ctrl+Shift+D"
        enabled: MainWindow.textEditMode && !Pipeline.isRunning
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.deleteSelectedBlocks(1)
    }
    Shortcut {
        sequences: window.shortcutMap["select_all"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning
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
        enabled: MainWindow.textEditMode && !Pipeline.isRunning
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.mergeSelectedBlocks()
    }
    Shortcut {
        sequences: window.shortcutMap["move_up"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.moveSelectedBlocks("up")
    }
    Shortcut {
        sequences: window.shortcutMap["move_down"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.moveSelectedBlocks("down")
    }
    Shortcut {
        sequences: window.shortcutMap["move_top"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.moveSelectedBlocks("top")
    }
    Shortcut {
        sequences: window.shortcutMap["move_bottom"] || []
        enabled: MainWindow.textEditMode && !Pipeline.isRunning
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
        sequences: window.shortcutMap["escape"] || []
        enabled: (MainWindow.alignModeActive || MainWindow.colorSampleMode
                  || Prototype.isAdjusting
                  || (window.openSections.length > 0
                      && !(rightPanel ? rightPanel.fixedControlsPopupOpen : false)
                      && !window.inlineSectionEditing))
                 && !Pipeline.isRunning
        onActivated: {
            if (MainWindow.alignModeActive)
                MainWindow.requestAlignCancel()
            else if (MainWindow.colorSampleMode)
                MainWindow.cancelColorSample()
            else
                window.handleEscape()
        }
    }
    Shortcut {
        sequence: "1"
        enabled: MainWindow.rightPanelIndex !== 0 && !window.editingText
                 && !window.anyPopupOpen && !Pipeline.isRunning
        onActivated: window.applyPresetByKey(1)
    }
    Shortcut {
        sequence: "2"
        enabled: MainWindow.rightPanelIndex !== 0 && !window.editingText
                 && !window.anyPopupOpen && !Pipeline.isRunning
        onActivated: window.applyPresetByKey(2)
    }
    Shortcut {
        sequence: "3"
        enabled: MainWindow.rightPanelIndex !== 0 && !window.editingText
                 && !window.anyPopupOpen && !Pipeline.isRunning
        onActivated: window.applyPresetByKey(3)
    }
    Shortcut {
        sequence: "4"
        enabled: MainWindow.rightPanelIndex !== 0 && !window.editingText
                 && !window.anyPopupOpen && !Pipeline.isRunning
        onActivated: window.applyPresetByKey(4)
    }
    Shortcut {
        sequence: "5"
        enabled: MainWindow.rightPanelIndex !== 0 && !window.editingText
                 && !window.anyPopupOpen && !Pipeline.isRunning
        onActivated: window.applyPresetByKey(5)
    }
    Shortcut {
        sequence: "6"
        enabled: MainWindow.rightPanelIndex !== 0 && !window.editingText
                 && !window.anyPopupOpen && !Pipeline.isRunning
        onActivated: window.applyPresetByKey(6)
    }
    Shortcut {
        sequence: "7"
        enabled: MainWindow.rightPanelIndex !== 0 && !window.editingText
                 && !window.anyPopupOpen && !Pipeline.isRunning
        onActivated: window.applyPresetByKey(7)
    }
    Shortcut {
        sequence: "8"
        enabled: MainWindow.rightPanelIndex !== 0 && !window.editingText
                 && !window.anyPopupOpen && !Pipeline.isRunning
        onActivated: window.applyPresetByKey(8)
    }
    Shortcut {
        sequence: "9"
        enabled: MainWindow.rightPanelIndex !== 0 && !window.editingText
                 && !window.anyPopupOpen && !Pipeline.isRunning
        onActivated: window.applyPresetByKey(9)
    }
    Shortcut {
        sequence: "0"
        enabled: MainWindow.rightPanelIndex !== 0 && !window.editingText
                 && !window.anyPopupOpen && !Pipeline.isRunning
        onActivated: window.applyPresetByKey(0)
    }
    Shortcut {
        sequences: window.shortcutMap["space_inpaint"] || []
        enabled: MainWindow.paintMode && MainWindow.drawingTool === "rect"
                 && !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.inpaintCurrentMask()
    }
    Shortcut {
        sequences: window.shortcutMap["hand_tool"] || []
        enabled: MainWindow.paintMode && !Pipeline.isRunning
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setDrawingTool("hand")
    }
    Shortcut {
        sequences: window.shortcutMap["rect_tool"] || []
        enabled: MainWindow.paintMode && !Pipeline.isRunning
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setDrawingTool("rect")
    }
    Shortcut {
        sequences: window.shortcutMap["inpaint_tool"] || []
        enabled: MainWindow.paintMode && !Pipeline.isRunning
                 && !MainWindow.inpaintBusy && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.setDrawingTool("inpaint")
    }
    Shortcut {
        sequences: window.shortcutMap["ai_tool"] || []
        enabled: MainWindow.paintMode && !Pipeline.isRunning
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
        sequences: window.shortcutMap["advanced_align"] || []
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.triggerAction("whole_book_align")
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
    // QML-only convenience (legacy exposes fit-to-window via the pie menu).
    Shortcut {
        sequence: "Ctrl+0"
        enabled: !Pipeline.isRunning && !MainWindow.inpaintBusy
                 && !MainWindow.inpaintConfirmPending
        onActivated: MainWindow.requestFitToWindow()
    }

    ListModel {
        id: sectionPopupModel
    }

    onPopupKeysChanged: {
        if (window.popupKeys.length === 0) {
            window.sectionPopupOffsetX = 0
            window.sectionPopupOffsetY = 0
        }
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
