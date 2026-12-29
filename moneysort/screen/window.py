"""The two pages of the touchscreen. Sized for 800x480 and up; STOP is in the same place on both."""
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QPushButton, QSizePolicy,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from moneysort.screen.text import t

STYLE = """
* { font-family: "DejaVu Sans", sans-serif; color: #ffffff; }
QWidget#root, QDialog { background: #000000; }
QDialog { border: 4px solid #ffffff; }
QLabel#notice { background: #1c2733; border-radius: 8px; padding: 4px 12px; }
QLabel#notice[bad="true"] { background: #ffd400; color: #000000; }
QPushButton { background: #24405e; border: 2px solid #9fc5ee; border-radius: 10px; padding: 2px 4px; }
QPushButton:pressed { background: #9fc5ee; color: #000000; }
QPushButton:checked { background: #ffffff; color: #000000; }
QPushButton:disabled { background: #161616; border-color: #5a5a5a; color: #a0a0a0; }
QPushButton#go { background: #0a7a2f; border-color: #7dffa5; }
QPushButton#go:pressed { background: #7dffa5; }
QPushButton#go:disabled { background: #161616; border-color: #5a5a5a; }
QPushButton#stop { background: #d40000; border: 4px solid #ffffff; }
QPushButton#stop:pressed { background: #ffffff; color: #d40000; }
QTableWidget { background: #000000; border: 2px solid #5a6b7d; gridline-color: #3a4652; }
QHeaderView::section { background: #1c2733; border: none; padding: 4px 6px; }
"""
COLOURS = {"READY": "#7dffa5", "WORKING": "#7dffa5", "STOPPED": "#ff8080", "NEEDS HELP": "#ffd400", "NOT HOMED": "#ffd400"}
STEPS = ("1. Put ONE coin 31 cm from the base, straight ahead.\n2. Press Look at the coin.\n"
         "3. In Move, bring the nozzle down until it touches the middle of the coin.\n"
         "4. Come back here and press Save the touch.")


def button(text, name=""):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setFocusPolicy(Qt.NoFocus)
    b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    return b


def flat(layout, gap=8):
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(gap)
    return layout


class Picture(QWidget):
    """The camera picture, with a ring round the coin being worked on."""

    def __init__(self):
        super().__init__()
        self.pix, self.target, self.label, self.empty = None, None, "", ""
        self.setMinimumSize(280, 180)

    def show_jpeg(self, data):
        self.pix = QPixmap()
        if not data or not self.pix.loadFromData(data, "JPG"):
            self.pix = None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#111820"))
        p.setPen(QColor("#ffffff"))
        if self.pix is None:
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.empty)
            return
        k = min(self.width() / self.pix.width(), self.height() / self.pix.height())
        w, h = self.pix.width() * k, self.pix.height() * k
        x, y = (self.width() - w) / 2, (self.height() - h) / 2
        p.drawPixmap(QRectF(x, y, w, h), self.pix, QRectF(self.pix.rect()))
        if self.target:
            cx, cy, r = x + self.target[0] * k, y + self.target[1] * k, self.target[2] * k + 5
            for col, width in (("#000000", 8), ("#ffd400", 4)):
                p.setPen(QPen(QColor(col), width))
                p.drawEllipse(QRectF(cx - r, cy - r, 2 * r, 2 * r))
        if self.label:
            line = self.fontMetrics().height() * 1.4
            box = QRectF(x, y + h - line, w, line)
            p.fillRect(box, QColor("#000000"))
            p.setPen(QColor("#ffd400"))
            p.drawText(box, Qt.AlignCenter, self.label)


class Ask(QDialog):
    def __init__(self, parent, text, lang):
        super().__init__(parent, Qt.FramelessWindowHint)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 24, 24, 24)
        box.addWidget(QLabel(text, wordWrap=True, alignment=Qt.AlignCenter), 2)
        row = QHBoxLayout()
        row.setSpacing(20)
        for name, fn in (("No", self.reject), ("Yes", self.accept)):
            b = button(t(name, lang))
            b.clicked.connect(fn)
            row.addWidget(b)
        box.addLayout(row, 1)
        for w in self.findChildren(QWidget):
            w.setFont(parent.go.font())
        self.resize(int(parent.width() * 0.75), int(parent.height() * 0.6))


class Window(QWidget):
    def __init__(self, link):
        super().__init__()
        self.link, self.s, self.lang = link, None, "it"
        self._texts, self._lost, self._notice_n, self._rows, self._next = [], 0, None, None, None
        self._bin = 1
        self.setObjectName("root")
        self.setStyleSheet(STYLE)
        self.setWindowTitle("Money Sorter")
        self.setMinimumSize(800, 480)
        self._build()
        self._hide_notice = QTimer(self, singleShot=True, timeout=self.notice.hide)
        for ms, fn in ((40, self._poll), (1000, lambda: self.link.send("ping")), (100, self._jog)):
            QTimer(self, interval=ms, timeout=fn).start()
        self.refresh()

    # --- building -----------------------------------------------------------
    def _say(self, widget, text):
        """Remember a fixed text so that it follows the language."""
        self._texts.append((widget, text))
        return widget

    def _button(self, text, fn=None):
        b = self._say(button(text), text)
        if fn:
            b.clicked.connect(lambda: fn())
        return b

    def _cmd(self, do, **args):
        return lambda: self.link.send(do, **args)

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(8)
        top = QHBoxLayout()
        self.status = QLabel()
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.page_btn = button("")
        self.page_btn.clicked.connect(self._flip)
        top.addWidget(self.status, 1)
        top.addWidget(self.page_btn)
        root.addLayout(top)
        self.notice = QLabel(objectName="notice", wordWrap=True)
        self.notice.hide()
        root.addWidget(self.notice)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._main_page())
        self.pages.addWidget(self._service_page())
        root.addWidget(self.pages, 1)
        self.bar = QWidget()
        bar = flat(QHBoxLayout(self.bar), 12)
        self.go, self.pause, self.stop = button("", "go"), button(""), button("STOP", "stop")
        self.go.clicked.connect(self._go)
        self.pause.clicked.connect(self._pause)
        self.stop.pressed.connect(self._cmd("stop"))           # on touch, not on release
        for b, k in ((self.go, 4), (self.pause, 3), (self.stop, 4)):
            bar.addWidget(b, k)
        root.addWidget(self.bar)

    def _main_page(self):
        page = QWidget()
        row = flat(QHBoxLayout(page), 10)
        self.picture = Picture()
        row.addWidget(self.picture, 11)
        right = QVBoxLayout()
        self.table = QTableWidget(0, 3)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setVerticalScrollMode(QTableWidget.ScrollPerPixel)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.total = QLabel(wordWrap=True, alignment=Qt.AlignRight | Qt.AlignVCenter)
        right.addWidget(self.table, 1)
        right.addWidget(self.total)
        row.addLayout(right, 10)
        return page

    def _service_page(self):
        page = QWidget()
        row = flat(QHBoxLayout(page), 12)
        column = QVBoxLayout()
        self.tabs = QStackedWidget()
        for i, (name, build) in enumerate((("Move", self._move_tab), ("Bins", self._bins_tab),
                                           ("Calibrate", self._calibrate_tab), ("System", self._system_tab))):
            b = self._button(name, lambda i=i: self.tabs.setCurrentIndex(i))
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setChecked(i == 0)
            column.addWidget(b)
            self.tabs.addWidget(build())
        row.addLayout(column, 2)
        row.addWidget(self.tabs, 7)
        return page

    def _move_tab(self):
        w = QWidget()
        g = flat(QGridLayout(w))
        self._jogs, self._tool_jogs = [], []
        for i, (name, axis, sign) in enumerate((("Out", "out", 1), ("Left", "side", 1), ("Up", "up", 1), ("In", "out", -1),
                                                ("Right", "side", -1), ("Down", "up", -1))):
            b = self._button(name)
            g.addWidget(b, i // 3, i % 3)
            self._jogs.append((b, axis, sign))
            self._tool_jogs.append(b)
        for i, name in enumerate(("Base", "Shoulder", "Elbow")):
            pair = QHBoxLayout()
            for sign in (-1, 1):
                b = button("−" if sign < 0 else "+")
                pair.addWidget(b)
                self._jogs.append((b, name.lower(), sign))
            g.addWidget(self._say(QLabel(name, alignment=Qt.AlignCenter), name), 2, i)
            g.addLayout(pair, 3, i)
        self.move_hint = QLabel(wordWrap=True, alignment=Qt.AlignCenter)
        g.addWidget(self.move_hint, 4, 0, 1, 3)
        for r in (0, 1, 3):
            g.setRowStretch(r, 1)
        return w

    def _bins_tab(self):
        w = QWidget()
        box = flat(QVBoxLayout(w))
        g = flat(QGridLayout())
        self._bin_buttons = {}
        for i, b in enumerate((1, 2, 3, 4, 5, 6, 7, 8, 0)):
            btn = button("")
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.setChecked(b == self._bin)
            btn.clicked.connect(lambda _=False, b=b: setattr(self, "_bin", b))
            g.addWidget(btn, i // 3, i % 3)
            self._bin_buttons[b] = btn
        box.addLayout(g, 3)
        row = QHBoxLayout()
        self.bin_go = self._button("Go there", lambda: self.link.send("go_bin", bin=self._bin))
        self.bin_save = self._button("Save this position", lambda: self.link.send("save_bin", bin=self._bin))
        row.addWidget(self.bin_go)
        row.addWidget(self.bin_save)
        box.addLayout(row, 1)
        return w

    def _calibrate_tab(self):
        w = QWidget()
        box = flat(QVBoxLayout(w))
        box.addWidget(self._say(QLabel(STEPS, wordWrap=True), STEPS), 3)
        self.cal_state = QLabel()
        box.addWidget(self.cal_state)
        row = QHBoxLayout()
        self.cal_look = self._button("Look at the coin", self._cmd("calibrate_look"))
        self.cal_touch = self._button("Save the touch", self._cmd("calibrate_touch"))
        row.addWidget(self.cal_look)
        row.addWidget(self.cal_touch)
        box.addLayout(row, 1)
        return w

    def _system_tab(self):
        w = QWidget()
        box = flat(QVBoxLayout(w))
        g = flat(QGridLayout())
        self.sys_home = self._button("Home the arm", self._cmd("home"))
        self.sys_look = self._button("Go to the looking place", self._cmd("go_look"))
        self.sys_pump = self._button("Test the pump", self._cmd("pump", on=True))
        self.sys_count = self._button("Count only", self._count_only)
        self.sys_new = self._button("New count", self._sure("Set all counts to zero? Do this when the bins are empty.",
                                                            "new_count"))
        self.sys_restart = self._button("Restart", self._sure("Restart the machine?", "system", what="reboot"))
        self.sys_off = self._button("Power off", self._sure("Switch the machine off?", "system", what="poweroff"))
        for i, b in enumerate((self.sys_home, self.sys_look, self.sys_pump, self.sys_count, self.sys_new,
                               self._button("Italiano", self._language), self.sys_restart, self.sys_off)):
            g.addWidget(b, i // 2, i % 2)
        box.addLayout(g, 1)
        self.info = QLabel(wordWrap=True)
        box.addWidget(self.info)
        return w

    # --- actions ------------------------------------------------------------
    def _flip(self):
        self.pages.setCurrentIndex(1 - self.pages.currentIndex())
        self.refresh()

    def _sure(self, question, do, **args):
        def ask():
            if Ask(self, t(question, self.lang), self.lang).exec():
                self.link.send(do, **args)
        return ask

    def _language(self):
        self.link.send("language", value="en" if self.lang == "it" else "it")

    def _count_only(self):
        self.link.send("start", mode="count")
        self.pages.setCurrentIndex(0)

    def _go(self):
        if self._next:
            self.link.send(self._next[1], **self._next[2])

    def _pause(self):
        self.link.send("resume" if self.s and (self.s["waiting"] or self.s["pausing"]) else "pause")

    def _jog(self):
        """Repeat while a button is held; the machine stops the arm by itself when this ends."""
        for b, axis, sign in self._jogs:
            if b.isDown() and b.isEnabled() and b.isVisible():
                self.link.send("jog", **{axis: sign})
                return

    # --- showing ------------------------------------------------------------
    def _poll(self):
        if self.link.poll():
            was, self.s = self.s, self.link.state
            self.refresh()
            if was and self.s and was["running"] and not self.s["running"] and self.s["message"] not in ("", "stopped"):
                self.tell(self.s["message"], self.s["message"] != "done")

    def _step(self):
        """(status line, the one next action: text, command, arguments)."""
        s = self.s
        if s is None:
            return "STARTING", None
        if s["estopped"]:
            return "STOPPED", ("MOTORS ON", "enable", {})
        if s["running"]:
            if s["waiting"]:
                return "PAUSED" if s["message"] == "paused" else "NEEDS HELP", None
            return "PAUSING" if s["pausing"] else "WORKING", None
        if s["task"]:
            return "MOVING", None
        if not s["homed"]:
            return "NOT HOMED", ("HOME", "home", {})
        return "READY", ("START", "start", {"mode": "sort"}) if s["pump"] else ("COUNT", "start", {"mode": "count"})

    def tell(self, text, bad):
        self.notice.setText(t(text, self.lang))
        self.notice.setProperty("bad", "true" if bad else "false")
        self.notice.style().polish(self.notice)
        self.notice.show()
        self._hide_notice.start(9000 if bad else 5000)

    def refresh(self):
        s = self.s
        if s and s["language"] != self.lang:
            self.lang, self._rows = s["language"], None

        def tr(x):
            return t(x, self.lang)
        for w, text in self._texts:
            if w.text() != tr(text):
                w.setText(tr(text))
        if self.link.lost != self._lost:
            self._lost, self._notice_n = self.link.lost, None
            self.tell("the control program stopped: starting it again", True)
        head, self._next = self._step()
        self.status.setText(tr(head) + (": " + tr(s["phase"]) if head == "WORKING" else ""))
        self.status.setStyleSheet(f"color: {COLOURS.get(head, '#ffffff')};")
        self.page_btn.setText(tr("SERVICE" if self.pages.currentIndex() == 0 else "BACK"))
        self.go.setText(tr(self._next[0] if self._next else "START"))
        self.go.setEnabled(self._next is not None)
        self.pause.setText(tr("RESUME" if s and (s["waiting"] or s["pausing"]) else "PAUSE"))
        self.pause.setEnabled(bool(s and s["running"]))
        if s is None:
            self.picture.empty, self.picture.target, self.picture.label = tr("STARTING"), None, ""
            self.picture.show_jpeg(None)
            self._enable_service(False, False)
            return
        if s["waiting"] and s["message"] != "paused":                     # stays as long as the machine waits
            self.tell(s["message"], True)
        elif s["notice"]["n"] != self._notice_n:
            self._notice_n = s["notice"]["n"]
            if s["notice"]["text"]:
                self.tell(s["notice"]["text"], s["notice"]["bad"])
        self.picture.empty = tr("camera not ready") + (f"\n{s['camera']['error']}" if s["camera"]["error"] else "")
        self.picture.target, self.picture.label = s["target"], s["current"] or ""
        self.picture.show_jpeg(self.link.picture if s["camera"]["ok"] else None)
        self._show_count(s, tr)
        self._show_service(s, tr)

    def _show_count(self, s, tr):
        rows = [(tr("Reject") if r["bin"] == 0 else str(r["bin"] or "–"), r["label"], str(r["count"])) for r in s["rows"]]
        if s["rejected"]:
            rows.append((tr("Reject"), tr("Rejected"), str(s["rejected"])))
        if rows == self._rows:
            return
        self._rows = rows
        self.table.setHorizontalHeaderLabels([tr("Bin"), tr("Coin"), tr("Count")])
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                item = QTableWidgetItem(text)
                item.setTextAlignment((Qt.AlignLeft if j == 1 else Qt.AlignCenter) | Qt.AlignVCenter)
                self.table.setItem(i, j, item)
        self.total.setText(tr("TOTAL") + "  " + "   ".join(f"{c}\u00a0{v}" for c, v in s["totals"].items())
                           if s["totals"] else tr("No coins yet"))

    def _enable_service(self, free, homed):
        for b, _axis, _sign in self._jogs:
            b.setEnabled(free and (homed or b not in self._tool_jogs))
        for b in (self.bin_go, self.bin_save, self.cal_look, self.sys_look, self.sys_count):
            b.setEnabled(free and homed)
        for b in (self.sys_home, self.sys_new, self.sys_restart, self.sys_off, self.sys_pump, self.cal_touch):
            b.setEnabled(free)

    def _show_service(self, s, tr):
        idle = not s["running"] and not s["task"]
        self._enable_service(idle and not s["estopped"], s["homed"])
        for b in (self.sys_new, self.sys_restart, self.sys_off):          # these need no motors
            b.setEnabled(idle)
        self.sys_pump.setEnabled(idle and s["pump"])
        self.cal_touch.setEnabled(idle and s["coin_seen"])
        self.move_hint.setText(tr("Hold a button to move. The arm stops when you let go." if s["homed"] else
                                  "Home the arm to use the arrows"))
        for b, w in self._bin_buttons.items():
            w.setText(f"{b}\n{s['bins'][b] or tr('empty')}" if b else f"0\n{tr('Reject')}")
        self.cal_state.setText(tr("Nozzle calibrated" if s["calibrated"] else "Nozzle not calibrated"))
        cam = s["camera"]["desc"] if s["camera"]["ok"] else tr("not ready")
        x, y, z = s["tip"]
        self.info.setText(f"{tr('Camera')}: {cam}   {tr('Nozzle at')} {x}, {y}, {z} mm")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        k = min(self.width() / 800, self.height() / 480)

        def font(px):
            f = QFont("DejaVu Sans")
            f.setPixelSize(round(px * k))
            f.setBold(True)
            return f
        for w in self.findChildren(QWidget):
            w.setFont(font(20))
        for w, px in ((self.status, 25), (self.go, 25), (self.pause, 25), (self.stop, 34), (self.table, 20), (self.total, 22)):
            w.setFont(font(px))
        self.table.verticalHeader().setDefaultSectionSize(round(38 * k))
        self.page_btn.setFixedSize(round(170 * k), round(48 * k))
        self.bar.setFixedHeight(round(84 * k))
