import QtQuick

// One finger on one button, whatever the other fingers do. `down` ends for good when the finger slides off.
MultiPointTouchArea {
    id: area
    property bool down: false
    signal clicked()

    maximumTouchPoints: 1
    onPressed: down = true
    onUpdated: points => {
        const p = points[0]
        if (p.x < 0 || p.y < 0 || p.x > width || p.y > height) down = false
    }
    onReleased: { if (down) { down = false; clicked() } }
    onCanceled: down = false
    onEnabledChanged: down = false
    onVisibleChanged: down = false

    Connections {
        target: ui
        function onReleased() { area.down = false }
    }
}
