import QtQuick
import "."

// A short text over the camera picture.
Rectangle {
    id: tag
    property alias text: label.text
    property bool big: false
    visible: text !== ""
    color: Look.ground
    width: label.implicitWidth + Look.p(28)
    height: label.implicitHeight + Look.p(10)
    Label {
        id: label
        anchors.centerIn: parent
        font.pixelSize: tag.big ? Look.button : Look.f(24)
        font.bold: tag.big
    }
}
