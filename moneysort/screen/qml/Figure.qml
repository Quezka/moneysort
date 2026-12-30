import QtQuick
import "."

// A number placed by its decimal mark: x = 0 is where the whole part ends.
Item {
    id: fig
    property string value: ""
    property int size: Look.body
    property int room: 1000                     // for the whole part; a longer number is drawn smaller
    property bool bold: false
    property color ink: Look.text
    readonly property int cut: value.lastIndexOf(ui.view.lang === "it" ? "," : ".")
    readonly property string whole: cut < 0 ? value : value.slice(0, cut)
    readonly property int fitted: Math.min(size, Math.floor(size * room / Math.max(1, probe.advanceWidth)))
    readonly property alias wholeItem: left
    height: left.height

    TextMetrics { id: probe; text: fig.whole; font.pixelSize: fig.size; font.bold: fig.bold; font.features: ({ "tnum": 1 }) }
    Label {
        id: left
        objectName: "figure"
        x: -width
        text: fig.whole
        color: fig.ink
        font.pixelSize: fig.fitted
        font.bold: fig.bold
    }
    Label {
        objectName: "figure"
        anchors.baseline: left.baseline
        text: fig.cut < 0 ? "" : fig.value.slice(fig.cut)
        color: fig.ink
        font.pixelSize: fig.fitted
        font.bold: fig.bold
    }
}
