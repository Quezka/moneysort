import QtQuick
import "."

// A flat button: a sign, a text, or both. Without `on` it is only an outline.
Item {
    id: key
    property string text: ""
    property string sign: ""
    property bool on: true
    property bool bright: false                 // the next step
    property bool chosen: false                 // the one selected: a white edge
    property bool beside: false                 // the sign beside the text, not above it
    property bool quiet: false                  // no fill
    property int size: Look.button
    property alias down: touch.down
    property alias label: label
    readonly property color ink: !on ? Look.off : bright ? "#000000" : Look.text
    signal clicked()

    onTextChanged: touch.down = false           // never act on a button that changed meaning under the finger

    Rectangle {
        anchors.fill: parent
        color: !key.on ? "transparent"
             : key.bright ? (touch.down ? Look.nextDown : Look.next)
             : touch.down ? Look.keyDown : key.quiet ? "transparent" : Look.key
        border.width: key.chosen ? Math.max(2, Look.p(4)) : key.on ? 0 : Math.max(1, Look.p(2))
        border.color: key.chosen ? Look.next : Look.key
    }
    Grid {
        anchors.centerIn: parent
        columns: key.beside ? 2 : 1
        spacing: key.beside ? Look.p(12) : Look.p(2)
        horizontalItemAlignment: Grid.AlignHCenter
        verticalItemAlignment: Grid.AlignVCenter
        Glyph {
            visible: key.sign !== ""
            sign: key.sign
            ink: key.ink
            width: Look.p(key.beside ? 26 : 34)
        }
        Label {
            id: label
            objectName: "keyText"
            visible: text !== ""
            text: key.text
            color: key.ink
            font.pixelSize: key.size
            font.bold: true
            width: Math.min(implicitWidth, key.width - Look.p(12))
            horizontalAlignment: Text.AlignHCenter
        }
    }
    Touch {
        id: touch
        anchors.fill: parent
        enabled: key.on
        onClicked: key.clicked()
    }
}
