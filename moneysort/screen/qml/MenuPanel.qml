import QtQuick
import "."

Rectangle {
    id: menu
    color: Look.ground
    readonly property int row: Math.floor((height - Look.p(48) - (ui.view.pages.length - 1) * Look.gap) / ui.view.pages.length)
    MultiPointTouchArea { anchors.fill: parent }        // a finger between two buttons touches nothing behind them
    Repeater {
        model: ui.view.pages
        Key {
            required property var modelData
            required property int index
            objectName: "menu-" + modelData.id
            x: Look.margin
            y: Look.p(24) + index * (menu.row + Look.gap)
            width: menu.width - 2 * Look.margin
            height: menu.row
            size: Look.f(30)
            text: modelData.name
            chosen: modelData.id === ui.view.page
            onClicked: ui.open(modelData.id)
        }
    }
}
