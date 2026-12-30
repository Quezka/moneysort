"""The touchscreen. This side decides what to show and which commands to send; the drawing is in qml/.

QML sees one object, `ui`: `ui.view` is everything on the screen as ready-made text, already in the right language,
and the slots below are everything a finger can do.
"""
import os
import time

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QFont, QGuiApplication, QImage
from PySide6.QtQuick import QQuickView

from moneysort.screen.camera_page import sensor_view
from moneysort.screen.host import Host
from moneysort.screen.pictures import Pictures
from moneysort.screen.journal import Journal
from moneysort.screen.teach_page import TeachPage
from moneysort.screen.text import advice, coin, coin_words, date, event, moment, number, t

QML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qml", "Main.qml")
PAGES = {"count": "Counting", "move": "Move", "drop": "Drop place", "calibrate": "Calibrate", "test": "Test a coin", "teach": "Teach a coin", "camera": "Camera", "rates": "Exchange rates",
         "system": "System", "log": "Event log"}
ASK = {     # what is asked before: (question, what follows, the button, command, arguments)
    "new_count": ("Start a new count?", "All counts go back to zero.", "New count", "new_count", {}),
    "reboot": ("Restart the machine?", "It takes about a minute.", "Restart", "system", {"what": "reboot"}),
    "camera_reset": ("Restore the camera settings?", "All camera settings go back to how they were at first.",
                     "Restore", "camera", {"what": "reset"}),
    "poweroff": ("Switch the machine off?", "To switch it on again, unplug it and plug it in.", "Power off", "system",
                 {"what": "poweroff"}),
}
WORDS = {   # the fixed texts of the pages, by the name QML uses
    "close": "Close", "cancel": "Cancel", "more": "More coins", "moreMoney": "More currencies", "top": "Back to the top",
    "counted": "Counted", "pieces": "Coins counted", "unknown": "Not recognised",
    "out": "Out", "in": "In", "left": "Left", "right": "Right", "up": "Up", "down": "Down",
    "base": "Base", "shoulder": "Shoulder", "elbow": "Elbow",
    "dropAll": "The arm leaves all the coins here.", "dropYes": "Place saved", "dropNo": "Place not saved yet",
    "drop1": "In Move, bring the nozzle above the container.", "drop2": "Come back here and press Save this place.",
    "goDrop": "Go to the drop place", "saveDrop": "Save this place",
    "cal1": "Put ONE coin 31 cm from the base, straight ahead.", "cal2": "Press Look at the coin.",
    "cal3": "In Move, lower the nozzle onto the middle of the coin.", "cal4": "Come back here and press Save the touch.",
    "look": "Look at the coin", "touch": "Save the touch", "seen": "Coin seen: go to step 3",
    "calYes": "Nozzle calibrated", "calNo": "Nozzle not calibrated",
    "test1": "Put ONE coin in the middle of the picture.", "test2": "Press Test. The arm stays still.",
    "test3": "Is the coin small in the picture? Press Go closer, then Test.",
    "test": "Test", "testAgain": "Test again", "approach": "Go closer", "back": "Back",
    "photoOnly": "Photo only", "tapRelief": "Tap: relief", "tapPhoto": "Tap: photo",
    "fine": "Fine", "fast": "Fast",
    "shoot": "Take the photo", "undo": "Undo last photo", "otherCoin": "Other coin", "keepAnyway": "Keep it anyway",
    "discard": "Throw it away",
    "currency": "Currency", "inEuro": "In euro", "noForeign": "No foreign coins yet", "missing": "no rate",
    "daily": "Download every day", "yes": "On", "no": "Off", "oneEuro": "One euro is", "save": "Save",
    "home": "Home the arm", "goLook": "Go above the pile", "pumpTest": "Test the pump", "newCount": "New count",
    "language": "Italiano", "restart": "Restart", "powerOff": "Power off",
    "all": "All", "warnings": "Warnings", "alarms": "Alarms", "confirm": "Confirm alarms", "older": "Older",
    "newEvents": "New events",
}
LIGHT = {"dark": "Coin too dark", "bright": "Coin too bright"}
ALARMS = 2                      # shown at the top of the log page; the others are counted
GOOD_S, BAD_S = 5, 9            # how long a message stays


def cap(text):
    return text[:1].upper() + text[1:]


SAID_MAX = 50           # letters of an answer on one line of the coin test


class Screen(QObject):
    changed = Signal()
    pictured = Signal()
    released = Signal()                     # let go of every held button

    SETTLE_S = 0.5                          # the big button changes meaning: a second tap must not hit the new one

    def __init__(self, link, host):
        super().__init__()
        self.host = host
        self.link, self.s, self.lang, self.page, self.menu = link, link.state, "it", "count", False
        self.pictures, self._pic_n, self._pic, self._eye = Pictures(), 0, None, False
        self.photos, self._photo, self._read = Pictures(), None, None       # the coin test: photo, and result put away
        self.reliefs = Pictures()                                           # and the photo with its edges in red
        self.teach = TeachPage()                                            # what has been chosen on Teach a coin
        self._ask, self._next, self._next_at = None, None, 0.0
        self.speed = "fine"                 # of moving by hand; chosen anew at every start
        self._lost, self._notice_n, self._note, self._fault, self._last_fault = 0, None, None, None, ""
        self._view = {}
        self.journal = Journal()
        self._timers = []
        for ms, fn in ((40, self._poll), (1000, self._tick)):
            timer = QTimer(self, interval=ms)
            timer.timeout.connect(fn)
            timer.start()
            self._timers.append(timer)
        self.refresh()

    view = Property("QVariantMap", lambda self: self._view, notify=changed)
    picture = Property(int, lambda self: self._pic_n, notify=pictured)
    pictureWidth = Property(int, lambda self: self.pictures.image.width(), notify=pictured)
    pictureHeight = Property(int, lambda self: self.pictures.image.height(), notify=pictured)

    # --- what a finger can do -----------------------------------------------
    @Slot()
    def stop(self):
        self.link.send("stop")              # first, and on its own
        self._view = {**self._view, "free": False}      # the buttons let go now: nothing more is sent for them
        self.released.emit()
        self._ask = None
        self.refresh()

    @Slot()
    def act(self):
        """The big button: the one next step."""
        if self._next is None or time.monotonic() - self._next_at < self.SETTLE_S:
            return
        _text, do, args = self._next
        self._fault = None
        self.link.send(do, **args)
        if do == "start":
            self.open("count")

    @Slot(str, int)
    def jog(self, axis, sign):
        """Called again and again while a button is held; the machine stops the arm by itself when this ends."""
        if self._view["free"]:
            self.link.send("jog", speed=self.speed, **{axis: sign})

    @Slot(str, int)
    def nudge(self, axis, sign):
        """A finger has come down at the fine speed: one small step. If it stays, jog() follows."""
        if self._view["free"]:
            self.link.send("nudge", **{axis: sign})

    @Slot()
    def halt(self):
        """The finger is off: do not wait for the machine to notice."""
        if self._view["free"]:
            self.link.send("jog")

    @Slot(str)
    def setSpeed(self, speed):
        self.released.emit()
        self.speed = speed
        self.refresh()

    @Slot(str)
    @Slot(str, "QVariantMap")
    def send(self, do, args=None):
        self.link.send(do, **(args or {}))

    @Slot(str, str)
    def learn(self, what, arg):
        """A finger on the page Teach a coin."""
        done = self.teach.press(what, arg, self.s and self.s["teach"])
        if done and done[0] == "ask":
            self._ask = done[1]
        elif done:
            self.link.send(done[0], **done[1])
        self.refresh()

    @Slot(str)
    def open(self, page):
        if page == "teach":
            self.teach.reset(self.s and self.s["teach"])
        self.released.emit()
        self.page, self.menu, self._ask = page, False, None
        self.journal.show(page == "log")
        self.refresh()

    @Slot()
    def back(self):
        """On the page of the coin test: from the result to the instructions, from there to the main page."""
        r = self._result()
        if r is None:
            self.open("count")
        else:
            self._read = r
            self.refresh()

    @Slot()
    def toggleMenu(self):
        self.released.emit()
        self.menu, self._ask = not self.menu, None
        self.refresh()

    @Slot(str)
    def ask(self, what):
        self._ask = ASK[what]
        self.refresh()

    @Slot(bool)
    def answer(self, yes):
        asked, self._ask = self._ask, None
        if asked and yes:
            self.link.send(asked[3], **asked[4])
        self.refresh()

    @Slot()
    def dismiss(self):
        """A message has been read. What the machine is waiting for, or a dead camera, stays."""
        self._note = self._fault = None
        self.refresh()

    @Slot()
    def language(self):
        self.link.send("language", value="en" if self.lang == "it" else "it")

    @Slot(str, result=str)
    def typed(self, text):
        """What has been typed so far, with the decimal mark of the language."""
        return text.replace(".", ",") if self.lang == "it" else text

    # --- what is shown ------------------------------------------------------
    def _tick(self):
        self.link.send("ping")
        self.refresh()                      # the clock, and messages that run out

    def _poll(self):
        self.journal.poll()
        if self.link.poll():
            was, self.s = self.s, self.link.state
            eye = bool(self.s and self.s["camera"]["ok"])
            if self.link.picture is not self._pic or eye != self._eye:
                self._show_picture()
            if was and self.s and was["running"] and not self.s["running"] and self.s["message"].startswith(("error", "done,")):
                self._fault = self.s["message"]
            self.refresh()

    def _show_picture(self):
        self._pic = self.link.picture
        image = QImage()
        self._eye = bool(self.s and self.s["camera"]["ok"])
        if self._eye:
            if not self._pic or not image.loadFromData(self._pic, "JPG"):
                return                      # one frame missing: the last one stays, never a blank
        self.pictures.image = image
        self._pic_n += 1
        self.pictured.emit()

    def _result(self):
        """The coin test to show, or None."""
        r = self.s and self.s["test"]["result"]
        return r if r and r != self._read else None

    def _test(self, s, idle, tr):
        """The page Test a coin."""
        r, photo = self._result(), self.link.photo
        if photo and photo is not self._photo:
            for to, jpeg in ((self.photos, photo[1]), (self.reliefs, photo[2])):
                image = QImage()
                if jpeg:
                    image.loadFromData(jpeg, "JPG")
                to.image = image
            self._photo = photo
        ready = bool(idle and s["camera"]["ok"])
        arm = bool(s and s["homed"] and not s["estopped"])
        out = {"can": ready, "canApproach": ready and arm, "shown": r is not None, "photo": 0, "relief": False, "answer": "", "long": False,
               "source": "", "light": "", "why": "", "said": "", "blurred": "", "rows": [],
               "approachNote": tr("Go closer moves the arm!" if arm else "To go closer, home the arm first")}
        if r is None:
            return out
        if photo and photo[0] == r["n"]:
            out["photo"], out["relief"] = r["n"], not self.reliefs.image.isNull()
        out["light"], out["long"] = tr(LIGHT.get(r["light"], "")), bool(r["error"])
        samples, token = r.get("source") == "samples", r.get("token")
        if r["asked"] and not r["error"] and r.get("source"):
            out["source"] = tr("Known from the samples" if samples and (r["known"] or r["guess"] or token) else
                               "Samples only" if samples else "DeepSeek")
        out["long"] = out["long"] or bool(token)
        out["answer"] = (tr("Photo only") if not r["asked"] else tr(r["error"]) if r["error"] else
                         f"{tr('Not a coin')}: {coin(token, self.lang)}" if token else
                         coin_words(r["label"], self.lang) if r["known"] else
                         f"{tr('Not counted')}: {coin(r['guess'], self.lang)}" if r["guess"] else tr("Not recognised coin"))
        out["why"], out["said"] = "" if token else tr(r["why"] or ""), "\n".join(self._said(a, tr) for a in r["answers"])
        if r["not_sharp"]:
            why = tr(r["not_sharp"])
            out["blurred"] = f"{tr('Photo not sharp')}: {why[0].lower()}{why[1:]}"
        w, h = r["picture"]
        out["rows"] = [{"name": tr(n), "value": v} for n, v in (
            ("Score", number(f"{r['score']:.2f}", self.lang)) if r["asked"] and samples and r["score"] is not None else
            ("Certainty", f"{round(r['confidence'] * 100)}%" if r["known"] else "–") if r["asked"] else
            ("Sharpness", number(r["sharpness"], self.lang)),
            ("Diameter", f"{number(r['mm'], self.lang)} mm" if r["mm"] else tr("not measured")),
            ("Distance", f"{number(r['distance_mm'], self.lang)} mm" if r["distance_mm"] else tr("not measured")),
            ("Coin width", f"{r['px']} px, {w}x{h}"),
            ("Time", f"{r['time'][11:16]}, {round(r['seconds'])} s") if r["asked"] else
            ("Nozzle height", f"{number(r['nozzle_mm'], self.lang)} mm" if r["nozzle_mm"] is not None else tr("not known")))]
        return out

    def _said(self, a, tr):
        """One answer on one line: the coin, how sure, the metal, and as much of the lettering as fits."""
        if not a:
            return tr("does not know")
        out = f"{coin(a['label'], self.lang)} ({round(a['confidence'] * 100)}%)" if a["label"] else tr("does not know")
        out += f", {tr(a['metal'])}" if a["metal"] else ""
        room = SAID_MAX - len(out) - 4
        if a["read"] and room >= 4:
            out += f", “{a['read'] if len(a['read']) <= room else a['read'][:room - 1].rstrip() + '…'}”"
        return out

    def tell(self, text, bad):
        self._note = (text, bad, time.monotonic() + (BAD_S if bad else GOOD_S))
        if bad:
            self._last_fault = text

    def _state(self):
        """(state, the line under it, the next step: text, command, arguments)"""
        s = self.s
        if s is None:
            return "Starting", "Connecting to the machine", None
        if s["estopped"]:
            return "Stopped", "Motors off", ("Motors on", "enable", {})
        if s["running"]:
            if s["waiting"]:
                paused = s["message"] == "paused"
                return ("Paused", "Press Resume") if paused else ("Needs help", "Waiting for you"), ("Resume", "resume", {})
            if s["pausing"]:
                return "Pausing", "Finishing this coin", ("Resume", "resume", {})
            return "Working", s["phase"], ("Pause", "pause", {})
        if s["task"] == "testing":
            return "Working", s["test"]["phase"], None
        if s["task"] == "teaching":
            return "Working", s["teach"]["phase"], None
        if s["task"]:
            return "Moving", s["task"], None
        if not s["homed"]:
            return "Not homed", "Press Home", ("Home", "home", {})
        line = ("Hold to move" if self.page == "move" else
                "Nozzle not calibrated" if s["pump"] and not s["calibrated"] else
                "Drop place not saved" if s["pump"] and not s["drop_taught"] else
                "Count finished" if s["message"] == "done" else "Press Start")
        return "Ready", line, ("Start", "start", {"mode": "count"})

    def _banner(self, head):
        """(title, what to do, is it a fault) or None"""
        s, now = self.s, time.monotonic()
        if self.link.lost != self._lost:
            self._lost, self._notice_n = self.link.lost, None
            self.tell("the control program stopped: starting it again", True)
        if s and s["notice"]["n"] != self._notice_n:
            self._notice_n = s["notice"]["n"]
            text = s["notice"]["text"]
            if text == "stopped: motors off":           # the person did that: the state below says it already
                self._note = self._fault = None
            elif text:
                self.tell(text, s["notice"]["bad"])
        if s and s["running"] and not s["waiting"]:
            self._fault = None
        if head == "Needs help":
            self._last_fault = s["message"]
            return s["message"], advice(s["message"]), True
        if self._note and now < self._note[2]:
            return self._note[0], "", self._note[1]
        if s and not s["camera"]["ok"]:
            return "Camera not ready", "Check the camera cable.", True
        if self._fault:
            self._last_fault = self._fault
            return self._fault, "", True
        return None

    def refresh(self):
        s = self.s = self.link.state
        if s:
            self.lang = s["language"]

        def tr(text):
            return t(text, self.lang)
        got = self._state()
        head, line, step = got if len(got) == 3 else (*got[0], got[1])
        if step != self._next:
            self._next, self._next_at = step, time.monotonic()
        banner = self._banner(head)
        log = s["events"] if s else None
        self.journal.know(log, self.lang)
        alarms = log["alarms"] if log else []
        if self.page == "log" and alarms and not (self._note and time.monotonic() < self._note[2]):
            banner = None                       # the page itself shows what is wrong
        idle = bool(s) and not s["running"] and not s["task"]
        free = idle and not s["estopped"]
        view = {
            "lang": self.lang, "page": self.page, "menu": self.menu, "title": tr(PAGES[self.page]),
            "pages": [{"id": k, "name": tr(v) + (f" ({len(alarms)})" if k == "log" and alarms else "")}
                      for k, v in PAGES.items()],
            "alarms": self._alarms(alarms, tr), "alarmCount": len(alarms), "canConfirm": any(not a["acked"] for a in alarms),
            "logFault": "" if log is None or log["ok"] else tr("The log cannot be saved: disk full?"),
            "head": tr(head), "line": cap(tr(line)),
            "act": tr(step[0]) if step else tr("Wait"), "canAct": step is not None,
            "calm": step is None or step[0] == "Pause",            # nothing is expected from the person
            "banner": {"title": cap(tr(banner[0])), "text": tr(banner[1]), "bad": banner[2]} if banner else None,
            "ask": {"question": tr(self._ask[0]), "text": self._ask_text(tr), "yes": tr(self._ask[2])} if self._ask else None,
            "started": s is not None, "idle": idle, "free": free, "homed": bool(s and s["homed"]),
            "ring": [float(v) for v in s["target"]] if s and s["target"] else None,
            "coin": self._coin_name(s, tr),
            "camera": bool(s and s["camera"]["ok"]),
            "speed": self.speed, "words": {k: tr(v) for k, v in WORDS.items()}, "point": "," if self.lang == "it" else ".",
            "empty": tr("Starting") if s is None else tr("Camera not ready"),
            "hint": self._hint(s, idle, tr),
            "tip": [{"name": f"{tr('Nozzle')} {n}", "value": f"{number(v, self.lang)} mm"} for n, v in zip("XYZ", s["tip"])]
            if s else [],
            "sensor": sensor_view(s, idle, tr, self.lang), "pi": self._pi(tr), "test": self._test(s, idle, tr),
            "teach": self.teach.view(s and s["teach"], getattr(self.link, "crop", None), idle,
                                     bool(s and s["camera"]["ok"]), tr, self.lang), **self._money(s, tr), **self._service(s, tr),
        }
        if view != self._view:
            self._view = view
            self.changed.emit()

    def _ask_text(self, tr):
        text = self._ask[1]
        if isinstance(text, tuple):         # (coin, photos) of the page Teach a coin
            return tr("{0}: {1} photos").format(coin(text[0], self.lang), text[1])
        return tr(text)

    def _alarms(self, alarms, tr):
        """The first few, for the top of the log page."""
        out = []
        for a in alarms[:ALARMS]:
            today = a["t"][:10] == time.strftime("%Y-%m-%d")
            since = a["t"][11:16] if today else moment(a["t"], self.lang)
            note = (tr("Since {0}, confirmed" if a["acked"] else "Since {0}").format(since) if a["active"] else
                    tr("Ended, to be confirmed"))
            out.append({"text": event(a, self.lang), "note": note, "active": a["active"] and not a["acked"]})
        if len(alarms) > ALARMS:
            out[-1]["note"] += ". " + tr("{0} more alarms").format(len(alarms) - ALARMS)
        return out

    def _coin_name(self, s, tr):
        if not s or not s["current"]:
            return ""
        return tr("Not recognised coin") if s["current"] == "?" else coin(s["current"], self.lang)

    def _hint(self, s, idle, tr):
        """Why the buttons of a service page do nothing now, or what to do, or nothing."""
        if s is None:
            return ""
        if self.page == "camera":
            return "" if idle else tr("Locked while the machine works")      # works with the motors off
        if self.page == "test" and (idle or s["task"] in ("testing", "approaching")):
            return ""                       # that page has its own words
        if self.page == "teach" and (idle or s["task"] == "teaching"):
            return tr("Put ONE coin in the middle of the picture.") if self.teach.step == "photo" else ""
        if not idle:
            return tr("Locked while the machine works")
        if s["estopped"]:
            return tr("Motors off: press Motors on")
        if not s["homed"]:
            return tr("Home the arm to use the arrows")
        return ""

    def _pi(self, tr):
        """Two quiet lines about the computer: [left, right] each."""
        h = self.host.now
        if h is None:
            return [["", ""], ["", ""]]
        up = " ".join(h["up"].split()[:2])                      # after a day the minutes do not matter
        if self.lang == "it":
            up = up.replace("d", "g")                           # days, giorni
        warm = [f"{number(round(h['temp']), self.lang)} °C"] if h["temp"] else []
        return [[f"IP {h['ip']}" if h["ip"] else tr("No network"), ", ".join([*warm, tr("on for {0}").format(up)])],
                [tr("Name {0}").format(h["name"]), tr("User {0}").format(h["user"])]]

    def _money(self, s, tr):
        euro = s["euro"] if s else {"total": None, "by_currency": {}, "missing": [], "date": None, "old": False}
        counted = bool(s and s["rows"])
        when = ""                           # with euro coins only, no rate is needed
        if euro["date"]:
            when = tr("Old rates: {0}" if euro["old"] else "Rates of {0}").format(date(euro["date"], self.lang))
        missing = tr("No rate for {0}").format(", ".join(euro["missing"])) if euro["missing"] else ""
        total = euro["total"] if euro["total"] is not None or counted else "0"
        return {
            "total": number(total, self.lang, 2) if s and total is not None else "–",
            "totalName": tr("Partial total in euro" if missing and euro["total"] is not None else "Total in euro"),
            "partial": bool(missing), "when": when, "whenBad": euro["old"], "missing": missing,
            "totals": [{"name": c, "value": number(v, self.lang)} for c, v in s["totals"].items()] if s else [],
            "coins": [{"name": r["currency"], "value": number(r["amount"], self.lang), "count": number(r["count"], self.lang),
                       "old": tr("out of use") if r["label"].endswith("(out of use)") else ""}
                      for r in s["rows"]] if s else [],
            "pieces": number(sum(r["count"] for r in s["rows"]) if s else 0, self.lang),
            "unknown": number(s["unknown"] if s else 0, self.lang),
        }

    def _service(self, s, tr):
        if s is None:
            return {"joints": {"z": "", "y": "", "x": ""}, "coinSeen": False, "calibrated": False, "dropTaught": False,
                    "pump": False, "rates": [], "rateFirst": "", "download": False, "facts": []}
        cam = tr(s["camera"]["desc"] or "") if s["camera"]["ok"] else tr("not ready")
        facts = [
            ("Arm", tr("motors off" if s["estopped"] else "homed" if s["homed"] else "to be homed")),
            ("Nozzle", tr("calibrated" if s["calibrated"] else "to be calibrated")),
            ("Drop place", tr("saved" if s["drop_taught"] else "not saved")),
            ("Pump", tr("fitted" if s["pump"] else "not fitted")),
            ("Camera", cam),
            ("Time", time.strftime("%H:%M")),
        ]
        worth = s["euro"]["by_currency"]
        rates = [{"name": c, "total": number(v, self.lang), "euro": number(worth[c], self.lang, 2) if c in worth else ""}
                 for c, v in s["totals"].items() if c != "EUR"]
        fault = self._last_fault or s["arm_error"]
        if fault:
            facts.append(("Last fault", cap(tr(str(fault)))))
        return {
            "joints": {k: number(f"{v:.1f}", self.lang) + "°" for k, v in s["joints"].items()},
            "coinSeen": s["coin_seen"], "calibrated": s["calibrated"], "dropTaught": s["drop_taught"], "pump": s["pump"],
            "rates": rates, "rateFirst": next((r["name"] for r in rates if not r["euro"]), rates[0]["name"] if rates else ""),
            "download": s["rates_download"],
            "facts": [{"name": tr(n), "value": v} for n, v in facts],
        }


class Window(QQuickView):
    """The full screen. Closing it is up to the desktop; STOP is never covered."""

    def __init__(self, link, host=None):
        super().__init__()
        font = QFont()
        font.setFamilies(["Noto Sans", "DejaVu Sans"])
        QGuiApplication.setFont(font)
        self.host = host or Host()
        self.ui = Screen(link, self.host)
        self.setTitle("Money Sorter")
        self.setColor("#242424")
        self.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        self.engine().addImageProvider("camera", self.ui.pictures)
        self.engine().addImageProvider("coin", self.ui.photos)
        self.engine().addImageProvider("relief", self.ui.reliefs)
        self.engine().addImageProvider("sample", self.ui.teach.crops)
        self.rootContext().setContextProperty("ui", self.ui)
        self.rootContext().setContextProperty("journal", self.ui.journal)
        self.activeChanged.connect(lambda: None if self.isActive() else self.ui.released.emit())
        self.setSource(QUrl.fromLocalFile(QML))
        if self.status() != QQuickView.Status.Ready:
            raise RuntimeError("\n".join(e.toString() for e in self.errors()))

    def shut(self):
        """Take the drawing down first: it still looks at `ui`."""
        self.setSource(QUrl())
        self.ui.journal.close()
        self.host.close()
