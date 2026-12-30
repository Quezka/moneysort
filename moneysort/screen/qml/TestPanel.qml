import QtQuick
import "."

// Test a coin: the photo that was sent (before that, what to do), the answer below it, the buttons beside it.
Item {
    id: panel
    readonly property var v: ui.view
    readonly property var r: v.test
    readonly property int photo: Look.p(372)
    readonly property int keys: Look.margin + photo + Look.p(20)
    Heading { text: v.title }
    Rectangle {
        x: Look.margin; y: Look.p(80); width: panel.photo; height: width
        visible: r.shown
        color: "#161616"
        Image {
            objectName: "coinPhoto"
            anchors.fill: parent
            visible: r.photo > 0
            source: r.photo > 0 ? "image://coin/" + r.photo : ""
            cache: false
            smooth: true
        }
    }
    Steps {
        x: Look.margin; y: Look.p(80); width: panel.photo
        visible: !r.shown
        lines: [v.words.test1, v.words.test2, v.words.test3]
    }
    Column {
        x: panel.keys; y: Look.p(80); width: parent.width - x - Look.margin
        spacing: Look.gap
        Key { width: parent.width; height: Look.p(90); text: r.shown ? v.words.testAgain : v.words.test; on: r.can; onClicked: ui.send("test_coin") }
        Key { width: parent.width; height: Look.p(90); text: v.words.approach; on: r.canApproach; onClicked: ui.send("approach") }
        Label { objectName: "approachNote"; width: parent.width; height: Look.p(82); text: r.approachNote; font.pixelSize: Look.f(24); font.bold: true; wrapMode: Text.Wrap }
        Key { width: parent.width; height: Look.p(80); text: v.words.back; onClicked: ui.back() }
    }
    Column {
        x: Look.margin; y: Look.p(460); width: parent.width - 2 * x
        Label { objectName: "answer"; width: parent.width; text: r.answer; font.pixelSize: r.long ? Look.title : Look.f(54); font.bold: true; wrapMode: Text.Wrap }
        Label { objectName: "light"; visible: text !== ""; width: parent.width; text: r.light; font.pixelSize: Look.title; color: Look.fault; font.bold: true }
    }
}
