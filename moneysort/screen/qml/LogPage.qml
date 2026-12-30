import QtQuick
import "."

// Left: the alarms that need attention, then what happened, newest first. Right: which day, which events, confirm.
Item {
    id: page
    property int column: 400
    property int cover: 0                       // a message lies over the top of the page
    readonly property var v: ui.view
    readonly property var w: v.words
    readonly property int rest: width - column

    // A word on a full field, in a frame, or plain: the level can be told without the colour.
    component Mark: Rectangle {
        property alias text: word.text
        property string level: "info"
        width: Look.p(144); height: Look.p(38)
        color: level === "alarm" ? Look.fault : "transparent"
        border.width: level === "warning" ? Math.max(2, Look.p(3)) : 0
        border.color: Look.text
        Label {
            id: word
            objectName: "mark"
            anchors.centerIn: parent
            font.pixelSize: Look.small; font.bold: parent.level !== "info"
            color: parent.level === "alarm" ? "#000000" : parent.level === "info" ? Look.quiet : Look.text
        }
    }

    Item {
        id: left
        y: page.cover; width: page.rest; height: parent.height - y
        Heading { id: heading; text: v.title }
        Label {
            anchors { right: parent.right; rightMargin: Look.margin }
            y: heading.y; height: heading.height; width: Look.p(560)
            horizontalAlignment: Text.AlignRight
            visible: text !== ""; text: v.logFault; font.pixelSize: Look.small; font.bold: true; wrapMode: Text.Wrap
        }
        Column {
            id: alarms
            objectName: "alarms"
            x: Look.margin; y: Look.p(80); width: parent.width - 2 * x
            spacing: Look.p(8)
            Repeater {
                model: v.alarms.length
                Rectangle {
                    id: alarm
                    required property int index
                    readonly property var a: v.alarms[index] || ({ text: "", note: "", active: false })
                    readonly property color ink: a.active ? "#000000" : Look.text
                    objectName: "alarm"
                    width: alarms.width; height: both.height + Look.p(16)
                    color: a.active ? Look.fault : Look.key
                    Column {
                        id: both
                        x: Look.p(16); width: parent.width - 2 * x
                        anchors.verticalCenter: parent.verticalCenter
                        Label { objectName: "alarmText"; width: parent.width; text: alarm.a.text; color: alarm.ink; font.bold: true; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
                        Label { objectName: "alarmNote"; width: parent.width; text: alarm.a.note; color: alarm.ink; font.pixelSize: Look.small; wrapMode: Text.Wrap }
                    }
                }
            }
        }
        Label {
            objectName: "logNote"
            x: Look.margin; y: list.y + Look.p(16)
            text: journal.note; color: Look.quiet
        }
        ListView {
            id: list
            objectName: "list"
            x: Look.margin; width: parent.width - 2 * x
            y: alarms.y + (v.alarms.length ? alarms.height + Look.p(10) : 0)
            height: keys.y - y - Look.p(10)
            model: journal.rows
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            readonly property bool resting: atYBeginning && !moving && !dragging
            onRestingChanged: journal.atTop(resting)
            onContentYChanged: if (visible && contentY - originY > contentHeight - 3 * height) journal.older()
            delegate: Item {
                id: row
                required property string clock
                required property string mark
                required property string level
                required property string words
                objectName: "event"
                width: list.width
                height: Math.max(Look.p(58), says.height + Look.p(20))
                Label { y: Look.p(10); height: Look.p(38); text: row.clock; color: Look.quiet; font.pixelSize: Look.f(24) }
                Mark { x: Look.p(116); y: Look.p(10); text: row.mark; level: row.level }
                Label {
                    id: says
                    objectName: "words"
                    x: Look.p(276); y: Look.p(10); width: parent.width - x - Look.p(16)
                    text: row.words; wrapMode: Text.Wrap; lineHeight: 0.95
                    font.bold: row.level === "alarm"
                }
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: Math.max(1, Look.p(1)); color: Look.key }
            }
        }
        Rectangle {                             // where in the list we are
            visible: list.contentHeight > list.height
            x: list.x + list.width - Look.p(2); width: Look.p(6); color: "#8a8a8a"
            height: Math.max(Look.p(40), list.height * list.visibleArea.heightRatio)
            y: list.y + (list.height - height) * Math.max(0, Math.min(1, (list.contentY - list.originY) / Math.max(1, list.contentHeight - list.height)))
        }
        Item {
            id: keys
            x: Look.margin; width: parent.width - 2 * x; height: Look.p(68)
            anchors { bottom: parent.bottom; bottomMargin: Look.p(24) }
            Key {
                objectName: "older"
                width: Math.floor((parent.width - Look.gap) / 2); height: parent.height
                beside: true; sign: "down"; text: w.older; on: !list.atYEnd
                onClicked: {                    // the last row seen becomes the first
                    const i = list.indexAt(1, list.contentY + list.height - 2)
                    list.positionViewAtIndex(i < 0 ? list.count - 1 : i, ListView.Beginning)
                }
            }
            Key {
                objectName: "newest"
                x: parent.width - width
                width: Math.floor((parent.width - Look.gap) / 2); height: parent.height
                beside: true; sign: "up"; text: journal.fresh ? w.newEvents : w.top; on: !list.atYBeginning
                chosen: journal.fresh && on
                onClicked: { list.cancelFlick(); list.positionViewAtBeginning() }
            }
        }
    }

    Item {
        x: page.rest + Look.margin; width: page.column - 2 * Look.margin; height: parent.height
        readonly property int h: Look.p(80)
        id: side
        Key { objectName: "dayBack"; y: Look.p(24); width: Look.p(84); height: side.h; sign: "left"; on: journal.canBack; onClicked: journal.turn(-1) }
        Label { objectName: "day"; x: Look.p(84); y: Look.p(24); width: parent.width - 2 * x; height: side.h; horizontalAlignment: Text.AlignHCenter; text: journal.dayText; font.pixelSize: Look.f(30); font.bold: true }
        Key { objectName: "dayForward"; x: parent.width - width; y: Look.p(24); width: Look.p(84); height: side.h; sign: "right"; on: journal.canForward; onClicked: journal.turn(1) }
        Repeater {
            model: ["all", "warnings", "alarms"]
            Key {
                required property string modelData
                required property int index
                objectName: "filter-" + modelData
                y: Look.p(140) + index * (side.h + Look.gap); width: side.width; height: side.h
                text: w[modelData]; chosen: journal.filter === modelData
                onClicked: journal.choose(modelData)
            }
        }
        Key {
            objectName: "confirm"
            width: parent.width; height: Look.p(92)
            anchors { bottom: parent.bottom; bottomMargin: Look.p(24) }
            text: w.confirm; on: v.canConfirm
            onClicked: ui.send("ack_alarms")
        }
    }
}
