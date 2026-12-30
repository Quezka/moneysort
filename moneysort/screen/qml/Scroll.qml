import QtQuick
import "."

// A long list: drag it, or press the bar below it, which says that there is more.
Item {
    id: root
    default property alias content: holder.data
    property string moreText: ui.view.words.more
    readonly property bool overflows: holder.childrenRect.height > height
    readonly property bool atEnd: list.contentY >= list.contentHeight - list.height - 2
    property alias position: list.contentY

    Flickable {
        id: list
        objectName: "list"
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: more.visible ? more.top : parent.bottom }
        contentWidth: width
        contentHeight: holder.childrenRect.height
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        interactive: root.overflows
        clip: true
        onContentHeightChanged: returnToBounds()
        Item { id: holder; width: list.width; height: childrenRect.height }
    }
    Rectangle {                                 // where in the list we are
        visible: root.overflows
        x: parent.width - Look.p(14)
        width: Look.p(6)
        color: "#8a8a8a"
        height: Math.max(Look.p(40), list.height * list.visibleArea.heightRatio)
        y: (list.height - height) * (list.contentY / Math.max(1, list.contentHeight - list.height))
    }
    Key {
        id: more
        objectName: "more"
        visible: root.overflows
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: Look.p(64)
        size: Look.f(24)
        beside: true
        sign: root.atEnd ? "up" : "down"
        text: root.atEnd ? ui.view.words.top : root.moreText
        onClicked: list.contentY = root.atEnd ? 0
                 : Math.min(list.contentHeight - list.height, list.contentY + list.height * 0.8)
    }
}
