import QtQuick
import "."

// Test a coin: the photo that was sent, a touch shows it with its edges in red (before that, what to do), the answer below it, the buttons beside it.
Item {
    id: panel
    readonly property var v: ui.view
    readonly property var r: v.test
    readonly property int photo: Look.p(350)
    readonly property int keys: Look.margin + photo + Look.p(20)
    property int redOf: 0                       // the test whose red picture was asked for: a new one starts plain
    readonly property bool red: r.relief && redOf === r.photo
    Heading { text: v.title }
    Label {
        objectName: "source"
        anchors { right: parent.right; rightMargin: Look.margin }
        y: Look.p(20); height: Look.p(48)
        visible: text !== ""; text: r.source; font.bold: true
    }
    Rectangle {
        x: Look.margin; y: Look.p(80); width: panel.photo; height: width
        visible: r.shown
        color: "#161616"
        Image {
            objectName: "coinPhoto"
            anchors.fill: parent
            visible: r.photo > 0
            source: r.photo > 0 ? (panel.red ? "image://relief/" : "image://coin/") + r.photo : ""
            cache: false
            smooth: true
        }
        Rectangle {
            visible: r.relief
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: tapNote.implicitHeight             // thin: the coin reaches nearly to the edge
            color: "#c0000000"
            Label { id: tapNote; objectName: "tapNote"; anchors.centerIn: parent; text: panel.red ? v.words.tapPhoto : v.words.tapRelief; font.pixelSize: Look.small; font.bold: true }
        }
        Touch {
            objectName: "coinTouch"
            anchors.fill: parent
            enabled: r.relief
            onClicked: panel.redOf = panel.red ? 0 : r.photo
        }
    }
    Steps {
        x: Look.margin; y: Look.p(80); width: panel.photo
        visible: !r.shown
        lines: [v.words.test1, v.words.test2, v.words.test3]
    }
    Column {
        x: panel.keys; y: Look.p(80); width: parent.width - x - Look.margin
        spacing: Look.p(6)
        Key { width: parent.width; height: Look.p(65); text: r.shown ? v.words.testAgain : v.words.test; on: r.can; onClicked: ui.send("test_coin") }
        Key { width: parent.width; height: Look.p(65); text: v.words.photoOnly; on: r.can; onClicked: ui.send("photo_coin") }
        Key { width: parent.width; height: Look.p(65); text: v.words.approach; on: r.canApproach; onClicked: ui.send("approach") }
        Label { objectName: "approachNote"; width: parent.width; height: Look.p(66); text: r.approachNote; font.pixelSize: Look.f(24); font.bold: true; wrapMode: Text.Wrap }
        Key { width: parent.width; height: Look.p(65); text: v.words.back; onClicked: ui.back() }
    }
    Column {
        x: Look.margin; y: Look.p(436); width: parent.width - 2 * x
        Label { objectName: "answer"; width: parent.width; text: r.answer; font.pixelSize: r.long || r.why !== "" ? Look.title : Look.f(54); font.bold: true; wrapMode: Text.Wrap }
        Label { objectName: "why"; visible: text !== ""; width: parent.width; text: r.why; wrapMode: Text.Wrap }
        Label { objectName: "said"; visible: text !== ""; width: parent.width; text: r.said; font.pixelSize: Look.small; color: Look.quiet; wrapMode: Text.Wrap }
        Label { objectName: "blurred"; visible: text !== ""; width: parent.width; text: r.blurred; font.pixelSize: Look.small; color: Look.fault; font.bold: true; wrapMode: Text.Wrap }
        Label { objectName: "light"; visible: text !== ""; width: parent.width; text: r.light; font.pixelSize: r.why !== "" ? Look.small : Look.title; color: Look.fault; font.bold: true }
    }
}
