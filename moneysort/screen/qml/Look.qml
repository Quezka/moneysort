pragma Singleton
import QtQuick

// Colours and sizes, in one place. All measures are for 1280x800 and follow the window.
QtObject {
    property real u: 1
    property Item held: null                    // the one button held to move the arm

    readonly property color ground: "#242424"
    readonly property color key: "#3a3a3a"
    readonly property color keyDown: "#555555"
    readonly property color line: "#6a6a6a"
    readonly property color text: "#ffffff"
    readonly property color quiet: "#d6d6d6"
    readonly property color off: "#b8b8b8"      // text of a button that does nothing now
    readonly property color next: "#f0f0f0"     // the next step
    readonly property color nextDown: "#c8c8c8"
    readonly property color stop: "#b00000"
    readonly property color stopDown: "#800000"
    readonly property color fault: "#ffc61a"

    // The type scale
    readonly property int small: f(22)
    readonly property int body: f(26)
    readonly property int button: f(28)
    readonly property int title: f(34)
    readonly property int state: f(40)

    readonly property int margin: p(32)
    readonly property int gap: p(10)

    function p(n) { return Math.round(n * u) }
    function f(n) { return Math.max(Math.round(n * u), 15) }    // small print stays readable on a small screen
}
