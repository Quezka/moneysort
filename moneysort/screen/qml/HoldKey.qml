import QtQuick
import "."

// Moves the arm while it is held. The timer runs only while the finger is on it, so nothing can stay switched on.
Key {
    id: key
    property string axis
    property int way: 1
    size: Math.max(Look.p(22), 14)              // the longest word just fits
    onDownChanged: {
        if (down && Look.held === null) Look.held = key
        else if (!down && Look.held === key) Look.held = null
    }
    Component.onDestruction: if (Look.held === key) Look.held = null
    Timer {
        interval: 100
        repeat: true
        triggeredOnStart: true
        running: key.down && key.on && key.visible && Look.held === key
        onTriggered: ui.jog(key.axis, key.way)
    }
}
