import QtQuick
import "."

Item {
    id: panel
    readonly property int m: Look.margin
    readonly property int g: Look.gap
    readonly property int inner: width - 2 * m
    readonly property int third: Math.floor((inner - 2 * g) / 3)
    readonly property int half: Math.floor((inner - g) / 2)
    readonly property int h: Look.p(98)
    readonly property bool tool: ui.view.free && ui.view.homed
    readonly property var w: ui.view.words

    Heading { text: ui.view.title }
    Repeater {
        model: ["fine", "fast"]
        Key {
            required property string modelData
            required property int index
            objectName: "speed-" + modelData
            width: Look.p(170); height: Look.p(62)
            x: panel.width - m - (2 - index) * width - (1 - index) * g; y: Look.p(12)
            text: w[modelData]; chosen: ui.view.speed === modelData; on: ui.view.free
            onClicked: ui.setSpeed(modelData)
        }
    }
    HoldKey { x: m + third + g; y: Look.p(84); width: third; height: h; sign: "up"; text: w.out; axis: "out"; way: 1; on: tool }
    HoldKey { x: m; y: Look.p(190); width: third; height: h; sign: "left"; text: w.left; axis: "side"; way: 1; on: tool }
    HoldKey { x: m + third + g; y: Look.p(190); width: third; height: h; sign: "down"; text: w.in; axis: "out"; way: -1; on: tool }
    HoldKey { x: m + 2 * (third + g); y: Look.p(190); width: third; height: h; sign: "right"; text: w.right; axis: "side"; way: -1; on: tool }
    HoldKey { x: m; y: Look.p(304); width: half; height: h; sign: "up"; text: w.up; axis: "up"; way: 1; on: tool }
    HoldKey { x: m + half + g; y: Look.p(304); width: half; height: h; sign: "down"; text: w.down; axis: "up"; way: -1; on: tool }
    Repeater {
        model: [{ name: w.base, axis: "base", joint: "z" }, { name: w.shoulder, axis: "shoulder", joint: "y" },
                { name: w.elbow, axis: "elbow", joint: "x" }]
        Item {
            id: row
            required property var modelData
            required property int index
            x: m; y: Look.p(418 + 78 * index); width: inner; height: Look.p(68)
            readonly property int k: Look.p(150)
            Column {
                anchors.verticalCenter: parent.verticalCenter
                Label { text: row.modelData.name; font.pixelSize: Look.small; color: Look.quiet }
                Label { objectName: "angle"; text: ui.view.joints[row.modelData.joint]; font.bold: true; font.pixelSize: Look.f(25) }
            }
            HoldKey { x: inner - 2 * row.k - g; width: row.k; height: parent.height; sign: "minus"; axis: row.modelData.axis; way: -1; on: ui.view.free }
            HoldKey { x: inner - row.k; width: row.k; height: parent.height; sign: "plus"; axis: row.modelData.axis; way: 1; on: ui.view.free }
        }
    }
}
