import QtQuick
import "."

// Left: how the machine is. Right: what can be done to it.
Item {
    id: page
    property int column: 400
    readonly property var v: ui.view
    Heading { text: v.title }
    Column {
        x: Look.margin; y: Look.p(84)
        width: parent.width - page.column - 2 * x
        Repeater {
            model: v.facts.length
            Item {
                id: fact
                required property int index
                readonly property var f: v.facts[index] || ({ name: "", value: "" })
                width: parent.width
                height: Math.max(Look.p(64), value.height + Look.p(24))
                Label { anchors.verticalCenter: parent.verticalCenter; text: fact.f.name; color: Look.quiet }
                Label {
                    id: value
                    objectName: "fact"
                    x: Look.p(260); width: parent.width - x
                    anchors.verticalCenter: parent.verticalCenter
                    text: fact.f.value; font.bold: true; wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
                }
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: Math.max(1, Look.p(1)); color: Look.key }
            }
        }
        Label { visible: !v.idle; height: Look.p(64); text: v.hint; font.bold: true }
    }
    Column {
        x: parent.width - page.column + Look.margin
        y: Look.p(24)
        width: page.column - 2 * Look.margin
        spacing: Look.p(12)
        readonly property int h: Look.p(77)
        Key { width: parent.width; height: parent.h; text: v.words.home; on: v.free; onClicked: ui.send("home") }
        Key { width: parent.width; height: parent.h; text: v.words.goLook; on: v.free && v.homed; onClicked: ui.send("go_look") }
        Key { width: parent.width; height: parent.h; text: v.words.pumpTest; on: v.free && v.pump; onClicked: ui.send("pump", { on: true }) }
        Key { width: parent.width; height: parent.h; text: v.words.newCount; on: v.idle; onClicked: ui.ask("new_count") }
        Key { width: parent.width; height: parent.h; text: v.words.language; on: v.started; onClicked: ui.language() }
        Key { width: parent.width; height: parent.h; text: v.words.restart; on: v.idle; onClicked: ui.ask("reboot") }
        Key { width: parent.width; height: parent.h; text: v.words.powerOff; on: v.idle; onClicked: ui.ask("poweroff") }
    }
}
