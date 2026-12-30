import QtQuick
import "."

Rectangle {
    id: menu
    color: Look.ground
    readonly property int rows: Math.ceil((ui.view.pages.length + 1) / 2)     // two columns, the first one filled first; +1 = the switch-off key
    readonly property int row: Math.floor((height - Look.p(24) - (rows - 1) * Look.gap) / rows)
    MultiPointTouchArea { anchors.fill: parent }        // a finger between two buttons touches nothing behind them
    Repeater {
        model: ui.view.pages
        Key {
            required property var modelData
            required property int index
            objectName: "menu-" + modelData.id
            x: Look.margin + Math.floor(index / menu.rows) * (width + Look.gap)
            y: Look.p(12) + (index % menu.rows) * (menu.row + Look.gap)
            width: Math.floor((menu.width - 2 * Look.margin - Look.gap) / 2)
            height: menu.row
            size: Look.f(30)
            text: modelData.name
            chosen: modelData.id === ui.view.page
            onClicked: ui.open(modelData.id)
        }
    }
    Key {       // always the last place, bottom right
        objectName: "menu-poweroff"
        x: Look.margin + width + Look.gap
        y: Look.p(12) + (menu.rows - 1) * (menu.row + Look.gap)
        width: Math.floor((menu.width - 2 * Look.margin - Look.gap) / 2)
        height: menu.row
        size: Look.f(30)
        text: ui.view.words.powerOff
        on: ui.view.idle
        onClicked: ui.ask("poweroff")
    }
}
