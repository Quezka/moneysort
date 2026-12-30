import QtQuick
import "."

Rectangle {
    id: cam
    color: "#161616"
    clip: true
    readonly property real k: seen ? Math.min(width / ui.pictureWidth, height / ui.pictureHeight) : 1
    readonly property bool seen: ui.pictureWidth > 0

    Image {
        id: img
        objectName: "camera"
        visible: cam.seen
        anchors.centerIn: parent
        width: ui.pictureWidth * cam.k
        height: ui.pictureHeight * cam.k
        source: cam.seen ? "image://camera/" + ui.picture : ""
        cache: false
        smooth: true
    }
    Label {
        objectName: "empty"
        visible: !cam.seen
        anchors.centerIn: parent
        text: ui.view.empty
        font.pixelSize: Look.title
        color: Look.quiet
    }

    // The coin being worked on: a fine white ring with a dark edge, and its name once it is known.
    Item {
        id: mark
        objectName: "ring"
        readonly property var ring: ui.view.ring
        readonly property real r: ring ? ring[2] * cam.k + Look.p(7) : 0
        visible: cam.seen && !!ring
        x: img.x + (ring ? ring[0] * cam.k : 0)
        y: img.y + (ring ? ring[1] * cam.k : 0)
        Repeater {
            model: [{ grow: 1.5, w: 5, c: "#000000" }, { grow: 0, w: 2, c: "#ffffff" }]
            Rectangle {
                required property var modelData
                readonly property real half: mark.r + modelData.grow * Look.u
                x: -half; y: -half
                width: 2 * half; height: width
                radius: half
                color: "transparent"
                antialiasing: true
                border.width: Math.max(1, modelData.w * Look.u)
                border.color: modelData.c
            }
        }
    }
    Tag {
        objectName: "coinName"
        big: true
        text: ui.view.coin
        readonly property bool beside: mark.visible
        readonly property bool rightSide: mark.x + mark.r + Look.p(14) + width < cam.width
        x: !beside ? Look.p(20) : rightSide ? mark.x + mark.r + Look.p(14) : mark.x - mark.r - Look.p(14) - width
        y: beside ? Math.max(0, Math.min(cam.height - height, mark.y - height / 2)) : cam.height - height - Look.p(20)
    }
}
