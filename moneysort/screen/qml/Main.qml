import QtQuick
import "."

// The camera or a page above, the bar with the state, the next step and STOP below. The bar never moves.
Rectangle {
    id: root
    width: 1280
    height: 800
    color: Look.ground
    readonly property var v: ui.view
    readonly property int column: Look.p(400)
    readonly property int bar: Look.p(140)
    readonly property bool wide: v.page === "system" || v.page === "rates" || v.page === "log"      // pages without the camera

    Binding { target: Look; property: "u"; value: Math.min(root.width / 1280, root.height / 800) }

    Item {
        id: above
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: bottomBar.top }

        // The one picture, alive as long as the program: only hidden on a page without room for it, and never part
        // of a fade. Whole, in its own proportions, with even margins.
        CameraView {
            id: camera
            x: Look.margin; y: Look.margin
            width: Look.p(536)
            height: Math.min(Look.p(402), Math.round(width * ui.pictureHeight / Math.max(1, ui.pictureWidth)) || Look.p(402))
            visible: !root.wide
        }
        Item {
            id: below
            x: Look.margin; width: camera.width
            anchors { top: camera.bottom; topMargin: Look.p(14); bottom: parent.bottom; bottomMargin: Look.p(4) }
            visible: camera.visible && !banner.visible
            Repeater {
                model: root.v.page === "count" ? 2 : 0
                Item {
                    required property int index
                    y: index * Look.p(58); width: below.width; height: Look.p(54)
                    Label { anchors.verticalCenter: parent.verticalCenter; text: parent.index ? root.v.words.unknown : root.v.words.pieces; font.pixelSize: Look.f(30) }
                    Label {
                        objectName: "sum"
                        anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                        text: parent.index ? root.v.unknown : root.v.pieces; font.bold: true; font.pixelSize: Look.f(40)
                    }
                    Rectangle { y: Look.p(55); width: parent.width; height: Math.max(1, Look.p(2)); color: Look.line }
                }
            }
            Repeater {                          // and the computer itself, small
                model: root.v.page === "count" ? 2 : 0
                Item {
                    required property int index
                    readonly property var row: root.v.pi[index]
                    y: Look.p(124 + 32 * index); width: below.width; height: Look.p(32)
                    Label {
                        objectName: "pi"; text: row[0]; color: Look.quiet; font.pixelSize: Look.small
                        width: parent.width - other.width - Look.p(16); elide: Text.ElideRight
                    }
                    Label { id: other; objectName: "pi"; anchors.right: parent.right; text: row[1]; color: Look.quiet; font.pixelSize: Look.small }
                }
            }
            Repeater {                          // on the other pages: where the nozzle is
                model: ["count", "test", "teach", "camera"].indexOf(root.v.page) < 0 && root.v.hint === "" ? root.v.tip.length : 0
                Item {
                    required property int index
                    readonly property var row: root.v.tip[index] || ({ name: "", value: "" })
                    y: index * Look.p(60); width: below.width; height: Look.p(56)
                    Label { anchors.verticalCenter: parent.verticalCenter; text: row.name; color: Look.quiet }
                    Label { anchors { right: parent.right; verticalCenter: parent.verticalCenter } text: row.value; font.bold: true; font.pixelSize: Look.f(30) }
                    Rectangle { visible: parent.index < 2; y: Look.p(57); width: parent.width; height: Math.max(1, Look.p(2)); color: Look.key }
                }
            }
            Repeater {                          // or the figures of the coin test
                model: root.v.page === "test" && root.v.hint === "" ? root.v.test.rows.length : 0
                Item {
                    required property int index
                    readonly property var row: root.v.test.rows[index] || ({ name: "", value: "" })
                    y: index * Look.p(41); width: below.width; height: Look.p(38)
                    Label { anchors.verticalCenter: parent.verticalCenter; text: row.name; color: Look.quiet }
                    Label { objectName: "testRow"; anchors { right: parent.right; verticalCenter: parent.verticalCenter } text: row.value; font.bold: true }
                    Rectangle { visible: parent.index < 4; y: Look.p(39); width: parent.width; height: Math.max(1, Look.p(2)); color: Look.key }
                }
            }
            CameraNotes { width: parent.width; visible: root.v.page === "camera" && root.v.hint === "" }
            Label {
                objectName: "note"
                visible: root.v.page !== "count" && text !== ""
                width: parent.width; text: root.v.hint; font.pixelSize: Look.button; font.bold: true; wrapMode: Text.Wrap
            }
        }
        Item {                                  // what changes from page to page: only this fades
            id: pages
            anchors.fill: parent
            Item {
                id: side
                x: camera.x + camera.width; width: parent.width - x; height: parent.height
                visible: !root.wide && !root.v.menu
                CountPanel { anchors.fill: parent; visible: root.v.page === "count"; objectName: "page-count" }
                MovePanel { anchors.fill: parent; visible: root.v.page === "move"; objectName: "page-move" }
                DropPanel { anchors.fill: parent; visible: root.v.page === "drop"; objectName: "page-drop" }
                CalibratePanel { anchors.fill: parent; visible: root.v.page === "calibrate"; objectName: "page-calibrate" }
                TestPanel { anchors.fill: parent; visible: root.v.page === "test"; objectName: "page-test" }
                TeachPanel { anchors.fill: parent; visible: root.v.page === "teach"; objectName: "page-teach" }
                CameraPanel { anchors.fill: parent; visible: root.v.page === "camera"; objectName: "page-camera" }
            }
            SystemPage { anchors.fill: parent; visible: root.v.page === "system"; column: root.column; objectName: "page-system" }
            RatesPage { anchors.fill: parent; visible: root.v.page === "rates"; column: root.column; objectName: "page-rates" }
            LogPage { anchors.fill: parent; visible: root.v.page === "log"; column: root.column; cover: banner.visible ? banner.height : 0; objectName: "page-log" }

            MenuPanel {
                objectName: "menu"
                anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
                width: side.width
                visible: root.v.menu
            }
        }
        Banner {
            id: banner
            // Under the picture, so that the coin stays in sight; at the top of the pages without one.
            x: root.wide ? 0 : camera.x
            y: root.wide ? 0 : Math.min(below.y, above.height - height - Look.p(16))
            width: root.wide ? parent.width - root.column : camera.width
            visible: !!root.v.banner
        }
        AskPanel { anchors.fill: parent; visible: !!root.v.ask; objectName: "ask" }

        NumberAnimation { id: fade; target: pages; property: "opacity"; from: 0.3; to: 1; duration: 120 }
        Connections {
            target: root
            function onShownChanged() { fade.restart() }
        }
    }
    readonly property string shown: v.page + v.menu

    Item {
        id: bottomBar
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: root.bar

        Column {
            x: Look.margin
            anchors.verticalCenter: parent.verticalCenter
            width: menuKey.x - x
            Label { objectName: "state"; text: root.v.head; font.pixelSize: Look.state; font.bold: true }
            Label { objectName: "line"; text: root.v.line; font.pixelSize: Look.body; color: Look.quiet }
        }
        Key {
            id: menuKey
            objectName: "menuKey"
            anchors { right: action.left; top: parent.top; bottom: parent.bottom }
            width: Look.p(180)
            quiet: true
            size: Look.f(30)
            text: root.v.menu ? root.v.words.close : root.v.alarmCount > 0 ? "Menu (" + root.v.alarmCount + ")" : "Menu"
            onClicked: ui.toggleMenu()
        }
        Key {
            id: action
            objectName: "action"
            anchors { right: stop.left; top: parent.top; bottom: parent.bottom }
            width: Look.p(280)
            size: Look.f(32)
            on: root.v.canAct && !root.v.ask
            bright: !root.v.calm
            text: root.v.act
            onClicked: ui.act()
        }
        // STOP acts on touch, on any finger, whatever else is on the screen.
        Rectangle {
            id: stop
            objectName: "stop"
            anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
            width: root.column
            color: stopTouch.pressedNow ? Look.stopDown : Look.stop
            Label { anchors.centerIn: parent; text: "STOP"; font.pixelSize: Look.f(60); font.bold: true }
            MultiPointTouchArea {
                id: stopTouch
                property bool pressedNow: false
                anchors.fill: parent
                onPressed: { ui.stop(); pressedNow = true }
                onReleased: pressedNow = false
                onCanceled: pressedNow = false
            }
        }
    }
}
