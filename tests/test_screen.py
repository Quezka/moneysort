"""The touchscreen without a display, against a stand-in for the machine process."""
import ast
import os
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QPushButton

    from moneysort import machine, sim
    from moneysort.screen.link import Link
    from moneysort.screen.text import t
    from moneysort.screen.window import Window
    from moneysort.settings import Settings
    from moneysort.tally import Tally
except ImportError:
    QApplication = None


class FakeLink:
    def __init__(self, state=None):
        self.state, self.picture, self.lost, self.sent = state, None, 0, []

    def send(self, do, **args):
        if do != "ping":
            self.sent.append((do, args))
        return True

    def poll(self):
        return False


class QTest:
    """The three calls needed from Qt's own test module, which Debian packages separately."""
    @staticmethod
    def _send(w, kind, held):
        p = QPointF(w.rect().center())
        QApplication.sendEvent(w, QMouseEvent(kind, p, w.mapToGlobal(p), Qt.LeftButton, held, Qt.NoModifier))

    @classmethod
    def mousePress(cls, w, _button):
        cls._send(w, QEvent.MouseButtonPress, Qt.LeftButton)

    @classmethod
    def mouseRelease(cls, w, _button):
        cls._send(w, QEvent.MouseButtonRelease, Qt.NoButton)

    @classmethod
    def mouseClick(cls, w, button):
        cls.mousePress(w, button)
        cls.mouseRelease(w, button)


def dies(conn, _sim):
    conn.send({"state": "alive"})
    conn.recv()
    os._exit(70)


@unittest.skipIf(QApplication is None, "Qt or OpenCV not installed")
class ScreenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, **change):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        tally = Tally(os.path.join(d.name, "t"))
        for key, b in (("EUR:2", 1), ("EUR:2", 1), ("USD:0.25", 2), ("RUB:5", 0)):
            tally.add(key, b)
        real = machine.Machine(sim.rig(), Settings(os.path.join(d.name, "s")), tally, sim.SimRecogniser())
        self.addCleanup(real.close)
        self.link = FakeLink({**real.state(), **change})
        self.w = Window(self.link)
        self.w.resize(800, 480)
        self.w.show()
        self.update()
        self.app.processEvents()
        self.addCleanup(self.w.close)
        return self.w

    def update(self, **change):
        self.w.s = self.link.state = {**self.link.state, **change}
        self.w.refresh()

    def test_the_green_button_is_always_the_next_step(self):
        w = self.make(estopped=True, homed=False)
        for change, text, sent in (({}, "ACCENDI MOTORI", "enable"), ({"estopped": False}, "AZZERA", "home"),
                                   ({"homed": True}, "AVVIA", "start"), ({"pump": False}, "CONTA", "start")):
            self.update(**change)
            self.assertEqual(w.go.text(), text)
            QTest.mouseClick(w.go, Qt.LeftButton)
            self.assertEqual(self.link.sent[-1][0], sent)
        self.assertEqual(self.link.sent[-1][1], {"mode": "count"})

    def test_stop_acts_on_touch_in_every_state_and_page(self):
        w = self.make()
        for change in ({}, {"running": True}, {"estopped": True}, {"running": False, "task": "homing"}):
            self.update(**change)
            for page in (0, 1):
                w.pages.setCurrentIndex(page)
                self.link.sent.clear()
                QTest.mousePress(w.stop, Qt.LeftButton)
                self.assertEqual(self.link.sent, [("stop", {})])
                QTest.mouseRelease(w.stop, Qt.LeftButton)
        w.s = None                                        # even before the first state arrives
        w.refresh()
        self.assertTrue(w.stop.isEnabled())

    def test_pause_and_resume(self):
        w = self.make(running=True, phase="photo")
        QTest.mouseClick(w.pause, Qt.LeftButton)
        self.update(waiting=True, message="cannot pick this coin: lost sight of the coin")
        self.assertEqual((w.pause.text(), w.status.text()), ("RIPRENDI", "SERVE AIUTO"))
        self.assertIn("moneta persa di vista", w.notice.text())
        QTest.mouseClick(w.pause, Qt.LeftButton)
        self.assertEqual([c for c, _ in self.link.sent], ["pause", "resume"])

    def test_counts_and_totals(self):
        w = self.make()
        cells = {tuple(w.table.item(r, c).text() for c in range(3)) for r in range(w.table.rowCount())}
        self.assertEqual(cells, {("1", "EUR 2", "2"), ("Scarto", "RUB 5", "1"), ("2", "USD 0.25", "1")})
        for part in ("EUR\u00a04", "RUB\u00a05", "USD\u00a00.25"):
            self.assertIn(part, w.total.text())

    def test_jog_only_while_held(self):
        w = self.make()
        w.pages.setCurrentIndex(1)
        b = w._jogs[0][0]
        QTest.mousePress(b, Qt.LeftButton)
        w._jog()
        QTest.mouseRelease(b, Qt.LeftButton)
        w._jog()
        self.assertEqual(self.link.sent, [("jog", {"out": 1})])

    def test_service_is_locked_while_working(self):
        w = self.make(running=True)
        for b in (w.sys_home, w.sys_off, w.bin_save, w.cal_look, w._jogs[0][0]):
            self.assertFalse(b.isEnabled())

    def test_language(self):
        w = self.make()
        self.update(language="en")
        self.assertEqual((w.go.text(), w.sys_off.text(), w.table.horizontalHeaderItem(1).text()),
                         ("START", "Power off", "Coin"))

    def test_nothing_is_cut_off_at_the_smallest_size(self):
        w = self.make()
        w.tell("x", True)
        bad = []
        for lang in ("it", "en"):
            self.update(language=lang)
            for page, tab in ((0, 0), (1, 0), (1, 1), (1, 2), (1, 3)):
                w.pages.setCurrentIndex(page)
                w.tabs.setCurrentIndex(tab)
                w.refresh()
                self.app.processEvents()
                self.assertEqual((w.width(), w.height()), (800, 480), (lang, page, tab))
                for b in w.findChildren(QPushButton):
                    if b.isVisible():
                        r = b.fontMetrics().boundingRect(b.rect(), Qt.AlignCenter, b.text())
                        corner = b.mapTo(w, QPoint(b.width(), b.height()))
                        if (r.width() > b.width() - 8 or r.height() > b.height() or b.height() < 36
                                or corner.x() > 800 or corner.y() > 480):
                            bad.append((lang, b.text(), r.width(), r.height(), b.width(), b.height()))
        self.assertEqual(bad, [])

    def test_every_fixed_text_has_italian(self):
        for _widget, text in self.make()._texts:
            self.assertTrue(text == "Base" or t(text) != text, text)

    def test_machine_messages_have_italian(self):
        """Every sentence a person can meet, read from the source so that a new one cannot be forgotten."""
        raises = {"Skip", "Trouble", "Refusal", "Refused", "Offline", "RuntimeError", "tell"}
        root, missing, seen = os.path.dirname(machine.__file__), [], 0
        for f in ("machine.py", "job.py", "recognise.py", "app/controller.py"):
            with open(os.path.join(root, f)) as fh:
                tree = ast.parse(fh.read())
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call) or not n.args:
                    continue
                if (getattr(n.func, "id", None) or getattr(n.func, "attr", None)) not in raises:
                    continue
                parts = n.args[0].values if isinstance(n.args[0], ast.JoinedStr) else [n.args[0]]
                text = "".join(p.value if isinstance(p, ast.Constant) else "7" for p in parts)
                if len(text) > 1 and not text.startswith(("unknown command", "no such")):
                    seen += 1
                    if t(text) == text:
                        missing.append(text)
        self.assertEqual(missing, [])
        self.assertGreater(seen, 25)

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
