import QtQuick
import "."

// Manual settings of the camera, beside its live picture. Two pages of rows; what there is comes from the camera.
Item {
    id: panel
    readonly property var v: ui.view.sensor
    readonly property var w: v.words
    property int page: 0
    readonly property var rows: v.pages[page] || []
    readonly property int m: Look.margin
    readonly property int g: Look.gap
    readonly property int inner: width - 2 * m
    readonly property int line: Look.p(64)

    onVisibleChanged: page = 0

    Heading { text: ui.view.title }
    Repeater {
        model: [panel.w.main, panel.w.other]
        Key {
            required property string modelData
            required property int index
            objectName: "cameraPage-" + index
            width: Look.p(180); height: Look.p(60)
            x: panel.width - panel.m - (2 - index) * width - (1 - index) * panel.g; y: Look.p(12)
            text: modelData; chosen: panel.page === index
            onClicked: panel.page = index
        }
    }
    Column {
        x: panel.m; y: Look.p(84); width: panel.inner
        spacing: Look.p(8)
        Repeater {
            model: panel.rows.length
            Item {
                id: row
                required property int index
                readonly property var r: panel.rows[index] || ({ name: "", title: "", text: "", mode: "", auto: false, choices: [], on: false, less: false, more: false })
                readonly property bool two: r.mode !== "" || r.choices.length > 2
                readonly property int below: two ? panel.line + Look.p(4) : 0
                readonly property int minusAt: width - Look.p(370)
                width: panel.inner; height: below + panel.line
                Label {
                    objectName: "settingName"
                    width: row.r.mode !== "" ? row.width - Look.p(360) - panel.g : row.two ? row.width : row.minusAt - panel.g
                    height: panel.line; text: row.r.title; wrapMode: Text.Wrap
                    font.pixelSize: Look.f(26); lineHeight: 0.85
                }
                Repeater {
                    model: row.r.mode !== "" ? 2 : 0
                    Key {
                        required property int index
                        objectName: (index ? "manual-" : "auto-") + row.r.name
                        width: Look.p(175); height: panel.line
                        x: row.width - (2 - index) * width - (1 - index) * panel.g
                        text: index ? panel.w.manual : panel.w.auto
                        chosen: row.r.auto === (index === 0); on: panel.v.modesOn
                        onClicked: ui.send("camera", { what: "set", name: row.r.mode, value: index === 0 })
                    }
                }
                Repeater {
                    model: row.r.choices.length
                    Key {
                        required property int index
                        readonly property var c: row.r.choices[index] || ({ value: 0, name: "", chosen: false })
                        objectName: row.r.name + "-" + c.value
                        width: row.two ? (row.width - (row.r.choices.length - 1) * panel.g) / row.r.choices.length : Look.p(180)
                        height: panel.line
                        x: (row.two ? 0 : row.width - row.r.choices.length * (width + panel.g) + panel.g) + index * (width + panel.g)
                        y: row.below
                        text: c.name; chosen: c.chosen; on: row.r.on
                        onClicked: ui.send("camera", { what: "set", name: row.r.name, value: c.value })
                    }
                }
                Item {
                    visible: row.r.choices.length === 0
                    y: row.below; width: row.width; height: panel.line
                    RepeatKey {
                        objectName: "less-" + row.r.name
                        x: row.minusAt; width: Look.p(105); height: panel.line
                        sign: "minus"; setting: row.r.name; way: -1; on: row.r.less
                    }
                    Label {
                        objectName: "setting-" + row.r.name
                        x: row.minusAt + Look.p(105); width: Look.p(160); height: panel.line
                        horizontalAlignment: Text.AlignHCenter
                        text: row.r.text; color: row.r.auto ? Look.quiet : Look.text
                        font.pixelSize: row.r.auto ? Look.f(24) : Look.f(32); font.bold: !row.r.auto
                        fontSizeMode: Text.HorizontalFit; minimumPixelSize: Look.f(22)
                    }
                    RepeatKey {
                        objectName: "more-" + row.r.name
                        x: row.width - width; width: Look.p(105); height: panel.line
                        sign: "plus"; setting: row.r.name; way: 1; on: row.r.more
                    }
                }
            }
        }
    }
    Key {
        objectName: "copyAuto"
        x: panel.m; width: Math.round((panel.inner - panel.g) * 0.62); height: Look.p(68)
        anchors { bottom: parent.bottom; bottomMargin: Look.p(12) }
        text: panel.w.copy; on: panel.v.canCopy; onClicked: ui.send("camera", { what: "copy" })
    }
    Key {
        objectName: "cameraDefaults"
        width: panel.inner - panel.g - Math.round((panel.inner - panel.g) * 0.62); height: Look.p(68)
        x: panel.width - panel.m - width
        anchors { bottom: parent.bottom; bottomMargin: Look.p(12) }
        text: panel.w.defaults; on: panel.v.can; onClicked: ui.ask("camera_reset")
    }
}
