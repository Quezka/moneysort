import QtQuick
import "."

// Left: the foreign money counted and what it is worth. Right: type how much of a currency one euro buys.
Item {
    id: page
    property int column: 400
    property string chosen: ""
    property string typed: ""
    readonly property var v: ui.view
    readonly property var w: v.words
    readonly property var codes: v.rates.map(r => r.name)
    readonly property string current: codes.indexOf(chosen) >= 0 ? chosen : v.rateFirst
    readonly property int rest: width - column

    onCurrentChanged: typed = ""
    onVisibleChanged: { typed = ""; chosen = "" }

    function press(k) {
        if (k === "back") typed = typed.slice(0, -1)
        else if (typed.length >= 9 || (k === "." && typed.indexOf(".") >= 0)) return
        else if (k === "." && typed === "") typed = "0."
        else typed = typed === "0" && k !== "." ? k : typed + k
    }

    Heading { text: v.title }
    Label {
        objectName: "when"
        x: Look.margin; y: Look.p(70); height: Look.p(34)
        text: v.when; font.bold: v.whenBad; color: v.whenBad ? Look.text : Look.quiet; font.pixelSize: Look.f(24)
    }

    readonly property int cents: Math.ceil(probe.advanceWidth)
    TextMetrics { id: probe; text: ",00"; font.pixelSize: Look.f(30); font.bold: true }
    readonly property int markTotal: rest - Look.p(330)
    readonly property int markEuro: rest - Look.p(100)
    Item {
        x: 0; y: Look.p(124); width: page.rest; height: Look.p(40)
        visible: v.rates.length > 0
        Label { x: Look.margin + Look.p(16); text: w.currency; color: Look.quiet; font.pixelSize: Look.small }
        Label { x: page.markTotal + page.cents - width; text: w.counted; color: Look.quiet; font.pixelSize: Look.small }
        Label { x: page.markEuro + page.cents - width; text: w.inEuro; color: Look.quiet; font.pixelSize: Look.small }
    }
    Label {
        visible: v.rates.length === 0
        x: Look.margin; y: Look.p(160)
        text: w.noForeign; color: Look.quiet
    }
    Scroll {
        id: list
        y: Look.p(164); width: page.rest; height: daily.y - y - Look.p(16)
        content: Column {
            width: list.width
            Repeater {
                model: v.rates.length
                Rectangle {
                    id: line
                    required property int index
                    objectName: "rate-" + r.name
                    readonly property var r: v.rates[index] || ({ name: "", total: "", euro: "" })
                    x: Look.margin; width: page.rest - 2 * Look.margin; height: Look.p(66)
                    color: rowTouch.down ? Look.keyDown : r.name === page.current ? Look.key : "transparent"
                    Label { x: Look.p(16); anchors.verticalCenter: parent.verticalCenter; text: line.r.name; font.pixelSize: Look.f(30) }
                    Figure { x: page.markTotal - line.x; anchors.verticalCenter: parent.verticalCenter; value: line.r.total; size: Look.f(30); room: Look.p(270) }
                    Figure { visible: line.r.euro !== ""; x: page.markEuro - line.x; anchors.verticalCenter: parent.verticalCenter; value: line.r.euro; size: Look.f(30); bold: true; room: Look.p(180) }
                    Label { visible: line.r.euro === ""; x: page.markEuro + page.cents - line.x - width; anchors.verticalCenter: parent.verticalCenter; text: w.missing; font.bold: true }
                    Touch { id: rowTouch; anchors.fill: parent; onClicked: page.chosen = line.r.name }
                }
            }
        }
    }
    Item {
        id: daily
        x: Look.margin; width: page.rest - 2 * Look.margin; height: Look.p(68)
        anchors { bottom: parent.bottom; bottomMargin: Look.p(24) }
        Label { anchors.verticalCenter: parent.verticalCenter; text: w.daily }
        Key {
            objectName: "dailyOn"
            x: parent.width - 2 * width - Look.gap; width: Look.p(120); height: parent.height
            text: w.yes; chosen: v.download; on: v.started; onClicked: ui.send("rates_download", { on: true })
        }
        Key {
            objectName: "dailyOff"
            x: parent.width - width; width: Look.p(120); height: parent.height
            text: w.no; chosen: v.started && !v.download; on: v.started; onClicked: ui.send("rates_download", { on: false })
        }
    }

    Item {
        id: pad
        x: page.rest + Look.margin; width: page.column - 2 * Look.margin; height: parent.height
        readonly property bool on: page.current !== ""
        readonly property int k: Math.floor((width - 2 * Look.gap) / 3)
        Label { y: Look.p(22); height: Look.p(34); text: w.oneEuro; color: Look.quiet; font.pixelSize: Look.f(24) }
        Label {
            objectName: "typed"
            y: Look.p(58); height: Look.p(70); width: parent.width - code.width - Look.p(12)
            horizontalAlignment: Text.AlignRight
            text: page.typed === "" ? "0" : ui.typed(page.typed)
            color: page.typed === "" ? Look.off : Look.text
            font.pixelSize: Look.f(44); font.bold: true
        }
        Label { id: code; y: Look.p(58); height: Look.p(70); x: parent.width - width; text: page.current === "" ? "–" : page.current; font.pixelSize: Look.f(30) }
        Repeater {
            model: ["1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "0", "back"]
            Key {
                required property string modelData
                required property int index
                objectName: "pad-" + modelData
                x: (index % 3) * (pad.k + Look.gap)
                y: Look.p(140) + Math.floor(index / 3) * (height + Look.gap)
                width: pad.k; height: Look.p(88)
                size: Look.f(36)
                on: pad.on
                text: modelData === "back" ? "" : modelData === "." ? v.point : modelData
                sign: modelData === "back" ? "left" : ""
                onClicked: page.press(modelData)
            }
        }
        Key {
            objectName: "saveRate"
            width: parent.width; height: Look.p(92)
            anchors { bottom: parent.bottom; bottomMargin: Look.p(24) }
            on: pad.on && parseFloat(page.typed) > 0
            text: w.save
            onClicked: { ui.send("save_rate", { currency: page.current, value: page.typed.replace(/\.$/, "") }); page.typed = "" }
        }
    }
}
