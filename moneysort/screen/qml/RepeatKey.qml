import QtQuick
import "."

// Minus or plus: once when the finger comes down, again and again while it stays, then in larger steps.
Key {
    id: key
    property string setting
    property int way: 1
    property int beats: 0
    function step() { ui.send("camera", { what: "step", name: setting, way: way, fast: beats > 15 }) }
    onDownChanged: {
        beats = 0
        if (down && on) step()
    }
    Timer {
        interval: key.beats === 0 ? 450 : 110
        repeat: true
        running: key.down && key.on && key.visible
        onTriggered: { key.beats++; key.step() }
    }
}
