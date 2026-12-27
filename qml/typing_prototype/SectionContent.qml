import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../shell/panels" as Panels
import "."

Item {
    id: root

    property string section: ""
    property int selectionStart: 0
    property int selectionEnd: 0
    property string selectedText: ""
    property var listOps: null

    implicitHeight: contentLoader.height
    implicitWidth: contentLoader.item ? contentLoader.item.implicitWidth : Theme.space10 * 8
    height: implicitHeight
    width: parent ? parent.width : Theme.space10 * 8

    function componentFor(key) {
        if (key === "advanced")
            return advancedComponent
        if (key === "emphasis")
            return emphasisComponent
        if (key === "effects")
            return effectsComponent
        if (key === "transform")
            return transformComponent
        if (key === "bubble")
            return bubbleComponent
        if (key === "history")
            return historyComponent
        if (key === "symbol")
            return symbolComponent
        if (key === "convert")
            return convertComponent
        return null
    }

    Loader {
        id: contentLoader
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: item ? item.implicitHeight : 0
        sourceComponent: root.componentFor(root.section)
    }

    Component {
        id: advancedComponent
        AdvancedSection {
            selectionStart: root.selectionStart
            selectionEnd: root.selectionEnd
            selectedText: root.selectedText
        }
    }

    Component {
        id: emphasisComponent
        EmphasisSection {
            selectionStart: root.selectionStart
            selectionEnd: root.selectionEnd
            selectedText: root.selectedText
        }
    }

    Component {
        id: effectsComponent
        EffectsSection {
            selectionStart: root.selectionStart
            selectionEnd: root.selectionEnd
            selectedText: root.selectedText
        }
    }

    Component {
        id: transformComponent
        TransformSection {}
    }

    Component {
        id: bubbleComponent
        BubbleSection {}
    }

    Component {
        id: historyComponent
        HistorySection {}
    }

    Component {
        id: symbolComponent
        Panels.SymbolPanel {
            targetMode: root.listOps ? root.listOps.lastFocusedTarget : "translation"
            onInsertRequested: function(text, target, mode) {
                if (root.listOps)
                    root.listOps.performInsert(text, target, mode)
            }
            onBackspaceRequested: function(target) {
                if (root.listOps)
                    root.listOps.performBackspace(target)
            }
        }
    }

    Component {
        id: convertComponent
        Panels.ConvertPanel {
            symbolConvertEnabled: root.listOps
                                   ? root.listOps.symbolConvertEnabled : false
            onSymbolConvertRequested: function(enabled) {
                if (root.listOps)
                    root.listOps.symbolConvertEnabled = enabled
            }
        }
    }
}
