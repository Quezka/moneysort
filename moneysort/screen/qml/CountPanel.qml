import QtQuick
import "."

// The right side of the main page: the euro total, below it the currencies and, quieter, the coins side by side.
// The coins stand on the decimal line of the total, the currencies on their own.
Item {
    id: panel
    readonly property var v: ui.view
    readonly property int inner: width - 2 * Look.margin
    readonly property int bigSize: Look.f(108)
    readonly property int mark: width - Look.margin - Math.ceil(cents.advanceWidth)      // decimal line of total and coins
    readonly property int split: Look.margin + Look.p(340)                               // where the coins begin
    readonly property int moneyMark: split - Look.p(108)                                 // decimal line of the currencies
    TextMetrics { id: cents; text: ",00"; font.pixelSize: panel.bigSize; font.bold: true }

    Label {
        id: totalName
        x: Look.margin; y: Look.p(24); height: Look.p(34)
        text: v.totalName; font.bold: v.partial; color: v.partial ? Look.text : Look.quiet; font.pixelSize: Look.f(26)
    }
    Item {
        id: total
        y: Look.p(56); width: parent.width; height: Look.p(114)
        Figure {
            objectName: "total"
            x: panel.mark
            anchors.verticalCenter: parent.verticalCenter
            value: v.total; size: panel.bigSize; bold: true; room: panel.mark - Look.margin
        }
    }
    Label {
        id: when
        objectName: "when"
        x: Look.margin; y: Look.p(172); height: Look.p(32)
        text: v.when
        color: v.whenBad ? Look.text : Look.quiet
        font.bold: v.whenBad
        font.pixelSize: Look.small
    }
    Label {
        id: missing
        objectName: "missing"
        x: when.text === "" ? Look.margin : when.x + when.width + Look.p(24)
        y: when.y
        width: panel.width - Look.margin - x
        height: Math.max(Look.p(32), contentHeight)
        horizontalAlignment: when.text === "" ? Text.AlignLeft : Text.AlignRight
        text: v.missing
        font.bold: true
        font.pixelSize: Look.small
        wrapMode: Text.Wrap
        maximumLineCount: 2
        elide: Text.ElideRight
    }
    Rectangle {
        id: line
        x: Look.margin; y: missing.y + missing.height + Look.p(8); width: panel.inner; height: Math.max(1, Look.p(2))
        color: Look.line
    }

    Scroll {
        id: money
        objectName: "currencies"
        moreText: v.words.moreMoney
        anchors { top: line.bottom; topMargin: Look.p(8); bottom: parent.bottom }
        width: panel.split - Look.p(16)
        content: Column {
            width: money.width
            Repeater {
                model: v.totals.length
                Item {
                    required property int index
                    readonly property var row: v.totals[index] || ({ name: "", value: "" })
                    width: money.width; height: Look.p(52)
                    Label { x: Look.margin; anchors.verticalCenter: parent.verticalCenter; text: row.name; font.pixelSize: Look.f(30) }
                    Figure {
                        objectName: "currency"
                        x: panel.moneyMark
                        anchors.verticalCenter: parent.verticalCenter
                        value: row.value; size: Look.f(36); bold: true; room: panel.moneyMark - Look.margin - Look.p(72)
                    }
                }
            }
        }
    }
    Scroll {
        id: coins
        objectName: "money"
        anchors { top: money.top; bottom: parent.bottom; right: parent.right }
        width: panel.width - panel.split + Look.p(8)
        readonly property int begin: Look.p(8)
        content: Column {
            width: coins.width
            Repeater {
                model: v.coins.length
                Item {
                    required property int index
                    readonly property var row: v.coins[index] || ({ name: "", value: "", count: "", old: "" })
                    readonly property int high: Look.p(40)
                    width: coins.width; height: row.old === "" ? high : high + Look.p(30)
                    Label { visible: text !== ""; x: coins.begin; y: parent.high - Look.p(4); text: row.old; color: Look.quiet; font.pixelSize: Look.small }
                    Label { x: coins.begin; y: (parent.high - height) / 2; text: row.name; color: Look.quiet }
                    Figure {
                        objectName: "coin"
                        x: panel.mark - coins.x
                        y: (parent.high - height) / 2
                        value: row.value; ink: Look.quiet; room: panel.mark - coins.x - coins.begin - Look.p(62)
                    }
                    Label {
                        objectName: "count"
                        x: coins.width - Look.margin - width; y: (parent.high - height) / 2
                        text: row.count
                    }
                }
            }
        }
    }
}
