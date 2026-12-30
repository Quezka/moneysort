import QtQuick
import "."

// The few signs on buttons: up, down, left, right, minus, plus, delete.
Canvas {
    id: c
    property string sign: "up"
    property color ink: Look.text
    width: Look.p(34)
    height: width
    onInkChanged: requestPaint()
    onSignChanged: requestPaint()
    onWidthChanged: requestPaint()
    onPaint: {
        const g = getContext("2d")
        g.reset()
        g.scale(width / 40, height / 40)
        g.strokeStyle = ink
        g.lineWidth = 3.6
        g.beginPath()
        if (sign === "minus" || sign === "plus") {
            g.moveTo(6, 20); g.lineTo(34, 20)
            if (sign === "plus") { g.moveTo(20, 6); g.lineTo(20, 34) }
        } else {
            g.translate(20, 20)
            g.rotate({ up: 0, right: 90, down: 180, left: 270 }[sign] * Math.PI / 180)
            g.moveTo(0, 15); g.lineTo(0, -13)
            g.moveTo(-12, -1); g.lineTo(0, -13); g.lineTo(12, -1)
        }
        g.stroke()
    }
}
