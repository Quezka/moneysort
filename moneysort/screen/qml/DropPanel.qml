import QtQuick
import "."

Item {
    readonly property var v: ui.view
    readonly property bool can: v.free && v.homed
    Heading { text: v.title }
    Column {
        x: Look.margin; y: Look.p(80)
        width: parent.width - 2 * x
        spacing: Look.p(22)
        Label { width: parent.width; text: v.words.dropAll; wrapMode: Text.Wrap; color: Look.quiet; font.pixelSize: Look.f(25) }
        Label { objectName: "dropState"; width: parent.width; text: v.dropTaught ? v.words.dropYes : v.words.dropNo; wrapMode: Text.Wrap; font.bold: true }
        Steps { width: parent.width; lines: [v.words.drop1, v.words.drop2] }
    }
    Column {
        x: Look.margin; width: parent.width - 2 * x
        anchors { bottom: parent.bottom; bottomMargin: Look.p(24) }
        spacing: Look.gap
        Key { width: parent.width; height: Look.p(80); text: v.words.goDrop; on: can; onClicked: ui.send("go_drop") }
        Key { width: parent.width; height: Look.p(80); text: v.words.saveDrop; on: can; onClicked: ui.send("save_drop") }
    }
}
