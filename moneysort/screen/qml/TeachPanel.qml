import QtQuick
import "."

// Teach a coin: choose the currency and the value, then photograph it side by side. Or the list of learnt coins.
Item {
    id: panel
    readonly property var v: ui.view
    readonly property var t: v.teach
    readonly property string step: t.step
    readonly property real wide: width - 2 * Look.margin
    readonly property int head: Look.p(80)
    Heading { text: t.title; width: panel.wide; elide: Text.ElideRight }

    // --- currency, value, code: a board of large keys ----------------------
    Grid {
        x: Look.margin; y: panel.head
        visible: panel.step === "currency" || panel.step === "value" || panel.step === "code"
        columns: panel.step === "currency" ? 4 : panel.step === "value" ? 3 : 7
        spacing: Look.gap
        Repeater {
            model: parent.visible ? t.keys.length : 0
            TeachKey {
                required property int index
                k: t.keys[index] || null
                width: Math.floor((panel.wide - (parent.columns - 1) * Look.gap) / parent.columns)
                height: Look.p(panel.step === "value" ? 100 : panel.step === "code" ? 84 : 78)
                size: Look.f(panel.step === "value" ? 40 : 30)
            }
        }
    }
    TeachKey {
        visible: panel.step === "currency"
        k: panel.step === "currency" ? t.learnt : null
        x: Look.margin; width: panel.wide - Look.p(250) - Look.gap; height: Look.p(96)
        anchors { bottom: parent.bottom; bottomMargin: Look.p(20) }
    }
    TeachKey {
        visible: panel.step === "currency"
        k: panel.step === "currency" ? t.online : null
        x: panel.width - Look.margin - width; width: Look.p(250); height: Look.p(96)
        anchors { bottom: parent.bottom; bottomMargin: Look.p(20) }
        size: Look.f(26)
    }
    Row {
        x: Look.margin; spacing: Look.gap
        anchors { bottom: parent.bottom; bottomMargin: Look.p(20) }
        visible: panel.step === "value" || panel.step === "code" || panel.step === "list"
        Key { objectName: "teachBack"; width: Look.p(200); height: Look.p(96); text: t.back; onClicked: ui.learn("back", "") }
        TeachKey { visible: panel.step === "code"; k: panel.step === "code" ? t.token : null; width: Look.p(200); height: Look.p(96) }
        TeachKey { visible: panel.step === "code"; k: panel.step === "code" ? t.next : null; width: panel.wide - Look.p(400) - 2 * Look.gap; height: Look.p(96) }
    }

    // --- the value of another coin ------------------------------------------
    Grid {
        x: Look.margin; y: panel.head
        visible: panel.step === "amount"
        columns: 3
        spacing: Look.gap
        Repeater {
            model: panel.step === "amount" ? t.keys.length : 0
            TeachKey {
                required property int index
                k: t.keys[index] || null
                width: Look.p(120); height: Look.p(96); size: Look.f(36)
            }
        }
    }
    Column {
        visible: panel.step === "amount"
        x: Look.margin + Look.p(400); y: panel.head; width: panel.width - x - Look.margin
        spacing: Look.gap
        Label { objectName: "teachTyped"; width: parent.width; height: Look.p(96); horizontalAlignment: Text.AlignRight; text: t.typed; font.pixelSize: Look.f(54); font.bold: true }
        TeachKey { k: panel.step === "amount" ? t.inUse : null; width: parent.width; height: Look.p(96) }
        TeachKey { k: panel.step === "amount" ? t.next : null; width: parent.width; height: Look.p(96) }
        Key { objectName: "teachBack"; width: parent.width; height: Look.p(96); text: t.back; onClicked: ui.learn("back", "") }
    }

    // --- the photos ----------------------------------------------------------
    Item {
        anchors.fill: parent
        visible: panel.step === "photo"
        Rectangle {
            x: Look.margin; y: panel.head; width: Look.p(350); height: width
            color: "#161616"
            Image {
                objectName: "samplePhoto"
                anchors.fill: parent
                visible: t.photo > 0
                source: t.photo > 0 ? "image://sample/" + t.photo : ""
                cache: false
                smooth: true
            }
        }
        Column {
            x: Look.margin + Look.p(370); y: panel.head; width: panel.width - x - Look.margin
            spacing: Look.gap
            Row {
                id: sides
                spacing: Look.gap
                Repeater {
                    model: panel.step === "photo" ? t.sides.length : 0
                    TeachKey {
                        required property int index
                        k: t.sides[index] || null
                        width: Math.floor((sides.parent.width - Look.gap) / 2); height: Look.p(76); size: Look.f(26)
                    }
                }
            }
            Key { objectName: "shoot"; width: parent.width; height: Look.p(108); size: Look.f(32); text: v.words.shoot; bright: true; on: t.shoot; onClicked: ui.learn("photo", "") }
            Key { objectName: "undo"; width: parent.width; height: Look.p(68); size: Look.f(24); text: v.words.undo; on: t.undo; onClicked: ui.learn("undo", "") }
            Key { objectName: "otherCoin"; width: parent.width; height: Look.p(68); size: Look.f(24); text: v.words.otherCoin; onClicked: ui.learn("back", "") }
        }
        Column {
            x: Look.margin; y: panel.head + Look.p(358); width: panel.wide
            spacing: Look.p(2)
            Label { objectName: "teachCount"; width: parent.width; text: t.count; font.pixelSize: Look.title; font.bold: true; wrapMode: Text.Wrap }
            Label { objectName: "teachAdvice"; visible: text !== ""; width: parent.width; text: t.advice; font.pixelSize: Look.button; wrapMode: Text.Wrap }
            Label { objectName: "teachProblem"; visible: text !== ""; width: parent.width; text: t.problem; font.pixelSize: Look.f(24); color: Look.fault; font.bold: true; wrapMode: Text.Wrap }
        }
        Row {
            x: Look.margin; spacing: Look.gap
            anchors { bottom: parent.bottom; bottomMargin: Look.p(4) }
            visible: t.waiting
            Key { objectName: "keep"; width: Math.floor((panel.wide - Look.gap) / 2); height: Look.p(72); text: v.words.keepAnyway; onClicked: ui.learn("keep", "") }
            Key { objectName: "discard"; width: Math.floor((panel.wide - Look.gap) / 2); height: Look.p(72); text: v.words.discard; onClicked: ui.learn("discard", "") }
        }
    }

    // --- the learnt coins ------------------------------------------------------
    Label { objectName: "teachEmpty"; visible: text !== ""; x: Look.margin; y: Look.p(100); text: t.empty; color: Look.quiet }
    Scroll {
        visible: panel.step === "list"
        y: panel.head; width: panel.width; height: parent.height - y - Look.p(132)
        content: Column {
            width: panel.width
            spacing: Look.gap
            Repeater {
                model: panel.step === "list" ? t.rows.length : 0
                Item {
                    id: line
                    required property int index
                    readonly property var r: t.rows[index] || ({ name: "", sides: "", more: null, "delete": null })
                    x: Look.margin; width: panel.wide; height: Math.max(Look.p(92), about.implicitHeight + Look.p(8))
                    Column {
                        id: about
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 2 * Look.p(170) - 2 * Look.gap
                        Label { width: parent.width; text: line.r.name; font.pixelSize: Look.f(30); font.bold: true; wrapMode: Text.Wrap }
                        Label { width: parent.width; text: line.r.sides; font.pixelSize: Look.small; color: Look.quiet }
                    }
                    TeachKey { k: line.r.more; x: parent.width - 2 * width - Look.gap; width: Look.p(170); height: Look.p(88); size: Look.f(24) }
                    TeachKey { k: line.r["delete"]; x: parent.width - width; width: Look.p(170); height: Look.p(88); size: Look.f(24) }
                }
            }
        }
    }
}
