"""The touchscreen without a display, against a stand-in for the machine process."""
import ast
import os
import re
import tempfile
import threading
import time
import unittest
import unittest.mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
try:
    from PySide6.QtCore import QEvent, QObject, QPointF, Qt, qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication, QMouseEvent

    from moneysort import events, machine, sim
    from moneysort.screen import journal
    from moneysort.screen import text as texts
    from moneysort.screen import window
    from moneysort.screen.host import Host
    from moneysort.screen.host import read as host_read
    from moneysort.screen.link import Link
    from moneysort.screen.text import t
    from moneysort.settings import Settings
    from moneysort.tally import Tally
    WHY = ""
except ImportError as e:
    QGuiApplication, WHY = None, f"THE SCREEN IS NOT TESTED: {e}. It needs PySide6 with QtQuick, and OpenCV"
try:
    from PySide6.QtTest import QTest            # a separate package in Debian: only needed for two fingers at once
except ImportError:
    QTest = None

SIZES = ((1280, 800), (800, 480))
PAGES = ("count", "move", "drop", "calibrate", "test", "teach", "camera", "rates", "system", "log")
WORK = {"running": True, "phase": "picking", "target": (320.0, 240.0, 30.0), "current": "USD 0.25"}
HELP = {"running": True, "waiting": True, "message": "cannot pick this coin: the coin was not picked up"}


class FakeLink:
    def __init__(self, state=None):
        self.state, self.picture, self.photo, self.lost, self.sent = state, None, None, 0, []
        self.crop = None

    def send(self, do, **args):
        if do != "ping":
            self.sent.append((do, args))
        return True

    def poll(self):
        return False


class FakeHost:
    now = {"ip": "192.168.178.123", "name": "money-sorter", "user": "money-sorter", "temp": 52.1, "up": "12d 23h 59m"}

    def close(self):
        pass


def dies(conn, _sim):
    conn.send({"state": "alive"})
    conn.recv()
    os._exit(70)


def money(*coins):
    """The part of the state about the coins, from (currency, amount, count)."""
    return [{"label": f"{c} {a}", "currency": c, "amount": a, "count": n} for c, a, n in coins]


RESULT = {"n": 1, "time": "2026-12-30T14:31:07", "seconds": 13.2, "known": True, "label": "EUR 0.05", "confidence": 0.95,
          "error": None, "mm": 21.3, "distance_mm": 252, "px": 72, "picture": [1280, 720], "light": None, "why": None, "not_sharp": None,
          "asked": True, "guess": None, "sharpness": 25.1, "nozzle_mm": 131.4,
          "answers": [{"label": "EUR 0.05", "confidence": 0.95, "metal": "copper", "read": "5 EURO CENT"}] * 2}


REFUSED = {"known": False, "why": "no coin in circulation has this value", "light": "dark",       # the longest of everything
           "not_sharp": "more than one coin there",
           "answers": [{"label": "CHF 0.20 (out of use)", "confidence": 0.95, "metal": "bimetal, silver centre", "read": "CONFOEDERATIO HELVETICA 20"},
                       {"label": "RUB 0.50 (out of use)", "confidence": 0.8, "metal": "silver", "read": "W" * 80}]}
NOT_MEASURED = {"known": False, "label": None, "guess": "PLN 5", "why": "diameter not measured: raise the arm", "mm": None,
                "distance_mm": None, "light": "dark", "not_sharp": "more than one coin there",
                "answers": [{"label": "PLN 5", "confidence": 0.93, "metal": "bimetal, yellow centre", "read": "5 ZŁOTYCH"}] * 2}
PHOTO = {"asked": False, "known": False, "label": None, "answers": [], "seconds": 9.8}


def tested(**change):
    return {"phase": "idle", "result": {**RESULT, **change}}


MANY = {"rows": money(*((c, a, n) for c in ("CHF", "EUR", "GBP", "JPY", "RUB", "USD")
                        for a, n in (("10000", 1234), ("0.50", 45), ("0.005", 1)))),
        "totals": {"CHF": "1234.50", "EUR": "12842.50", "GBP": "98.70", "JPY": "60000", "RUB": "105", "USD": "4.705"},
        "euro": {"total": "15347.94", "by_currency": {"CHF": "1250.10", "EUR": "12842.50", "USD": "4.27"},
                 "missing": ["GBP", "JPY", "RUB"], "date": "2026-09-30", "old": True}, "unknown": 1031}
MANY["rows"][3]["label"] += " (out of use)"


@unittest.skipIf(QGuiApplication is None, WHY)
class ScreenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.said = []                          # QML reports a broken binding only as a message
        qInstallMessageHandler(lambda _kind, _where, text: self.said.append(text))
        self.addCleanup(qInstallMessageHandler, None)

    def tearDown(self):
        self.assertEqual([m for m in self.said if ".qml" in m], [])

    def make(self, size=(1280, 800), **change):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        tally = Tally(os.path.join(d.name, "t"))
        for key in ("EUR:2", "EUR:2", "USD:0.25", "RUB:5"):
            tally.add(key)
        self.real = machine.Machine(sim.rig(), Settings(os.path.join(d.name, "s")), tally, sim.SimRecogniser())
        self.addCleanup(self.real.close)
        self.link = FakeLink({**self.real.state(), "calibrated": True, **change})
        self.w = window.Window(self.link, FakeHost())
        self.ui = self.w.ui
        self.ui.SETTLE_S = 0
        self.w.resize(*size)
        self.w.show()
        self.addCleanup(self.w.shut)
        self.spin()
        return self.w

    def update(self, **change):
        self.link.state = {**self.link.state, **change}
        self.ui.refresh()
        self.spin()

    def spin(self, s=0.02):
        t0 = time.monotonic()
        while True:
            self.app.processEvents()
            if time.monotonic() - t0 >= s:
                return
            time.sleep(0.005)

    # --- looking at the screen ----------------------------------------------
    def items(self, root=None):
        """Everything visible, from the back to the front."""
        for i in (root or self.w.rootObject()).childItems():
            if i.isVisible():
                yield i
                yield from self.items(i)

    def find(self, name, root=None):
        return next((i for i in self.items(root) if i.objectName() == name), None)

    def texts(self, root=None):
        return [i for i in self.items(root) if i.property("truncated") is not None and i.property("text")]

    def key(self, text):
        """The visible button with this text (or sign)."""
        found = [i for i in self.items() if i.property("quiet") is not None and text in (i.property("text"), i.property("sign"))]
        self.assertEqual(len(found), 1, (text, len(found)))
        return found[0]

    def shown(self, name):
        i = self.find(name)
        return i and i.property("text")

    def box(self, item):
        a = item.mapToScene(QPointF(0, 0))
        return a.x(), a.y(), a.x() + item.width(), a.y() + item.height()

    # --- a finger -----------------------------------------------------------
    def mouse(self, kind, p, held):
        button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
        e = QMouseEvent(kind, p, self.w.mapToGlobal(p), button, held, Qt.NoModifier)
        e.setTimestamp(int(time.monotonic() * 1000))
        self.app.sendEvent(self.w, e)
        self.spin(0)

    def middle(self, item):
        return item.mapToScene(QPointF(item.width() / 2, item.height() / 2))

    def press(self, item):
        self.mouse(QEvent.MouseButtonPress, self.middle(item), Qt.LeftButton)

    def slide(self, p):
        self.mouse(QEvent.MouseMove, p, Qt.LeftButton)

    def release(self, item):
        self.mouse(QEvent.MouseButtonRelease, self.middle(item), Qt.NoButton)

    def tap(self, item):
        self.press(item)
        self.release(item)

    # --- commands -----------------------------------------------------------
    def test_the_bright_button_is_always_the_next_step(self):
        self.make(estopped=True, homed=False)
        action = self.find("action")
        for change, text, sent in (({}, "Accendi motori", ("enable", {})), ({"estopped": False}, "Azzera", ("home", {})),
                                   ({"homed": True}, "Avvia", ("start", {"mode": "count"}))):
            self.update(**change)
            self.assertEqual((action.property("text"), action.property("bright")), (text, True))
            self.tap(action)
            self.assertEqual(self.link.sent[-1], sent)

    def test_a_second_tap_does_not_hit_the_next_meaning(self):
        self.make(estopped=True)
        self.ui.SETTLE_S = 0.2
        self.spin(0.25)
        action = self.find("action")
        self.tap(action)
        self.update(estopped=False, homed=False)                # the button now says Home
        self.tap(action)
        self.press(action)
        self.update(homed=True)                                 # and changes again under the finger
        self.spin(0.25)
        self.release(action)
        self.assertEqual(self.link.sent, [("enable", {})])

    def test_stop_acts_on_touch_in_every_state_and_page(self):
        self.make()
        places = set()
        for change in ({}, WORK, HELP, {"estopped": True}, {"running": False, "task": "homing"}, None):
            if change is None:
                self.link.state = None                          # even before the first state arrives
                self.ui.refresh()
            else:
                self.update(**change)
            for page in PAGES:
                for over in (None, self.ui.toggleMenu, lambda: self.ui.ask("poweroff")):
                    self.ui.open(page)
                    if over:
                        over()
                    stop = self.find("stop")
                    places.add(self.box(stop))
                    self.link.sent.clear()
                    self.press(stop)
                    self.assertEqual(self.link.sent, [("stop", {})], (change, page))
                    self.release(stop)
        self.assertEqual(places, {(880, 660, 1280, 800)})
        self.assertIsNone(self.find("ask"))                     # a stop also takes the question away

    def test_pause_and_resume(self):
        self.make(running=True, phase="photo")
        action = self.find("action")
        self.assertEqual(self.shown("line"), "Fotografo")
        self.tap(action)
        self.update(**HELP)
        self.assertEqual((action.property("text"), self.shown("state")), ("Riprendi", "Serve aiuto"))
        self.assertEqual((self.shown("bannerTitle"), self.shown("bannerText")),
                         ("La moneta non è stata presa", "Sposta la moneta, poi premi Riprendi."))
        self.tap(self.find("banner"))
        self.assertIsNotNone(self.find("banner"))               # it stays as long as the machine waits
        self.tap(action)
        self.assertEqual([c for c, _ in self.link.sent], ["pause", "resume"])
        self.update(waiting=True, message="paused")
        self.assertEqual((self.shown("state"), self.find("banner")), ("In pausa", None))

    def test_moves_only_while_held(self):
        self.make()
        self.ui.open("move")
        for speed, step in (("fine", 1), ("fast", 0)):
            self.tap(self.find("speed-" + speed))
            jog = ("jog", {"speed": speed, "out": 1})
            b = self.key("Avanti")
            self.link.sent.clear()
            self.press(b)
            self.spin(0.75)
            self.assertEqual(self.link.sent.count(("nudge", {"out": 1})), step)
            self.assertGreaterEqual(self.link.sent.count(jog), 3)   # repeated, or the machine stops the arm
            self.release(b)
            self.assertEqual(self.link.sent[-1], ("jog", {}))       # no waiting for the dead-man
        self.link.sent.clear()
        self.spin(0.25)
        self.assertEqual(self.link.sent, [])

    def test_a_tap_at_the_fine_speed_is_one_step(self):
        self.make()
        self.ui.open("move")
        self.spin()
        self.assertEqual([self.find("speed-" + n).property("chosen") for n in ("fine", "fast")], [True, False])
        for _ in range(2):
            self.link.sent.clear()
            self.press(self.key("Su"))
            self.spin(0.12)
            self.release(self.key("Su"))
            self.assertEqual(self.link.sent, [("nudge", {"up": 1}), ("jog", {})])
        self.tap(self.find("speed-fast"))
        self.assertEqual([self.find("speed-" + n).property("chosen") for n in ("fine", "fast")], [False, True])
        self.ui.open("count")
        self.ui.open("move")
        self.assertEqual(self.ui.view["speed"], "fast")
        self.assertEqual(window.Screen(self.link, FakeHost()).speed, "fine")    # a new start is always fine

    def test_movement_ends_when_the_button_is_lost(self):
        self.make()
        self.ui.setSpeed("fast")

        def slide_off():
            self.slide(QPointF(300, 300))
            self.slide(self.middle(self.key("Avanti")))         # coming back does not start it again
        for name, lose in (("slide", slide_off), ("page", lambda: self.ui.open("count")), ("menu", self.ui.toggleMenu),
                           ("stop", self.ui.stop), ("work", lambda: self.update(**WORK)),
                           ("stopped", lambda: self.update(estopped=True)), ("no focus", self.ui.released.emit),
                           ("machine lost", lambda: (setattr(self.link, "state", None), self.ui.refresh()))):
            self.update(**self.real.state())
            self.ui.open("move")
            self.spin()
            b = self.key("Avanti")
            self.press(b)
            self.assertIn(("jog", {"speed": "fast", "out": 1}), self.link.sent, name)
            lose()
            self.link.sent.clear()
            self.spin(0.25)
            self.assertEqual(self.link.sent, [], name)
            self.release(b)

    @unittest.skipIf(QTest is None, "Qt's test module is not installed")
    def test_stop_works_with_another_finger_on_the_screen(self):
        self.make()
        self.ui.open("move")
        self.spin()
        finger = QTest.createTouchDevice()
        one, two = self.middle(self.key("Avanti")).toPoint(), self.middle(self.find("stop")).toPoint()
        QTest.touchEvent(self.w, finger).press(0, one, self.w).commit()
        self.spin(0.15)
        self.assertIn(("nudge", {"out": 1}), self.link.sent)
        other = self.middle(self.key("Su")).toPoint()           # a second direction is ignored
        QTest.touchEvent(self.w, finger).stationary(0).press(1, other, self.w).commit()
        self.spin(0.15)
        self.assertFalse([c for c in self.link.sent if "up" in c[1]])
        QTest.touchEvent(self.w, finger).stationary(0).stationary(1).press(2, two, self.w).commit()
        self.assertEqual(self.link.sent[-1], ("stop", {}))
        self.spin(0.25)
        self.assertEqual(self.link.sent[-1], ("stop", {}))      # and the held button is dead

    def test_every_service_button(self):
        self.make(pump=True, coin_seen=True)
        for page, text, sent in (
                ("drop", "Vai al deposito", ("go_drop", {})), ("drop", "Salva posizione", ("save_drop", {})),
                ("calibrate", "Guarda la moneta", ("calibrate_look", {})),
                ("calibrate", "Salva il contatto", ("calibrate_touch", {})),
                ("test", "Prova", ("test_coin", {})), ("test", "Avvicina", ("approach", {})),
                ("system", "Azzera il braccio", ("home", {})), ("system", "Vai sopra il mucchio", ("go_look", {})),
                ("system", "Prova la pompa", ("pump", {"on": True})), ("system", "English", ("language", {"value": "en"})),
                ("rates", "No", ("rates_download", {"on": False})), ("rates", "Sì", ("rates_download", {"on": True}))):
            self.ui.open(page)
            self.spin()
            self.tap(self.key(text))
            self.assertEqual(self.link.sent[-1], sent)
        for sign, way in (("minus", -1), ("plus", 1)):
            self.ui.open("move")
            self.spin()
            keys = [i for i in self.items() if i.property("sign") == sign and i.property("axis")]
            for b, axis in zip(keys, ("base", "shoulder", "elbow")):
                self.press(b)
                self.assertEqual(self.link.sent[-1], ("nudge", {axis: way}))
                self.release(b)

    def test_everything_sent_is_a_command_of_the_machine(self):
        qml = self.sources()
        sent = set(re.findall(r'ui\.send\("(\w+)"', qml)) | {a[3] for a in window.ASK.values()}
        sent |= {"stop", "enable", "home", "start", "pause", "resume", "jog", "nudge", "language"}
        self.assertGreater(len(sent), 14)
        for do in sent:
            self.assertTrue(hasattr(machine.Machine, "_do_" + do), do)

    def test_service_is_locked_while_working(self):
        self.make(pump=True, coin_seen=True)
        for change in (WORK, {**WORK, "running": False, "task": "homing"}):
            self.update(**change)
            for page in ("move", "drop", "calibrate", "test", "system"):
                self.ui.open(page)
                self.spin()
                self.link.sent.clear()
                side = [i for i in self.items(self.find("page-" + page)) if i.property("quiet") is not None]
                self.assertGreater(len(side), 1)
                for b in side:
                    if b.property("text") not in ("English", "Indietro"):
                        self.assertFalse(b.property("on"), b.property("text"))
                        self.tap(b)
                self.assertEqual(self.link.sent, [], page)
                self.assertTrue(any("Bloccato" in x.property("text") for x in self.texts()), page)

    def test_asks_before_what_cannot_be_undone(self):
        self.make()
        for text, sent in (("Nuovo conteggio", ("new_count", {})), ("Riavvia", ("system", {"what": "reboot"})),
                           ("Spegni", ("system", {"what": "poweroff"}))):
            for answer in ("no", "yes"):
                self.ui.open("system")
                self.spin()
                self.link.sent.clear()
                self.tap(self.key(text))
                self.assertEqual(self.link.sent, [])
                self.assertFalse(self.find("action").property("on"))
                self.tap(self.find(answer))
                self.assertEqual(self.link.sent, [sent] if answer == "yes" else [])
                self.assertIsNone(self.find("ask"))

    def test_switch_off_from_the_menu(self):
        self.make()
        self.tap(self.find("menuKey"))
        off = self.find("menu-poweroff")
        self.assertEqual(off.property("text"), "Spegni")
        x, y, x2, y2 = self.box(off)
        for page in PAGES:                                              # covers no other button
            a, b, a2, b2 = self.box(self.find("menu-" + page))
            self.assertTrue(x2 <= a or a2 <= x or y2 <= b or b2 <= y, page)
        for answer, sent in (("no", []), ("yes", [("system", {"what": "poweroff"})])):
            self.link.sent.clear()
            self.tap(self.find("menu-poweroff"))
            self.assertEqual(self.link.sent, [])
            self.tap(self.find(answer))
            self.assertEqual(self.link.sent, sent)

    def test_menu_opens_every_page(self):
        self.make()
        for page in (*PAGES[1:], "count"):
            self.tap(self.find("menuKey"))
            self.tap(self.find("menu-" + page))
            self.assertIsNone(self.find("menu"))
            self.assertEqual([p for p in PAGES if self.find("page-" + p)], [page])
        self.ui.open("system")
        self.tap(self.find("menuKey"))
        x, y, _x, y2 = self.box(self.find("menu-count"))
        p = QPointF(x + 20, y2 + 4)                             # between two buttons, above a button of the page behind
        self.mouse(QEvent.MouseButtonPress, p, Qt.LeftButton)
        self.mouse(QEvent.MouseButtonRelease, p, Qt.NoButton)
        self.assertEqual(self.link.sent, [])

    # --- money --------------------------------------------------------------
    def figures(self, name):
        return [i.property("value") for i in self.items() if i.objectName() == name]

    def test_counts_and_totals(self):
        self.make(unknown=3, euro={"total": "4.23", "by_currency": {"EUR": "4.00", "USD": "0.23"}, "missing": ["RUB"],
                                   "date": "2026-12-30", "old": False})
        self.assertEqual((self.figures("total"), self.figures("currency")), (["4,23"], ["4", "5", "0,25"]))
        self.assertEqual(self.figures("coin"), ["2", "5", "0,25"])
        self.assertEqual([i.property("text") for i in self.items() if i.objectName() == "count"], ["2", "1", "1"])
        self.assertEqual([i.property("text") for i in self.items() if i.objectName() == "sum"], ["4", "3"])
        self.assertEqual((self.shown("when"), self.shown("missing")), ("Cambi del 30 dic 2026", "Senza cambio: RUB"))
        self.assertIn("Totale parziale in euro", [i.property("text") for i in self.texts()])
        self.update(euro={"total": None, "by_currency": {}, "missing": ["RUB", "USD"], "date": "2026-11-02", "old": True})
        self.assertEqual((self.figures("total"), self.shown("when")), (["–"], "Cambi vecchi: 2 nov 2026"))

    def test_money_stands_on_its_decimal_line(self):
        for size in SIZES:
            self.make(size, **MANY)
            lines = {round(i.mapToScene(QPointF(0, 0)).x()) for i in self.items()
                     if i.objectName() in ("total", "coin")}
            self.assertEqual(len(lines), 1, lines)
            lines = {round(i.mapToScene(QPointF(0, 0)).x()) for i in self.items() if i.objectName() == "currency"}
            self.assertEqual(len(lines), 1, lines)

    def test_a_long_list_scrolls_by_finger_and_by_button(self):
        self.make(**MANY)
        flick = self.find("list", self.find("money"))
        more = self.find("more", self.find("money"))
        self.assertEqual(more.property("text"), "Altre monete")
        p = self.middle(flick)
        self.mouse(QEvent.MouseButtonPress, p, Qt.LeftButton)
        for dy in range(10, 130, 10):
            self.slide(p - QPointF(0, dy))
            self.spin(0.02)
        self.assertGreater(flick.property("contentY"), 50)
        self.mouse(QEvent.MouseButtonRelease, p - QPointF(0, 120), Qt.NoButton)
        self.spin(0.1)
        for _ in range(9):
            if more.property("text") != "Altre monete":
                break
            self.tap(more)
        at = flick.property("contentY")
        self.assertAlmostEqual(at, flick.property("contentHeight") - flick.height(), delta=2)
        self.update(unknown=1032)                               # a new coin does not move the list
        self.assertEqual(flick.property("contentY"), at)
        self.tap(more)
        self.assertEqual(flick.property("contentY"), 0)
        self.update(rows=money(("EUR", "2", 1)), totals={"EUR": "2"})
        self.assertIsNone(self.find("more"))

    @unittest.skipIf(QTest is None, "Qt's test module is not installed")
    def test_dragging_the_rates_chooses_nothing(self):
        many = {f"X{c}X": "5" for c in "ABCDEFGHIJKL"}
        self.make(totals=many, euro={"total": None, "by_currency": {}, "missing": sorted(many), "date": None, "old": False})
        self.ui.open("rates")
        self.spin()
        flick, finger = self.find("list"), QTest.createTouchDevice()
        code, p = self.find("page-rates").property("current"), self.middle(self.find("rate-XDX")).toPoint()
        QTest.touchEvent(self.w, finger).press(0, p, self.w).commit()
        for _ in range(12):
            p.setY(p.y() - 10)
            QTest.touchEvent(self.w, finger).move(0, p, self.w).commit()
            self.spin(0.02)
        QTest.touchEvent(self.w, finger).release(0, p, self.w).commit()
        self.assertGreater(flick.property("contentY"), 50)
        self.assertEqual(self.find("page-rates").property("current"), code)

    def test_typing_a_rate(self):
        self.make(euro={"total": "4.23", "by_currency": {"EUR": "4.00", "USD": "0.23"}, "missing": ["RUB"],
                        "date": "2026-12-30", "old": False})
        self.ui.open("rates")
        self.spin()
        save = self.find("saveRate")
        self.assertFalse(save.property("on"))
        for k in ("9", "1", ".", ".", "5", "0", "back"):        # the currency without a rate is ready to type
            self.tap(self.find("pad-" + k))
        self.assertEqual(self.shown("typed"), "91,5")
        self.tap(save)
        self.assertEqual(self.link.sent, [("save_rate", {"currency": "RUB", "value": "91.5"})])
        self.tap(self.find("rate-USD"))
        self.tap(self.find("pad-."))
        self.assertFalse(save.property("on"))                   # zero is no rate
        self.tap(self.find("pad-9"))
        self.tap(save)
        self.assertEqual(self.link.sent[-1], ("save_rate", {"currency": "USD", "value": "0.9"}))
        self.real.do({"do": "save_rate", "currency": "USD", "value": "0.9"})
        self.assertFalse(self.real.state()["notice"]["bad"])

    # --- messages -----------------------------------------------------------
    def test_messages(self):
        self.make()
        self.assertIsNone(self.find("banner"))
        self.update(notice={"n": 5, "text": "the arm is home", "bad": False})
        self.assertEqual(self.shown("bannerTitle"), "Braccio azzerato")
        self.tap(self.find("banner"))
        self.assertIsNone(self.find("banner"))
        self.update(notice={"n": 6, "text": "home the arm first", "bad": True})
        self.assertEqual(self.find("banner").property("color").name(), "#ffc61a")
        self.update(notice={"n": 7, "text": "stopped: motors off", "bad": True}, estopped=True)
        self.assertEqual((self.find("banner"), self.shown("line")), (None, "Motori spenti"))    # not a fault
        self.update(camera={"ok": False, "error": "gone", "desc": None})
        self.assertEqual(self.shown("bannerTitle"), "Fotocamera non pronta")
        self.link.state, self.link.lost = None, 1
        self.ui.refresh()
        self.assertEqual((self.shown("state"), self.shown("bannerTitle")),
                         ("Avvio in corso", "Il programma di controllo si è fermato: lo riavvio"))

    def test_an_error_that_ended_the_job_stays(self):
        self.make(**WORK)
        self.ui.s = self.link.state
        self.link.state = {**self.link.state, "running": False, "target": None, "message": "error: no room to move"}
        self.link.poll = lambda: True
        self.ui._poll()
        del self.link.poll
        self.assertEqual(self.shown("bannerTitle"), "Errore: Non c'è spazio per muoversi")
        self.tap(self.find("action"))
        self.assertIsNone(self.find("banner"))

    def test_withdrawn_coins_and_a_missing_drop_place(self):
        self.make(pump=True, drop_taught=False, rows=[{"label": "GBP 1 (out of use)", "currency": "GBP", "amount": "1",
                                                      "count": 2}], totals={"GBP": "2"})
        self.assertEqual(self.shown("line"), "Deposito da salvare")
        self.assertIn("fuori corso", [i.property("text") for i in self.texts()])

    def test_picture_ring_and_name(self):
        self.make()
        self.link.picture = self.real.rig.camera.jpeg()
        self.ui._show_picture()
        self.update(**WORK)
        img, ring, name = self.find("camera"), self.find("ring"), self.find("coinName")
        self.assertEqual((self.ui.pictureWidth, img.width()), (640, 536))
        self.assertAlmostEqual(img.height(), 402, delta=1)            # nothing cut off, nothing stretched
        self.assertAlmostEqual(ring.x(), 268, delta=2)
        self.assertEqual(name.property("text"), "USD 0,25")
        self.assertGreater(name.x(), ring.x())
        self.update(target=(630.0, 5.0, 30.0))                  # near the edge the name goes to the other side
        self.assertLess(name.x() + name.width(), ring.x())
        self.assertGreaterEqual(name.y(), 0)
        self.update(current="?", target=None)
        self.assertEqual((self.shown("coinName"), self.find("ring")), ("Non riconosciuta", None))
        self.assertFalse(self.w.grabWindow().isNull())

    def test_a_target_without_a_picture_draws_no_giant_ring(self):
        self.make(**WORK)                                       # it once took seconds to paint, and froze the screen
        ring = self.w.rootObject().findChild(QObject, "ring")
        self.assertLess(ring.property("r"), 100)

    def test_the_picture_never_flickers(self):
        """One picture for the whole program: opening the menu or a page neither rebuilds, reloads, blanks nor fades it."""
        self.make()
        self.link.picture = self.real.rig.camera.jpeg()
        self.ui._show_picture()
        self.spin(0.2)
        img = self.find("camera")
        gone, source = [], img.property("source")
        img.destroyed.connect(lambda: gone.append(1))
        spot = [int(v) for v in self.middle(img).toTuple()]
        normal = self.w.grabWindow().pixelColor(*spot)
        menu = self.ui.toggleMenu
        for step in (menu, menu, *(lambda p=p: self.ui.open(p) for p in ("move", "drop", "calibrate", "test", "count")), menu,
                     lambda: self.ui.open("move"), lambda: self.ui.open("system"), lambda: self.ui.open("count"),
                     lambda: self.ui.open("rates"), menu, lambda: self.ui.open("move"), lambda: self.ui.open("log"),
                     lambda: self.ui.open("count")):
            step()
            t0 = time.monotonic()
            while time.monotonic() - t0 < 0.16:                 # longer than a fade
                if self.ui.page in ("system", "rates", "log"):
                    self.assertIsNone(self.find("camera"))
                else:                                           # there from the very first frame
                    self.assertEqual(self.w.grabWindow().pixelColor(*spot), normal, (self.ui.page, self.ui.menu))
                self.app.processEvents()
        self.assertEqual((gone, img.property("source")), ([], source))
        self.assertEqual(sum(i.objectName() == "camera" for i in self.items()), 1)
        n = self.ui.pictureWidth
        self.link.picture = None                                # a frame that did not come: the last one stays
        self.ui._show_picture()
        self.assertEqual((self.ui.pictureWidth, img.isVisible()), (n, True))
        self.link.state = {**self.link.state, "camera": {"ok": False, "error": "gone", "desc": None}}
        self.link.poll = lambda: True                           # but a dead camera shows no old picture
        self.ui._poll()
        del self.link.poll
        self.assertFalse(img.isVisible())

    def pi(self):
        return [i.property("text") for i in self.items() if i.objectName() == "pi"]

    def test_the_computer_on_the_main_page(self):
        self.make()
        self.assertEqual(self.pi(), ["IP 192.168.178.123", "52 °C, acceso da 12g 23h", "Nome money-sorter",
                                     "Utente money-sorter"])
        self.ui.host.now = {**FakeHost.now, "ip": "", "temp": None, "up": "0h 5m"}
        self.ui._tick()
        self.assertEqual(self.pi()[:2], ["Nessuna rete", "acceso da 0h 5m"])
        self.update(language="en")
        self.assertEqual(self.pi(), ["No network", "on for 0h 5m", "Name money-sorter", "User money-sorter"])
        self.ui.open("move")
        self.assertEqual(self.pi(), [])

    def test_the_computer_is_read_aside_again_and_again(self):
        seen, slow = [], threading.Event()

        def read():
            seen.append(threading.current_thread())
            if len(seen) == 2:
                raise OSError("no sensor")
            if len(seen) == 4:
                slow.wait(5)
            return {"ip": str(len(seen))}
        host = Host(read, 0.01)
        self.addCleanup(host.close)
        self.addCleanup(slow.set)
        t0 = time.monotonic()
        while len(seen) < 4 and time.monotonic() - t0 < 5:
            time.sleep(0.005)
        self.assertEqual(host.now, {"ip": "3"})                 # it survived the error; a slow reading blocks nobody
        self.assertNotIn(threading.current_thread(), seen)
        with unittest.mock.patch("moneysort.screen.host.ip_addr", return_value="?"):
            now = host_read()
        self.assertEqual((now["ip"], set(now)), ("", {"ip", "name", "user", "temp", "up"}))     # nothing secret

    # --- the event log ------------------------------------------------------
    def log(self, *codes, **change):
        """The screen on the log page, with these events: a code, or (code, values)."""
        if not getattr(self, "w", None):
            self.make(**change)
        for c in codes:
            code, v = c if isinstance(c, tuple) else (c, {})
            self.real.events.add(code, **v)
        self.fresh()
        if self.ui.page != "log":
            self.ui.open("log")
        self.read()

    def fresh(self, **change):
        self.assertTrue(self.real.events.flush())
        self.update(events=self.real.events.state(), **change)

    def read(self):
        t0 = time.monotonic()
        self.spin(0.05)
        while (self.ui.journal._asking or not self.ui.journal._loaded) and time.monotonic() - t0 < 5:
            self.spin(0.02)
        self.spin(0.05)

    def words(self):
        """The sentences in the list, from the top."""
        return [i.property("text").replace("\u00a0", " ") for i in sorted((i for i in self.items() if i.objectName() == "words"),
                                                   key=lambda i: self.box(i)[1])]

    def test_the_log_shows_the_newest_first(self):
        self.log(("homing_done", {"seconds": 12.3}), ("recognised", {
            "coin": 3, "currency": "USD", "value": "0.25", "confidence": 95, "seconds": 1.8, "cents": 0.0372}),
            ("setting", {"name": "drop_mm", "old": None, "new": [262.0, 262.0, 120.0]}), ("coin_down", {"coin": 3, "what": "USD 0.25"}))
        self.assertEqual(self.words()[:4], [
            "Moneta 3: depositata, USD 0,25", "Deposito: 262; 262; 120",
            "Moneta 3: USD 0,25, sicura al 95%, 1,8 s, 0,037 cent. USD", "Braccio azzerato in 12,3 s"])
        self.log("network_lost")                                # while it is open
        self.assertEqual(self.words()[0], "Rete persa")
        self.update(language="en")
        self.assertEqual(self.words()[0], "Network lost")

    def test_the_log_filters(self):
        self.log("pump_on", "network_lost", "pump_off")
        self.real.events.alarm("camera_lost")
        self.fresh()
        self.read()
        for name, want, marks in (("alarms", ["Fotocamera scollegata"], ["ALLARME"]), ("warnings", ["Rete persa"], ["AVVISO"])):
            self.tap(self.find("filter-" + name))
            self.read()
            self.assertEqual((self.words(), [i.property("text") for i in self.items() if i.objectName() == "mark"]), (want, marks))
            self.assertEqual([n for n in ("all", "warnings", "alarms") if self.find("filter-" + n).property("chosen")], [name])
        self.tap(self.find("filter-all"))
        self.read()
        self.assertEqual(self.words()[:4], ["Fotocamera scollegata", "Pompa spenta", "Rete persa", "Pompa accesa"])

    def test_alarms_are_confirmed_and_stay_until_they_end(self):
        self.log()
        self.assertFalse(self.find("confirm").property("on"))
        self.assertEqual(self.find("menuKey").property("text"), "Menu")
        self.real.events.alarm("camera_lost")
        self.fresh(camera={"ok": False, "error": "gone", "desc": None})
        self.assertEqual((self.shown("alarmText"), self.shown("alarmNote")[:4]), ("Fotocamera scollegata", "Da: "))
        self.assertIsNone(self.find("banner"))                  # not said twice
        self.assertEqual(self.find("menuKey").property("text"), "Menu (1)")
        self.tap(self.find("confirm"))
        self.assertEqual(self.link.sent[-1], ("ack_alarms", {}))
        self.real.do({"do": "ack_alarms"})
        self.fresh()
        self.assertIn("confermato", self.shown("alarmNote"))
        self.assertFalse(self.find("confirm").property("on"))
        self.real.events.clear("camera_lost")
        self.fresh()
        self.assertIsNone(self.find("alarm"))
        self.read()
        self.assertEqual([i.property("text") for i in self.items() if i.objectName() == "mark"][:3], ["Rientrato", "Confermato", "ALLARME"])
        for code in ("hot", "disk_full", "arm_fault"):
            self.real.events.alarm(code, temp=81, free=0.4)
        self.fresh()
        self.assertEqual(sum(i.objectName() == "alarm" for i in self.items()), 2)
        self.assertTrue(any("Altri allarmi: 1" in i.property("text") for i in self.texts()))

    def test_an_empty_log(self):
        self.log()
        self.tap(self.find("filter-alarms"))
        self.read()
        self.assertEqual((self.words(), self.shown("logNote")), ([], "Nessun evento"))
        for name in ("older", "newest", "dayBack", "dayForward"):
            self.assertFalse(self.find(name).property("on"), name)
        self.update(events={"folder": "/nowhere/at/all", "n": 5, "ok": False, "alarms": []})
        self.read()
        self.assertEqual(self.shown("logNote"), "Nessun evento")
        self.assertTrue(any("Non riesco a salvare" in i.property("text") for i in self.texts()))

    def test_a_busy_log_is_read_a_page_at_a_time_and_stands_still(self):
        self.make()
        with unittest.mock.patch.object(events, "read", wraps=events.read) as asked:
            self.log(*(("coin_seen", {"coin": n}) for n in range(1, 3001)))
            rows = self.ui.journal.rows
            self.assertEqual(rows.rowCount(), journal.PAGE)
            self.assertEqual(self.words()[0], "Moneta 3.000: vista")
            for _ in range(12):
                last = self.words()
                self.tap(self.find("older"))
                self.read()
                self.assertTrue(set(last) & set(self.words()))          # nothing is jumped over
            self.assertTrue(journal.PAGE < rows.rowCount() < 400, rows.rowCount())
            self.assertTrue(all(c.args[3] == journal.PAGE for c in asked.call_args_list))
        before = self.words()
        for n in range(5):
            self.log(("coin_seen", {"coin": 9000 + n}))
            self.assertEqual(self.words(), before)
        self.assertEqual(self.find("newest").property("text"), "Nuovi eventi")
        self.tap(self.find("newest"))
        self.read()
        self.assertEqual((self.words()[0], self.find("newest").property("text")), ("Moneta 9.004: vista", "Torna all'inizio"))
        self.assertEqual(rows.rowCount(), journal.PAGE)
        self.ui.open("count")
        self.assertEqual(rows.rowCount(), 0)

    def test_dragging_the_log(self):
        self.log(*(("coin_seen", {"coin": n}) for n in range(1, 200)))
        row = [i for i in self.items() if i.objectName() == "event"][4]
        p = self.middle(row)
        self.press(row)
        for dy in range(0, 240, 20):
            self.slide(QPointF(p.x(), p.y() - dy))
            self.spin(0.01)
        self.log(("coin_seen", {"coin": 5000}))                 # comes while the finger is on the list
        self.assertNotIn("Moneta 5.000: vista", self.words())
        self.release(row)
        self.spin(0.3)
        self.assertGreater(self.find("list").property("contentY"), 50)
        self.assertEqual(self.link.sent, [])

    def test_choosing_the_day(self):
        self.make()
        folder = self.real.events.folder
        os.makedirs(folder, exist_ok=True)
        for day, code in (("2026-01-05", "pump_on"), ("2026-01-02", "network_lost")):
            with open(os.path.join(folder, day + ".jsonl"), "w") as f:
                f.write('{"t":"%sT10:11:12.000+01:00","level":"info","source":"pump","code":"%s","text":"x","v":{}}\n' % (day, code))
        self.log("pump_off")
        seen = []
        for step in ("dayBack", "dayBack", "dayForward", "dayForward"):
            self.tap(self.find(step))
            self.read()
            seen.append((self.shown("day"), self.words()[0]))
        self.assertEqual(seen, [("5 gen", "Pompa accesa"), ("2 gen", "Rete persa"), ("5 gen", "Pompa accesa"), ("Oggi", "Pompa spenta")])
        self.assertFalse(self.find("dayForward").property("on"))

    def test_every_event_fits_on_its_page(self):
        """Every sentence of the log, with long values, on both screens and in both languages."""
        v = {"why": "the coin is out of reach: move it 30 to 33 cm from the base", "seconds": 1234.5, "coin": 1234, "cents": 0.0372,
             "coins": 12345, "unknown": 123, "currency": "USD", "value": "0.25", "confidence": 95, "button": "Go to the drop place",
             "name": "reject_mm", "old": [-262.1, 262.2, 120.3], "new": [262.0, -262.0, 120.0], "joint": "shoulder", "changes": 123,
             "mode": "colour 640x480@6 (USB2)", "way": ["Out", "Left", "Down"], "what": "USD 0.25", "attempt": 3, "number": 160,
             "site": "ecb", "temp": 85, "free": 0.9, "ip": "192.168.178.123", "last": "2026-12-30T14:31:07.000+01:00", "lost": 1234,
             "version": "ba4cda3", "score": 45, "side": 2, "px": 108, "mm": 25.7, "sharp": 25.1}
        for size in SIZES:
            self.make(size)
            for code in events.EVENTS:
                self.real.events.add(code, **v)
            for code in ("needs_help", "homing_failed", "hot"):
                self.real.events.alarm(code, **v)
            self.log()
            for lang in ("it", "en"):
                self.update(language=lang)
                self.tap(self.find("newest"))
                for _ in range(60):
                    self.read()
                    self.check(*((22, 60) if size[0] == 1280 else (14, 36)), False)
                    for text in self.words():
                        self.assertNotRegex(text, r"[{}\[\]?]")
                    if not self.find("older").property("on"):
                        break
                    self.tap(self.find("older"))
                else:
                    self.fail("no end")
                self.assertGreater(self.ui.journal.rows.rowCount(), len(events.EVENTS))

    # --- readable by somebody who sees poorly -------------------------------
    def states(self):
        """Every page and state worth checking: (name, change, what to open)"""
        for page in PAGES:
            for name, change in (("ready", {}), ("work", WORK), ("off", {"estopped": True, "homed": False}),
                                 ("not homed", {"homed": False, "calibrated": False}), ("many", MANY)):
                yield f"{page} {name}", change, page
        for name, change in (("help", HELP), ("pausing", {"running": True, "pausing": True}),
                             ("paused", {"running": True, "waiting": True, "message": "paused"}),
                             ("homing", {"task": "homing"}), ("moving", {"task": "moving"}),
                             ("calibrating", {"task": "calibrating"}), ("done", {"message": "done"}),
                             ("coin seen", {"coin_seen": True}), ("starting", None)):
            yield name, change, "calibrate" if name == "coin seen" else "count"
        for name, change in (("recognised", {"light": "bright"}),
                             ("longest", {"label": "CHF 0.20 (out of use)", "picture": [1920, 1080], "px": 108}),
                             ("unknown", {"known": False, "mm": None, "distance_mm": None, "light": "dark", "why": "the answers are not sure",
                                          "answers": [None, None]}),
                             ("refused", REFUSED), ("not measured", NOT_MEASURED), ("photo", PHOTO),
                             ("not measured, old", {**NOT_MEASURED, "guess": "CHF 0.20 (out of use)"}),
                             ("photo, not homed", {**PHOTO, "nozzle_mm": None, "mm": None, "distance_mm": None}),
                             ("described", {"known": False, "why": "the answers are not sure",
                                            "answers": [{"label": None, "metal": "bimetal, yellow centre", "read": "5"}, None]}), ("not sharp", {"not_sharp": "the edge is not clear", "light": "dark"}),
                             ("no key", {"known": False, "error": "no recognition key: save it in secrets/deepseek.key",
                                         "light": "dark"}),
                             ("offline", {"known": False, "error": "recognition service not reachable (URLError)"}),
                             ("from samples", {"source": "samples", "score": 0.52, "token": "", "answers": []}),
                             ("token", {"source": "samples", "score": 0.52, "token": "car wash with a long name", "known": False,
                                        "answers": [], "why": "not a coin", "light": "dark", "not_sharp": "more than one coin there"}),
                             ("samples only", {"source": "samples", "score": None, "token": "", "known": False, "answers": [],
                                               "why": "not among the samples"}),
                             ("refused online", {**REFUSED, "source": "online", "score": None, "token": ""})):
            yield f"test {name}", {"test": tested(**change)}, "test"
        yield "test locked", {"test": tested(), "homed": False}, "test"
        for task in ("testing", "approaching"):
            yield task, {"task": task, "test": {"phase": "photo", "result": None}}, "test"
        for phase in ("looking", "centring", "photo", "identifying", "dropping"):
            yield phase, {"running": True, "phase": phase}, "count"
        yield "menu", {}, "menu"
        for a in window.ASK:
            yield a, {}, a

    def go(self, change, where):
        self.link.state = None if change is None else {**self.base, **change}
        self.ui._fault = self.ui._note = None
        self.ui.open(where if where in PAGES else "count")
        if where == "menu":
            self.ui.toggleMenu()
        elif where in window.ASK:
            self.ui.ask(where)
        self.spin(0)

    def test_nothing_is_cut_off_or_too_small(self):
        for size in SIZES:
            self.make(size)
            least, touch = (22, 60) if size[0] == 1280 else (14, 36)
            for lang in ("it", "en"):
                self.base = {**self.link.state, "language": lang} if self.link.state else {**self.base, "language": lang}
                for name, change, where in self.states():
                    self.go(change, where)
                    self.assertEqual((self.w.width(), self.w.height()), size)
                    with self.subTest(size=size, lang=lang, state=name):
                        self.check(least, touch, where in window.ASK or where == "menu")

    def check(self, least, touch, covered):
        w, h, boxes = self.w.width(), self.w.height(), []
        lists = [i for i in self.items() if i.objectName() == "list"]
        for i in self.texts():
            text = i.property("text")
            in_list = next((f for f in lists if f.isAncestorOf(i)), None)
            x0, y0, _x, _y = self.box(i)
            cw, ch = i.property("contentWidth"), i.property("contentHeight")
            self.assertFalse(i.property("truncated"), text)
            self.assertLessEqual(cw, i.width() + 1, text)
            if i.objectName() != "figure":                      # a long sum may shrink to stay on its line
                self.assertGreaterEqual(i.property("font").pixelSize(), least, text)
            if i.objectName() == "keyText":                     # inside its button, with some air
                key = i.parentItem().parentItem()
                self.assertLessEqual(i.property("implicitWidth"), key.width() - 4, text)
            x1, y1 = x0 + cw, y0 + ch
            self.assertGreaterEqual(x0, 0, text)
            self.assertLessEqual(x1, w + 1, text)
            if not in_list:
                self.assertLessEqual(y1, h + 1, text)
                self.assertGreaterEqual(y0, -1, text)
            em = i.property("font").pixelSize()                 # the letters are lower than their line
            boxes.append((x0, y0 + em * 0.25, x1, y1 - em * 0.15, text, in_list))
        if not covered:                                         # nothing lies over anything else
            for n, a in enumerate(boxes):
                for b in boxes[n + 1:]:
                    over = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
                    if a[5] is b[5] and over[0] > 1 and over[1] > 1:
                        self.fail(f"{a[4]!r} and {b[4]!r} overlap by {over}")
        for i in self.items():
            if i.property("quiet") is not None or i.objectName().startswith("rate-") or i.objectName() == "stop":
                x0, y0, x1, y1 = self.box(i)
                self.assertGreaterEqual(min(i.height(), i.width()), touch, i.property("text"))
                self.assertTrue(x0 >= 0 and x1 <= w + 1, i.property("text"))

    # --- test a coin ---------------------------------------------------------
    def test_the_coin_test_shows_photo_answer_and_figures(self):
        self.make(homed=False, estopped=True)
        self.link.picture = self.real.rig.camera.jpeg()
        self.ui._show_picture()
        self.ui.open("test")
        self.spin()
        source = self.find("camera").property("source")
        self.assertFalse(self.key("Avvicina").property("on"))
        self.tap(self.key("Prova"))                             # with the motors off
        self.assertEqual(self.link.sent, [("test_coin", {})])
        self.real.do({"do": "test_coin"})
        self.real._task.join(20)
        self.link.photo = self.real.trial.photo
        self.update(test=self.real.state()["test"])
        self.assertEqual(self.shown("answer"), "2 euro")
        photo = self.find("coinPhoto")
        self.assertEqual((photo.property("sourceSize").width(), photo.width() >= 340), (640, True))
        self.assertEqual(self.find("camera").property("source"), source)        # the camera picture is not touched
        self.assertIsNone(self.find("light"))
        rows = [i.property("text") for i in self.items() if i.objectName() == "testRow"]
        self.assertEqual((rows[0], len(rows)), ("95%", 5))
        self.assertRegex(rows[3], r"^\d+ px, 1280x720$")
        self.tap(self.key("Indietro"))
        self.assertIsNone(self.find("coinPhoto"))
        self.tap(self.key("Indietro"))
        self.assertIsNotNone(self.find("page-count"))
        for change, answer, light in (({"n": 2, "known": False, "light": "dark"}, "Non riconosciuta", "Moneta troppo scura"),
                                      ({"n": 3, "error": "no recognition key: save it in secrets/deepseek.key", "light": "bright"},
                                       "Manca la chiave per il riconoscimento: salvala in secrets/deepseek.key", "Moneta troppo chiara")):
            self.ui.open("test")
            self.update(test=tested(**change))
            self.assertEqual((self.shown("answer"), self.shown("light")), (answer, light))
            self.assertIsNone(self.find("coinPhoto"))           # never the photo of another coin

    def test_a_touch_on_the_photo_switches_to_the_red_edges_and_back(self):
        self.make()
        self.ui.open("test")
        self.real.do({"do": "photo_coin"})                      # Solo foto: the red picture is there too
        self.real._task.join(20)
        self.link.photo = self.real.trial.photo
        self.update(test=self.real.state()["test"])
        photo, touch = self.find("coinPhoto"), self.find("coinTouch")
        seen = lambda: (photo.property("source").toString().split("/")[2], self.shown("tapNote"), self.ui.view["test"]["photo"])
        self.assertEqual(seen(), ("coin", "Tocca: rilievo", 1))
        self.check(22, 60, False)                               # the caption covers no other text
        self.tap(touch)
        self.check(22, 60, False)
        self.assertEqual(seen(), ("relief", "Tocca: foto", 1))
        red = self.ui.reliefs.image.pixelColor
        self.assertTrue(any(red(x, y).red() > 200 and red(x, y).green() < 60 for x in range(0, 640, 4) for y in range(0, 640, 4)))
        self.assertEqual(photo.property("sourceSize").width(), 640)
        self.update()                                           # the screen's tick does not turn it back
        self.assertEqual(seen()[0], "relief")
        self.tap(touch)
        self.assertEqual(seen(), ("coin", "Tocca: rilievo", 1))
        self.tap(touch)
        self.real.do({"do": "photo_coin"})
        self.real._task.join(20)
        self.link.photo = self.real.trial.photo
        self.update(test=self.real.state()["test"])
        self.assertEqual(seen(), ("coin", "Tocca: rilievo", 2))  # a new photo starts plain
        self.assertEqual(self.link.sent, [])                    # touching the picture commands nothing
        self.link.photo = (3, self.link.photo[1], None)         # no red picture: nothing to switch to
        self.update(test=tested(n=3))
        self.assertIsNone(self.find("tapNote"))
        self.assertFalse(self.find("coinTouch").property("enabled"))

    def test_the_coin_test_says_why_not(self):
        self.make()
        self.ui.open("test")
        self.update(test=tested(known=False, label=None, why="no coin in circulation has this value",
                                not_sharp="the edge is not clear",
                                answers=[{"label": "EUR 5", "confidence": 0.8, "metal": "bimetal, yellow centre", "read": "5 EURO"},
                                         {"label": "PLN 5", "confidence": 0.91, "metal": "silver", "read": ""}]))
        self.assertEqual(self.shown("answer"), "Non riconosciuta")
        self.assertEqual(self.shown("why"), "Non esiste una moneta di questo valore")
        self.assertEqual(self.shown("said"), "EUR 5 (80%), centro giallo, “5 EURO”\nPLN 5 (91%), argento")
        self.assertEqual(self.shown("blurred"), "Foto non nitida: il bordo non è chiaro")
        self.update(test=tested(n=2, known=False, why="the answers are not sure", answers=[None, None]))
        self.assertEqual(self.shown("why"), "Le risposte non sono sicure")
        self.assertEqual(self.shown("said"), "non lo so\nnon lo so")
        self.update(test=tested(n=3))
        self.assertEqual((self.shown("why"), self.shown("blurred")), (None, None))
        self.assertEqual(self.shown("said"), "\n".join(["EUR 0,05 (95%), rame, “5 EURO CENT”"] * 2))
        self.update(test=tested(**{**NOT_MEASURED, "n": 4}))
        self.assertEqual((self.shown("answer"), self.shown("why")), ("Non contata: PLN 5", "Diametro non misurato: alza il braccio"))

    def test_only_the_photo(self):
        self.make()
        self.ui.open("test")
        self.spin()
        self.tap(self.key("Solo foto"))
        self.assertEqual(self.link.sent, [("photo_coin", {})])
        self.update(test=tested(**PHOTO))
        self.assertEqual((self.shown("answer"), self.find("said"), self.find("why")), ("Solo foto", None, None))
        rows = [i.property("text") for i in self.items() if i.objectName() == "testRow"]
        self.assertEqual((rows[0], rows[4]), ("25,1", "131,4 mm"))

    def test_the_longest_refusal_stays_above_the_buttons(self):
        for size in SIZES:
            self.make(size)
            self.ui.open("test")
            self.update(test=tested(**REFUSED))
            self.assertLessEqual(self.box(self.find("light"))[3], self.box(self.find("stop"))[1] + 1, size)
            self.update(test=tested(**NOT_MEASURED))
            self.assertLessEqual(self.box(self.find("light"))[3], self.box(self.find("stop"))[1] + 1, size)

    def test_the_coin_test_says_where_the_answer_came_from(self):
        self.make()
        self.ui.open("test")
        self.update(test=tested(source="samples", score=0.524, token="", answers=[]))
        rows = [i.property("text") for i in self.items() if i.objectName() == "testRow"]
        self.assertEqual((self.shown("source"), rows[0], self.shown("answer")), ("Riconosciuta dai campioni", "0,52", "5 centesimi di euro"))
        self.assertIsNone(self.find("said"))
        self.update(test=tested(n=2, source="online", score=None, token=""))
        self.assertEqual(self.shown("source"), "DeepSeek")
        self.update(test=tested(n=3, source="samples", score=0.4, token="token 2", known=False, answers=[], why="not a coin"))
        self.assertEqual(self.shown("answer"), "Non è una moneta: gettone 2")

    # --- teach a coin ---------------------------------------------------------
    def teach(self, **change):
        self.update(teach={**self.link.state["teach"], **change})

    def learn(self, *names):
        for name in names:
            self.tap(self.find("teach-" + name))

    def answered(self, n=1, label=("EUR", "2", True), side="1", why=(), other=None, waiting=False, kept=True, **change):
        self.link.crop = (n, self.real.rig.camera.jpeg())
        self.teach(result={"n": n, "label": list(label), "side": side, "why": list(why), "other": other,
                           "waiting": waiting, "kept": kept}, **change)

    @staticmethod
    def learnt(currency, value, in_use=True, title=None, **sides):
        return {"currency": currency, "value": value, "in_use": in_use, "title": title or f"{currency} {value}",
                "sides": {k[1:]: v for k, v in sides.items()}}

    def test_choosing_a_coin_and_taking_its_photos(self):
        self.make()
        self.teach(coins=[])
        self.ui.open("teach")
        self.spin()
        self.learn("currency-EUR", "value-0.20")
        self.assertIn("0,20", self.ui.view["teach"]["title"])
        self.assertEqual((self.shown("teachCount"), self.shown("note")),
                         ("Foto di questo lato: 0 di 6", "Metti UNA moneta al centro dell'immagine."))
        self.learn("side-2")
        self.tap(self.find("shoot"))
        coin_ = {"currency": "EUR", "value": "0.20", "in_use": True, "side": "2"}
        self.assertEqual(self.link.sent, [("teach", {"what": "photo", **coin_})])
        self.answered(label=("EUR", "0.2", True), side="2", coins=[self.learnt("EUR", "0.2", s2=1)],
                      undo=[["EUR", "0.2", True, "2"]])
        self.assertEqual((self.shown("teachCount"), self.shown("teachAdvice"), self.shown("teachProblem")),
                         ("Foto di questo lato: 1 di 6", "Gira la moneta di un sesto.", None))
        self.assertIsNotNone(self.find("samplePhoto"))

    def test_a_doubtful_photo_is_decided_by_the_operator(self):
        self.make()
        self.teach(coins=[])
        self.ui.open("teach")
        self.spin()
        self.learn("currency-EUR", "value-2")
        self.answered(why=["the photo is not sharp"], other="EUR 1", waiting=True, kept=False)
        self.assertEqual(self.shown("teachProblem"), "Attenzione: la foto non è nitida; la conosco già come EUR 1")
        self.assertIsNone(self.shown("teachAdvice"))
        self.tap(self.find("keep"))
        self.tap(self.find("discard"))
        self.assertEqual(self.link.sent, [("teach", {"what": "keep"}), ("teach", {"what": "discard"})])
        self.answered(n=2, why=["diameter not measured: raise the arm"], kept=False)
        self.assertEqual(self.shown("teachProblem"), "Foto non tenuta: diametro non misurato: alza il braccio")
        self.assertIsNone(self.find("keep"))
        self.learn("side-2")                                    # the answer was about side 1
        self.assertEqual((self.shown("teachProblem"), self.find("samplePhoto")), (None, None))

    def test_another_coin_and_a_token_without_a_keyboard(self):
        self.make()
        self.teach(coins=[self.learnt("TOKEN", "1", False, "token 1", s1=1)])
        self.ui.open("teach")
        self.spin()
        self.learn("another", "letter-I", "letter-T", "letter-L", "codeDone", "digit-5", "digit-0", "digit-0")
        self.assertEqual(self.shown("teachTyped"), "500")
        self.learn("amountDone")
        self.assertEqual(self.ui.view["teach"]["title"], "ITL 500, fuori corso")
        self.tap(self.find("shoot"))
        self.assertEqual(self.link.sent[-1][1], {"what": "photo", "currency": "ITL", "value": "500", "in_use": False, "side": "1"})
        self.tap(self.find("otherCoin"))
        self.learn("another", "token")
        self.assertEqual(self.ui.view["teach"]["title"], "gettone 2")

    def test_learnt_coins_and_deleting_one(self):
        self.make()
        self.teach(coins=[self.learnt("EUR", "2", s1=6, s2=3), self.learnt("TOKEN (car wash)", "1", False, "car wash", s1=1)])
        self.ui.open("teach")
        self.spin()
        self.learn("list", "delete-0")
        self.assertEqual(self.shown("question"), "Cancellare le foto di questa moneta?")
        self.assertIn("EUR 2: 9 foto", [i.property("text") for i in self.texts()])
        self.tap(self.find("no"))
        self.learn("delete-0")
        self.tap(self.find("yes"))
        self.assertEqual(self.link.sent, [("teach", {"what": "forget", "currency": "EUR", "value": "2", "in_use": True})])
        self.learn("more-1")
        self.assertEqual(self.ui.view["teach"]["title"], "car wash")
        self.teach(online=True)
        self.tap(self.find("menuKey"))
        self.tap(self.find("menu-teach"))                       # from the menu it starts anew
        self.learn("online")
        self.assertEqual(self.link.sent[-1], ("teach", {"what": "online", "on": False}))

    def test_every_step_of_teaching_fits(self):
        many = [self.learnt(c, v, s1=12, s2=6) for c in ("CHF", "EUR", "RUB") for v in ("0.5", "1", "2")]
        many.append(self.learnt("TOKEN (a car wash with a long name)", "1", False, "a car wash with a long name", s1=1))
        for size in SIZES:
            self.make(size)
            least, touch = (22, 60) if size[0] == 1280 else (14, 36)
            for lang in ("it", "en"):
                self.update(language=lang)
                for coins in ([], many):
                    self.teach(coins=coins, result=None)
                    self.ui.open("teach")
                    self.spin()

                    def fits(step):
                        with self.subTest(size=size, lang=lang, step=step, coins=len(coins)):
                            self.spin()
                            self.check(least, touch, False)
                    fits("currency")
                    for currency in ("EUR", "CNY", "UAH"):
                        self.learn("currency-" + currency)
                        fits(currency)
                        self.tap(self.find("teachBack"))
                    self.learn("list")
                    fits("list")
                    self.tap(self.find("teachBack"))
                    self.learn("another")
                    fits("code")
                    self.learn("letter-W", "letter-W", "letter-W", "codeDone", *["digit-9"] * 7)
                    fits("amount")
                    self.learn("amountDone")
                    fits("photo")
                    label = ("WWW", "9999999", False)
                    self.answered(n=1, label=label, why=["the photo is not sharp", "the coin was hardly turned since an earlier photo"],
                                  other="CHF 0.20 (out of use)", waiting=True, kept=False)
                    fits("doubt")
                    self.answered(n=2, label=label, why=["the coin is cut off: put it in the middle",
                                                         "diameter not measured: raise the arm", "the photo is not sharp"],
                                  other="CHF 0.20 (out of use)", kept=False)
                    fits("refused photo")
                    self.answered(n=3, label=label, coins=[*coins, self.learnt("WWW", "9999999", False, s1=6)])
                    fits("side done")

    def test_going_closer_says_that_the_arm_moves(self):
        self.make()
        self.ui.open("test")
        self.spin()
        self.assertEqual(self.shown("approachNote"), "Avvicina muove il braccio!")
        self.assertTrue(self.key("Avvicina").property("on"))
        self.update(homed=False)
        self.assertEqual(self.shown("approachNote"), "Per avvicinare, prima azzera il braccio")

    def test_messages_fit(self):
        """The longest messages, on the smallest screen, in both languages."""
        self.make((800, 480))
        for lang in ("it", "en"):
            for text in (*texts.IT, "home switch y does not read stably: check the wiring and try again"):
                if len(text) > 45:
                    self.ui._last_fault = ""
                    self.update(language=lang, **{**HELP, "message": text})
                    for name in ("bannerTitle", "bannerText"):
                        i = self.find(name)
                        self.assertFalse(i.property("truncated"), text)
                        self.assertLessEqual(i.property("contentWidth"), i.width() + 1, text)
                    self.assertLess(self.find("banner").height(), 200, text)

    def test_contrast(self):
        with open(os.path.join(os.path.dirname(window.QML), "Look.qml")) as f:
            col = dict(re.findall(r'color (\w+): "(#\w{6})"', f.read()))

        def light(c):
            v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
            return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
        for ink, ground in (("text", "ground"), ("text", "key"), ("text", "keyDown"), ("quiet", "ground"), ("off", "ground"),
                            ("text", "stop"), ("text", "stopDown"), ("#000000", "next"), ("#000000", "nextDown"),
                            ("#000000", "fault")):
            a, b = sorted((light(col.get(ink, ink)), light(col[ground])))
            self.assertGreaterEqual((b + 0.05) / (a + 0.05), 7, (ink, ground))

    # --- languages ----------------------------------------------------------
    def test_language(self):
        self.make()
        self.update(language="en", totals={"EUR": "1234.50"})
        self.assertEqual((self.find("action").property("text"), self.figures("currency")), ("Start", ["1,234.50"]))
        self.ui.open("system")
        self.spin()
        self.tap(self.key("Italiano"))
        self.assertEqual(self.link.sent, [("language", {"value": "it"})])
        self.key("Power off")

    def sources(self):
        d = os.path.dirname(window.QML)
        out = ""
        for name in sorted(os.listdir(d)):
            with open(os.path.join(d, name)) as f:
                out += f.read()
        return out

    def test_every_fixed_text_has_italian(self):
        same = {"Base", "Italiano"}
        fixed = [*window.WORDS.values(), *journal.MARKS.values(), *journal.PHASES.values(), *texts.NAMES.values(),
                 *(e[2] for e in events.EVENTS.values()), "No events", "Today", *window.PAGES.values(), *(x for a in window.ASK.values() for x in a[:3]),
                 *(todo for _pattern, todo in texts.ADVICE)]
        with open(window.__file__) as f:
            tree = ast.parse(f.read())
        for n in ast.walk(tree):                                # what is written directly in window.py
            if isinstance(n, ast.FunctionDef) and n.name in ("_state", "_banner", "_hint", "_money", "_service", "_pi", "refresh", "_alarms", "_test"):
                fixed += [c.value for c in ast.walk(n) if isinstance(c, ast.Constant) and isinstance(c.value, str)
                          and c.value != ast.get_docstring(n) and re.match(r"[A-Z][a-z]+( |$)", c.value)]
        self.assertGreater(len(fixed), 90)
        self.assertEqual([x for x in fixed if x not in texts.IT and x not in same], [])
        # and nothing is written in the drawing itself, except these
        self.assertLessEqual(set(re.findall(r'"([A-Z][A-Za-z ]+)"', self.sources())), {"Menu", "STOP"})
        for word in re.findall(r"\b(?:v\.words|ui\.view\.words)\.(\w+)", self.sources()):
            self.assertIn(word, window.WORDS)

    def test_machine_messages_have_italian(self):
        """Every sentence a person can meet, read from the source so that a new one cannot be forgotten."""
        raises = {"Skip", "Trouble", "Refusal", "Refused", "Offline", "RuntimeError", "ValueError", "tell"}
        root, missing, seen = os.path.dirname(machine.__file__), [], 0
        for f in ("machine.py", "job.py", "trial.py", "teach.py", "library.py", "rates.py", "recognise.py",
                  "app/controller.py"):
            with open(os.path.join(root, f)) as fh:
                tree = ast.parse(fh.read())
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call) or not n.args:
                    continue
                if (getattr(n.func, "id", None) or getattr(n.func, "attr", None)) not in raises:
                    continue
                parts = n.args[0].values if isinstance(n.args[0], ast.JoinedStr) else [n.args[0]]
                text = "".join(p.value if isinstance(p, ast.Constant) else "7" for p in parts)
                if len(text) > 1 and not text.startswith(("unknown command", "no such language", "no rates in")):
                    seen += 1
                    if t(text) == text:
                        missing.append(text)
            missing += [c.value for c in ast.walk(tree) if isinstance(c, ast.Constant) and isinstance(c.value, str)
                        and c.value.startswith("done, ") and t(c.value) == c.value]      # how a count can end
        self.assertEqual(missing, [])
        self.assertGreater(seen, 25)

    def test_numbers_and_dates(self):
        self.assertEqual([texts.number(*a) for a in (("1234.5", "it", 2), ("1234.5", "en", 2), ("0.005", "it", 2), ("600",))],
                         ["1.234,50", "1,234.50", "0,005", "600"])
        self.assertEqual(texts.coin("GBP 1 (out of use)"), "GBP 1, fuori corso")
        self.assertEqual([texts.coin_words(x) for x in ("EUR 0.05", "EUR 0.01", "EUR 2", "USD 1", "JPY 100", "SEK 5", "ITL 0.5")],
                         ["5 centesimi di euro", "1 centesimo di euro", "2 euro", "1 dollaro", "100 yen", "SEK 5", "ITL 0,5"])
        self.assertEqual((texts.coin("USD 0.25"), texts.coin("?"), texts.date("2026-05-01"), texts.date("2026-05-01", "en")),
                         ("USD 0,25", "?", "1 mag 2026", "1 May 2026"))

    def test_events_in_words(self):
        e = {"code": "travel_limit", "text": "x", "v": {"joint": "elbow"}, "times": 12}
        self.assertEqual((texts.event(e).replace("\u00a0", " "), texts.event(e, "en")),
                         ("Fine corsa raggiunto: gomito, altre 12 volte", "End of travel reached: elbow, 12 more times"))
        self.assertEqual(texts.event({"code": "from the future", "text": "something new", "v": {}}), "Something new")
        self.assertEqual(texts.event({"code": "camera_on", "text": "", "v": {"mode": None}}), "Fotocamera collegata")
        self.assertEqual(texts.event({"code": "setting", "text": "", "v": {"name": "rates_download", "old": True, "new": False}}),
                         "Download dei cambi: No, prima Sì")

    def test_a_dead_machine_is_started_again(self):
        link = Link(target=dies)
        self.addCleanup(link.close)
        for lost in (0, 1):
            t0 = time.monotonic()
            while link.state != "alive" and time.monotonic() - t0 < 20:
                link.poll()
                time.sleep(0.02)
            self.assertEqual((link.state, link.lost), ("alive", lost))
            link.send("die")
            while link.lost == lost and time.monotonic() - t0 < 20:
                link.poll()
                time.sleep(0.02)


if __name__ == "__main__":
    unittest.main()
