import QtQuick
import "."

// A button of the page Teach a coin, made from what teach_page.py says about it.
Key {
    property var k: null
    readonly property var d: k || ({ what: "", arg: "", name: "", sign: "", chosen: false, on: false, bright: false })
    objectName: "teach-" + d.what + (d.arg === "" ? "" : "-" + d.arg)
    text: d.name
    sign: d.sign
    chosen: d.chosen
    on: d.on
    bright: d.bright
    onClicked: ui.learn(d.what, d.arg)
}
