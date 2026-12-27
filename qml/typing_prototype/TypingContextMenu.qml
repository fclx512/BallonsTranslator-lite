import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../shell/components"

ShellMenu {
    id: root

    objectName: "canvasContextMenu"
    property var hostWindow: null
    property var dynamicItems: []
    property var dynamicMenus: []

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
            needSelection: true
        }
        case "ocr": return {
            objectName: "canvasCtx_ocr",
            text: qsTranslate("Canvas", "OCR"),
            needSelection: true
        }
        case "ocr_translate": return {
            objectName: "canvasCtx_ocr_translate",
            text: qsTranslate("Canvas", "OCR and translate"),
            needSelection: true
        }
        case "ocr_translate_inpaint": return {
            objectName: "canvasCtx_ocr_translate_inpaint",
            text: qsTranslate("Canvas", "OCR, translate and inpaint"),
            needSelection: true
        }
        case "inpaint": return {
            objectName: "canvasCtx_inpaint",
            text: qsTranslate("Canvas", "Inpaint only"),
            needSelection: true
        }
        }
        return null
    }

    function destroyDynamicContextMenu() {
        for (var i = 0; i < root.dynamicItems.length; ++i) {
            var item = root.dynamicItems[i]
            if (item) {
                try { root.removeItem(item) } catch (e) {}
                try { item.destroy() } catch (e) {}
            }
        }
        root.dynamicItems = []
        for (var j = 0; j < root.dynamicMenus.length; ++j) {
            var menu = root.dynamicMenus[j]
            if (menu) {
                try { root.removeMenu(menu) } catch (e) {}
                try { menu.destroy() } catch (e) {}
            }
        }
        root.dynamicMenus = []
    }

    function openAt(windowX, windowY) {
        root.destroyDynamicContextMenu()
        var order = MainWindow.contextMenuOrder()
        for (var i = 0; i < order.length; ++i) {
            var id = String(order[i])
            if (id === "---") {
                var sep = separatorComponent.createObject(root.contentItem)
                if (sep) {
                    root.insertItem(root.count, sep)
                    root.dynamicItems.push(sep)
                }
                continue
            }
            if (id === "align") {
                var alignMenu = alignMenuComponent.createObject(root.contentItem)
                if (alignMenu) {
                    root.insertMenu(root.count, alignMenu)
                    root.dynamicMenus.push(alignMenu)
                }
                continue
            }
            if (id === "behavior") {
                var behavior = checkItemComponent.createObject(
                    root.contentItem, {
                        cmdId: id,
                        objectName: "canvasCtx_behavior"
                    }
                )
                if (behavior) {
                    root.insertItem(root.count, behavior)
                    root.dynamicItems.push(behavior)
                }
                continue
            }
            var spec = root.contextMenuSpec(id)
            if (!spec)
                continue
            var item = actionItemComponent.createObject(
                root.contentItem, {
                    cmdId: id,
                    objectName: spec.objectName,
                    text: spec.text,
                    shortcut: spec.shortcut || "",
                    needSelection: Boolean(spec.needSelection),
                    needMulti: Boolean(spec.needMulti)
                }
            )
            if (item) {
                root.insertItem(root.count, item)
                root.dynamicItems.push(item)
            }
        }
        if (root.hostWindow)
            root.popup(root.hostWindow.contentItem, windowX, windowY)
    }

    Component {
        id: actionItemComponent
        ShellMenuItem {
            property string cmdId: ""
            property bool needSelection: false
            property bool needMulti: false
            enabled: (!needSelection || MainWindow.selectedBlockCount > 0)
                     && (!needMulti || MainWindow.selectedBlockCount >= 2)
            onTriggered: MainWindow.runContextMenuCommand(cmdId)
        }
    }

    Component {
        id: checkItemComponent
        ShellMenuItem {
            property string cmdId: "behavior"
            checkable: true
            checked: MainWindow.contextMenuChecked("behavior")
            onTriggered: MainWindow.runContextMenuCommand(cmdId)
        }
    }

    Component {
        id: separatorComponent
        MenuSeparator {
            contentItem: Rectangle {
                implicitHeight: 1
                color: Theme.border
            }
        }
    }

    Component {
        id: alignMenuComponent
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
}
