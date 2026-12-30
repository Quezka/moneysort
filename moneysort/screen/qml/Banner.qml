import QtQuick
import "."

// A message at the top: yellow when something is wrong.
Rectangle {
    id: banner
    objectName: "banner"
    readonly property var b: ui.view.banner || ({ title: "", text: "", bad: false })
    color: b.bad ? Look.fault : Look.ground
    height: Math.max(Look.p(84), words.height + Look.p(32))
    Touch { anchors.fill: parent; onClicked: ui.dismiss() }
    Column {
        id: words
        x: Look.p(24)
        width: parent.width - 2 * x
        anchors.verticalCenter: parent.verticalCenter
        Label { objectName: "bannerTitle"; width: parent.width; text: banner.b.title; color: banner.b.bad ? "#000000" : Look.text; font.pixelSize: banner.b.title.length > 45 ? Look.body : Look.title; font.bold: true; wrapMode: Text.Wrap; maximumLineCount: 5; elide: Text.ElideRight }
        Label { objectName: "bannerText"; width: parent.width; visible: text !== ""; text: banner.b.text; color: banner.b.bad ? "#000000" : Look.quiet; font.pixelSize: Look.button; wrapMode: Text.Wrap }
    }
}
