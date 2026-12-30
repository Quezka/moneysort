import QtQuick
import "."

// Numbered instructions.
Column {
    id: steps
    property var lines: []
    spacing: Look.p(12)
    Repeater {
        model: steps.lines
        Item {
            required property string modelData
            required property int index
            width: steps.width
            height: words.height
            Label { text: parent.index + 1; font.bold: true; font.pixelSize: Look.f(25); anchors.baseline: words.baseline }
            Label { id: words; x: Look.p(32); width: parent.width - x; text: parent.modelData; wrapMode: Text.Wrap; font.pixelSize: Look.f(25); lineHeight: 0.95 }
        }
    }
}
