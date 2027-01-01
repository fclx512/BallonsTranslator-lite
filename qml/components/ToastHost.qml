pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0

// Bottom-center stack of transient toasts (newest at the bottom, max 3).
// Call `show(text, tone, actionText, timeout)` from QML connections.
Item {
    id: root

    objectName: "toastHost"
    property var toasts: []
    property int maxToasts: 3
    property int nextId: 1
    property int bottomInset: Theme.space8 + Theme.space2

    signal actionTriggered(int id)

    function show(text, tone, actionText, timeout) {
        var message = String(text || "")
        if (message.length === 0)
            return
        var list = root.toasts.slice()
        if (list.length > 0 && list[list.length - 1].text === message)
            list.splice(list.length - 1, 1)
        list.push({
            id: root.nextId++,
            text: message,
            tone: String(tone || "neutral"),
            actionText: String(actionText || ""),
            timeout: timeout === undefined ? 4500 : Number(timeout)
        })
        while (list.length > root.maxToasts)
            list.shift()
        root.toasts = list
    }

    function removeToast(id) {
        var list = root.toasts.slice()
        for (var i = 0; i < list.length; ++i) {
            if (list[i].id === id) {
                list.splice(i, 1)
                break
            }
        }
        root.toasts = list
    }

    Column {
        anchors.bottom: parent.bottom
        anchors.bottomMargin: root.bottomInset
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: Theme.space2

        Repeater {
            model: root.toasts

            delegate: AppToast {
                id: toast
                required property var modelData
                text: toast.modelData.text
                tone: toast.modelData.tone
                actionText: toast.modelData.actionText
                timeout: toast.modelData.timeout
                onDismissed: root.removeToast(toast.modelData.id)
                onActionClicked: root.actionTriggered(toast.modelData.id)
            }
        }
    }
}
