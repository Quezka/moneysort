import QtQuick
import "."

// Under the picture of the camera page: what the camera refused, and why something cannot be changed.
Column {
    spacing: Look.p(6)
    Repeater {
        model: ui.view.sensor.notes.length
        Label {
            required property int index
            readonly property var n: ui.view.sensor.notes[index] || ({ text: "", bad: false })
            objectName: "cameraNote"
            width: parent.width; wrapMode: Text.Wrap
            text: n.text; color: n.bad ? Look.fault : Look.quiet; font.bold: n.bad; font.pixelSize: Look.f(24)
        }
    }
}
