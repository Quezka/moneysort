"""The page with the event log. The files are read here, in the screen's process and by a thread of its own, one page of
rows at a time: neither the arm nor the drawing ever waits for the disk.

New events come in only while the list stands at its top. Otherwise the list stays as it is and `fresh` says that there
is something new; going back to the top shows it.
"""
import logging
import queue
import threading
from datetime import date as today_is

from PySide6.QtCore import Property, QAbstractListModel, QByteArray, QModelIndex, QObject, Qt, Signal, Slot

from moneysort import events
from moneysort.screen.text import MONTHS, event, t

log = logging.getLogger("moneysort.screen")

PAGE = 40                       # rows read at a time
FILTERS = {"all": None, "warnings": "warning", "alarms": "alarm"}
MARKS = {"info": "Info", "warning": "Warning", "alarm": "Alarm"}
PHASES = {"acknowledged": "Confirmed", "cleared": "Ended"}


class Rows(QAbstractListModel):
    ROLES = {Qt.ItemDataRole.UserRole + i: n for i, n in enumerate(("clock", "mark", "level", "words"), 1)}

    def __init__(self, parent):
        super().__init__(parent)
        self.raw, self.lang, self._drawn = [], "it", []

    def _draw(self, rows):
        out = []
        for e in rows:
            phase = PHASES.get(e.get("alarm"))
            out.append({"clock": e["t"][11:19], "mark": t(phase or MARKS[e["level"]], self.lang),
                        "level": "over" if phase else e["level"], "words": event(e, self.lang)})
        return out

    def set(self, rows, lang):
        self.beginResetModel()
        self.lang, self.raw = lang, rows
        self._drawn = self._draw(rows)
        self.endResetModel()

    def extend(self, rows):
        if rows:
            n = len(self.raw)
            self.beginInsertRows(QModelIndex(), n, n + len(rows) - 1)
            self.raw = self.raw + rows
            self._drawn += self._draw(rows)
            self.endInsertRows()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._drawn)

    def data(self, index, role):
        name = self.ROLES.get(role)
        return self._drawn[index.row()][name] if name and 0 <= index.row() < len(self._drawn) else None

    def roleNames(self):
        return {k: QByteArray(v.encode()) for k, v in self.ROLES.items()}


class Journal(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._rows = Rows(self)
        self._shown, self._top = False, True
        self._folder, self._n, self._lang = None, None, "it"
        self._day, self._days, self._filter = None, [], "all"           # day None = today, also after midnight
        self._today = today_is.today().isoformat()
        self._older, self._fresh, self._loaded = None, False, False
        self._ticket = 0                        # answers to an earlier question are thrown away
        self._asking = None                     # what the thread is working on
        self._again = False                     # something came meanwhile
        self._ask, self._got = queue.SimpleQueue(), queue.SimpleQueue()
        threading.Thread(target=self._read, daemon=True, name="journal").start()

    rows = Property(QObject, lambda self: self._rows, constant=True)
    fresh = Property(bool, lambda self: self._fresh, notify=changed)
    filter = Property(str, lambda self: self._filter, notify=changed)
    dayText = Property(str, lambda self: self._day_text(), notify=changed)
    canBack = Property(bool, lambda self: self._next_day(-1) is not False, notify=changed)
    canForward = Property(bool, lambda self: self._next_day(1) is not False, notify=changed)
    note = Property(str, lambda self: t("No events", self._lang) if self._loaded and not self._rows.raw else "", notify=changed)

    # --- from the page ------------------------------------------------------
    @Slot(str)
    def choose(self, name):
        self._filter = name
        self._start()

    @Slot(int)
    def turn(self, way):
        """A day back or forward, among the days there is a log of."""
        day = self._next_day(way)
        if day is not False:
            self._day = day
            self._start()

    @Slot(bool)
    def atTop(self, top):
        """Whether the list stands still at its top."""
        if top != self._top:
            self._top = top
            if top and self._fresh:
                self._request("top")

    @Slot()
    def older(self):
        """The end of the list is near."""
        if self._older and self._asking is None:
            self._request("older")

    # --- from the screen ----------------------------------------------------
    def show(self, shown):
        if shown:
            self._day, self._filter = None, "all"
            self._shown = True
            self._start()
        elif self._shown:
            self._shown = False
            self._ticket += 1
            self._asking, self._older, self._fresh = None, None, False
            self._rows.set([], self._lang)

    def know(self, state, lang):
        """The part of the machine's state about the log."""
        if lang != self._lang:
            self._lang = lang
            self._rows.set(self._rows.raw, lang)
            self.changed.emit()
        if state is None:
            return
        n, folder = state["n"], state["folder"]
        if (n, folder) != (self._n, self._folder):
            first, self._n, self._folder = folder != self._folder, n, folder
            if self._shown and first:
                self._start()
            elif self._shown and not self._fresh:
                self._request("top")

    def poll(self):
        """Take in what the thread has read."""
        while not self._got.empty():
            what, ticket, days, today, rows, older = self._got.get()
            if ticket != self._ticket:
                continue
            self._asking, self._loaded = None, True
            self._days, self._today = days, today
            if what == "older":
                self._rows.extend(rows)
                self._older = older
            elif self._top or what == "new":
                if what == "new" or [r["id"] for r in rows] != [r["id"] for r in self._rows.raw[:len(rows)]]:
                    self._rows.set(rows, self._lang)
                    self._older = older
                self._fresh = False
            else:
                self._fresh = bool(rows) and rows[0]["id"] != (self._rows.raw[0]["id"] if self._rows.raw else None)
            self.changed.emit()
            if self._again:
                self._again = False
                self._request("top")

    def close(self):
        self._ask.put(None)

    # --- inside -------------------------------------------------------------
    def _start(self):
        """Another list: the old rows go when the new ones are there."""
        self._ticket += 1
        self._asking, self._older, self._fresh, self._top, self._again = None, None, False, True, False
        self._request("new")
        self.changed.emit()

    def _request(self, what):
        if self._folder is None:
            return
        if self._asking is not None:
            self._again = True
            return
        self._asking = what
        self._ask.put((what, self._ticket, self._folder, self._day, FILTERS[self._filter],
                       self._older if what == "older" else None))

    def _read(self):
        while (job := self._ask.get()) is not None:
            what, ticket, folder, day, level, before = job
            today = today_is.today().isoformat()
            try:
                rows, older = events.read(folder, day or today, level, PAGE, before)
                days = events.days(folder)
            except Exception as e:
                log.warning("event log not readable: %s", e)
                rows, older, days = [], None, []
            self._got.put((what, ticket, days, today, rows, older))

    def _next_day(self, way):
        """The day (None = today) or False if there is none that way."""
        now = self._day or self._today
        if way < 0:
            return next((d for d in self._days if d < now), False)
        if self._day is None:
            return False
        later = [d for d in self._days if now < d < self._today]
        return later[-1] if later else None

    def _day_text(self):
        if self._day is None:
            return t("Today", self._lang)
        return f"{int(self._day[8:])} {MONTHS[self._lang][int(self._day[5:7]) - 1]}"
