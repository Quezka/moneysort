import QtQuick
import "."

Text {
    color: Look.text
    font.pixelSize: Look.body
    font.features: ({ "tnum": 1 })
    textFormat: Text.PlainText
    verticalAlignment: Text.AlignVCenter
}
