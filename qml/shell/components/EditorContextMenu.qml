import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import Ballons.Shell 1.0

// Text-editing context menu matching upstream
// ui/text_engine/editing/context_menu.py: Undo/Redo, Cut/Copy/Paste/Delete
// and a Quick Insert submenu sourced from pcfg.quick_insert_characters.
ShellMenu {
    id: root

    objectName: "textEditContextMenu"
    property var targetEditor: null
    property bool hasSelection: false
    property bool hasClipboardText: false
    signal closedWithFocusRestored()

    function refreshQuickInsert() {
        while (quickInsertMenu.count > 0) {
            const old = quickInsertMenu.itemAt(0)
            quickInsertMenu.removeItem(old)
            if (old && typeof old.destroy === "function")
                old.destroy()
        }
        const raw = String(MainWindow.quickSymbolCustomChars || "")
        for (let i = 0; i < raw.length; ++i) {
            const ch = raw.charAt(i)
            const item = quickInsertComponent.createObject(
                quickInsertMenu.contentItem, { "charText": ch }
            )
            if (item)
                quickInsertMenu.insertItem(quickInsertMenu.count, item)
        }
        quickInsertMenu.enabled = quickInsertMenu.count > 0
    }

    function openAt(editor, parentItem, x, y) {
        if (!editor)
            return
        root.targetEditor = editor
        root.hasSelection = String(editor.selectedText || "").length > 0
        root.hasClipboardText = MainWindow.hasClipboardText()
        root.refreshQuickInsert()
        root.popup(parentItem, x, y)
    }

    function focusTarget() {
        if (root.targetEditor && typeof root.targetEditor.forceActiveFocus === "function")
            root.targetEditor.forceActiveFocus()
    }

    onClosed: {
        const editor = root.targetEditor
        if (editor && editor.visible !== false && editor.enabled !== false
                && typeof editor.forceActiveFocus === "function")
            editor.forceActiveFocus()
        root.closedWithFocusRestored()
    }

    function applyQuickInsert(character) {
        const editor = root.targetEditor
        if (!editor || !character)
            return
        root.focusTarget()
        if (String(editor.selectedText || "").length > 0)
            editor.remove(editor.selectionStart, editor.selectionEnd)
        const position = Math.max(0, Math.min(
            String(editor.text || "").length, Number(editor.cursorPosition || 0)
        ))
        editor.insert(position, character)
        editor.cursorPosition = Math.min(
            String(editor.text || "").length, position + character.length
        )
    }

    Component {
        id: quickInsertComponent
        ShellMenuItem {
            property string charText: ""
            text: charText
            onTriggered: root.applyQuickInsert(charText)
        }
    }

    ShellMenuItem {
        objectName: "textEditContextUndo"
        text: qsTranslate("TextEditingContextMenu", "Undo")
        shortcut: "Ctrl+Z"
        enabled: MainWindow.canUndo
        onTriggered: {
            root.focusTarget()
            MainWindow.triggerAction("undo")
        }
    }

    ShellMenuItem {
        objectName: "textEditContextRedo"
        text: qsTranslate("TextEditingContextMenu", "Redo")
        shortcut: "Ctrl+Y"
        enabled: MainWindow.canRedo
        onTriggered: {
            root.focusTarget()
            MainWindow.triggerAction("redo")
        }
    }

    MenuSeparator {
        contentItem: Rectangle {
            implicitHeight: 1
            color: Theme.border
        }
    }

    ShellMenuItem {
        objectName: "textEditContextCut"
        text: qsTranslate("TextEditingContextMenu", "Cut")
        shortcut: "Ctrl+X"
        enabled: root.hasSelection
        onTriggered: {
            root.focusTarget()
            if (root.targetEditor)
                root.targetEditor.cut()
        }
    }

    ShellMenuItem {
        objectName: "textEditContextCopy"
        text: qsTranslate("TextEditingContextMenu", "Copy")
        shortcut: "Ctrl+C"
        enabled: root.hasSelection
        onTriggered: {
            root.focusTarget()
            if (root.targetEditor)
                root.targetEditor.copy()
        }
    }

    ShellMenuItem {
        objectName: "textEditContextPaste"
        text: qsTranslate("TextEditingContextMenu", "Paste")
        shortcut: "Ctrl+V"
        enabled: root.hasClipboardText
        onTriggered: {
            root.focusTarget()
            if (root.targetEditor)
                root.targetEditor.paste()
        }
    }

    ShellMenuItem {
        objectName: "textEditContextDelete"
        text: qsTranslate("TextEditingContextMenu", "Delete")
        enabled: root.hasSelection
        onTriggered: {
            root.focusTarget()
            const editor = root.targetEditor
            if (editor && String(editor.selectedText || "").length > 0)
                editor.remove(editor.selectionStart, editor.selectionEnd)
        }
    }

    MenuSeparator {
        contentItem: Rectangle {
            implicitHeight: 1
            color: Theme.border
        }
    }

    ShellMenu {
        id: quickInsertMenu
        objectName: "textEditContextQuickInsert"
        title: qsTranslate("TextEditingContextMenu", "Quick Insert")
        enabled: false
    }
}
