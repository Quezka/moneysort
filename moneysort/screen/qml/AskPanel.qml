import QtQuick
import "."

// A question over everything except the bar with STOP.
Rectangle {
    id: ask
    color: Look.ground
    readonly property var q: ui.view.ask || ({ question: "", text: "", yes: "" })
    MultiPointTouchArea { anchors.fill: parent }        // nothing behind it can be touched
    Column {
        anchors.centerIn: parent
        width: Look.p(840)
        spacing: Look.p(16)
        Label { objectName: "question"; width: parent.width; text: ask.q.question; font.pixelSize: Look.f(48); font.bold: true; wrapMode: Text.Wrap }
        Label { width: parent.width; text: ask.q.text; font.pixelSize: Look.f(30); color: Look.quiet; wrapMode: Text.Wrap }
        Item { width: 1; height: Look.p(30) }
        Row {
            spacing: Look.p(24)
            Key { objectName: "no"; width: Look.p(408); height: Look.p(120); size: Look.f(32); text: ui.view.words.cancel; onClicked: ui.answer(false) }
            Key { objectName: "yes"; width: Look.p(408); height: Look.p(120); size: Look.f(32); bright: true; text: ask.q.yes; onClicked: ui.answer(true) }
        }
    }
}
