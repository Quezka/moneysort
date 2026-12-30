import QtQuick
import "."

Item {
    readonly property var v: ui.view
    Heading { text: v.title }
    Column {
        x: Look.margin; y: Look.p(76)
        width: parent.width - 2 * x
        spacing: Look.p(14)
        Label {
            objectName: "calState"; width: parent.width; wrapMode: Text.Wrap; font.bold: true
            text: v.coinSeen ? v.words.seen : v.calibrated ? v.words.calYes : v.words.calNo
        }
        Steps { width: parent.width; lines: [v.words.cal1, v.words.cal2, v.words.cal3, v.words.cal4] }
    }
    Column {
        x: Look.margin; width: parent.width - 2 * x
        anchors { bottom: parent.bottom; bottomMargin: Look.p(24) }
        spacing: Look.gap
        Key { width: parent.width; height: Look.p(72); text: v.words.look; on: v.free && v.homed; onClicked: ui.send("calibrate_look") }
        Key { width: parent.width; height: Look.p(72); text: v.words.touch; on: v.free && v.coinSeen; onClicked: ui.send("calibrate_touch") }
    }
}
