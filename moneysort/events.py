"""The event log: what happened and when, kept in data/events/, one file per day.

One JSON object per line: {"t": local time, "level", "source", "code", "text", "v": values}, and for an alarm
"alarm": raised, acknowledged or cleared. `code` never changes its meaning; the screen writes its own sentence from
`code` and `v` (screen/text.py), `text` is the same in English for whoever opens the file.

`add` only puts the event in a queue, so it can be called from anywhere, also from the threads that move the arm. A
thread of its own writes about once a second, all that has come in at once: that is little work for the SD card. An
alarm is written at once and forced onto the card. If writing fails the events wait in memory and are tried again.

An alarm lasts: raised, acknowledged by a person, cleared when the reason is gone. It leaves the list of alarms when it
has been both. A `latched` one has no reason that can go away by itself: acknowledging also clears it.
"""
import json
import logging
import os
import queue
import re
import threading
import time
from collections import deque
from datetime import datetime

log = logging.getLogger("moneysort.events")

LEVELS = ("info", "warning", "alarm")
WRITE_S = 1.0                   # events are collected this long before writing
RETRY_S = 10.0                  # after a failed write
BURST_S = 60.0                  # an event that keeps repeating is summed up at least this often
KEEP_DAYS = 30
FILE_BYTES = 4_000_000          # a day larger than this goes on in a new file, and only its last two are kept
TOTAL_BYTES = 40_000_000
MAX_WAITING = 5000              # events in memory, waiting to be written
BLOCK = 65536
NAME = re.compile(r"(\d{4}-\d\d-\d\d)(\.old)?\.jsonl")
SECRET = re.compile(r"(?i)\bsk-[\w-]{6,}|bearer\s+\S+|data:image\S*|[A-Za-z0-9+/_-]{60,}")

PRESSED = "pressed: {button}"
# code: (level, source, sentence). A part in [] is left out when one of its values is missing.
EVENTS = {
    "program_start": ("info", "system", "program started[, version {version}]"),
    "program_end": ("info", "system", "program closed"),
    "unclean_end": ("warning", "system", "the program was cut off last time[: last event {last}]"),
    "start_failed": ("alarm", "system", "the program could not start: {why}"),
    "clock_changed": ("warning", "system", "the clock was changed by {seconds} s"),
    "events_lost": ("warning", "system", "{lost} events not recorded: too many at once"),
    "internal_error": ("warning", "system", "internal error: {why}"),
    "screen_silent": ("warning", "system", "no signal from the screen: count paused"),
    "screen_closed": ("info", "system", "screen closed"),
    "hot": ("alarm", "system", "the computer is too hot: {temp} °C"),
    "undervoltage": ("alarm", "system", "the computer's power supply is too weak"),
    "undervoltage_brief": ("warning", "system", "the computer's power supply was weak for a moment"),
    "throttled": ("warning", "system", "the computer has slowed itself down"),
    "throttled_end": ("info", "system", "the computer is back to full speed"),
    "disk_full": ("alarm", "system", "the disk is nearly full: {free} GB free"),
    "network_lost": ("warning", "system", "network lost"),
    "network_on": ("info", "system", "network connected, IP {ip}"),
    "sensor_set": ("info", "operator", "camera, {name}: {new}[, before {old}]"),
    "sensor_copied": ("info", "operator",
                      "camera: automatic values copied[, exposure {ms} ms][, gain {gain}][, white balance {kelvin} K]"),
    "sensor_reset": ("info", "operator", "camera: default settings restored"),
    "sensor_refused": ("warning", "camera", "the camera refused a value: {name}"),
    "op_stop": ("warning", "operator", "STOP pressed"),
    **{"op_" + name: ("info", "operator", PRESSED) for name in (
        "enable", "home", "start", "pause", "resume", "go_look", "go_drop", "save_drop", "calibrate_look",
        "calibrate_touch", "test_coin", "photo_coin", "approach", "pump", "new_count", "reboot", "poweroff")},
    "setting": ("info", "operator", "{name}: {new}[, before {old}]"),
    "count_cleared": ("info", "operator", "count cleared: there were {coins} coins and {unknown} not recognised"),
    "refused": ("warning", "operator", "not done: {why}"),
    "homing_start": ("info", "arm", "homing started"),
    "homing_done": ("info", "arm", "homing finished in {seconds} s"),
    "homing_stopped": ("warning", "arm", "homing interrupted after {seconds} s"),
    "homing_failed": ("alarm", "arm", "homing failed: {why}"),
    "moving_start": ("info", "arm", "move started"),
    "moving_done": ("info", "arm", "move finished in {seconds} s"),
    "moving_stopped": ("warning", "arm", "move interrupted after {seconds} s"),
    "moving_failed": ("warning", "arm", "move failed: {why}"),
    "calibrating_start": ("info", "arm", "calibration: looking for the coin"),
    "calibrating_done": ("info", "arm", "calibration: coin seen in {seconds} s"),
    "calibrating_stopped": ("warning", "arm", "calibration interrupted after {seconds} s"),
    "calibrating_failed": ("warning", "arm", "calibration failed: {why}"),
    "approaching_start": ("info", "arm", "going closer to the coin"),
    "approaching_done": ("info", "arm", "close to the coin after {seconds} s"),
    "approaching_stopped": ("warning", "arm", "going closer interrupted after {seconds} s"),
    "approaching_failed": ("warning", "arm", "could not go closer: {why}"),
    "testing_start": ("info", "camera", "coin test started"),
    "testing_done": ("info", "camera", "coin test finished in {seconds} s"),
    "testing_stopped": ("warning", "camera", "coin test interrupted after {seconds} s"),
    "testing_failed": ("warning", "camera", "coin test failed: {why}"),
    "test_recognised": ("info", "recognition",
                        "coin test: {currency} {value}, {confidence}% sure, {px} px[, {mm} mm][, {cents} US cents]"),
    "test_unrecognised": ("warning", "recognition",
                          "coin test: not recognised[, {why}], {px} px[, {mm} mm][, {cents} US cents]"),
    "test_photo": ("info", "camera", "photo only: {px} px, sharpness {sharp}[, {mm} mm]"),
    "test_unanswered": ("warning", "recognition", "coin test: no answer, {px} px[, {mm} mm], {why}"),
    "hand_start": ("info", "arm", "hand move started: {way}"),
    "hand_end": ("info", "arm", "hand move ended after {seconds} s: {way}"),
    "travel_limit": ("warning", "arm", "end of travel reached: {joint}"),
    "arm_fault": ("alarm", "arm", "the motor commands are stuck"),
    "arm_error": ("warning", "arm", "arm error: {why}"),
    "switch_on": ("info", "switch", "home switch pressed: {joint}"),
    "switch_off": ("info", "switch", "home switch released: {joint}"),
    "switch_flicker": ("warning", "switch", "home switch unstable: {joint}, {changes} changes in {seconds} s"),
    "camera_on": ("info", "camera", "camera connected[: {mode}]"),
    "camera_mode": ("info", "camera", "camera mode: {mode}"),
    "camera_lost": ("alarm", "camera", "camera not connected"),
    "job_start": ("info", "job", "count started"),
    "job_paused": ("info", "job", "count paused"),
    "job_resumed": ("info", "job", "count resumed"),
    "job_done": ("info", "job", "count finished: {coins} coins in {seconds} s"),
    "job_stopped": ("warning", "job", "count interrupted after {coins} coins"),
    "job_error": ("alarm", "job", "the count ended with an error: {why}"),
    "needs_help": ("alarm", "job", "{why}"),
    "coin_seen": ("info", "camera", "coin {coin}: seen"),
    "coin_picked": ("info", "arm", "coin {coin}: picked up"),
    "coin_lost": ("warning", "arm", "coin {coin}: {why}"),
    "coin_doubt": ("warning", "arm", "coin {coin}: put back, maybe two together"),
    "coin_down": ("info", "arm", "coin {coin}: put down[, {what}]"),
    "coin_counted": ("info", "job", "coin {coin}: counted[, {what}]"),
    "recognised": ("info", "recognition",
                   "coin {coin}: {currency} {value}, {confidence}% sure, {seconds} s[, {cents} US cents]"),
    "unrecognised": ("warning", "recognition", "coin {coin}: not recognised[, {why}], {seconds} s[, {cents} US cents]"),
    "recognise_failed": ("warning", "recognition", "coin {coin}: attempt {attempt}, {why}"),
    "recognised_local": ("info", "recognition",
                         "coin {coin}: {currency} {value} from the samples, score {score}, {seconds} s"),
    "token_seen": ("warning", "recognition", "coin {coin}: not a coin, {what}, score {score}, {seconds} s"),
    "test_local": ("info", "recognition",
                   "coin test: {currency} {value} from the samples, score {score}, {px} px[, {mm} mm]"),
    "test_token": ("warning", "recognition", "coin test: not a coin, {what}, score {score}, {px} px[, {mm} mm]"),
    "teaching_start": ("info", "camera", "learning photo started"),
    "teaching_done": ("info", "camera", "learning photo finished in {seconds} s"),
    "teaching_stopped": ("warning", "camera", "learning photo interrupted after {seconds} s"),
    "teaching_failed": ("warning", "camera", "learning photo failed: {why}"),
    "sample_learnt": ("info", "operator", "learnt: {what}, side {side}, photo {number}"),
    "sample_removed": ("info", "operator", "learnt photos removed: {number} of {what}"),
    "rates_loaded": ("info", "rates", "{number} exchange rates from {site}"),
    "rates_failed": ("warning", "rates", "no exchange rates from {site}"),
    "rate_typed": ("info", "operator", "exchange rate {currency}: {new}[, before {old}]"),
    "pump_on": ("info", "pump", "pump on"),
    "pump_off": ("info", "pump", "pump off"),
}


def fill(sentence, values):
    """Put the texts of `values` into a sentence; without one of them its [part] goes."""
    def part(m):
        return "" if any(values.get(k) in (None, "") for k in re.findall(r"\{(\w+)\}", m[1])) else m[1]
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1], "?")), re.sub(r"\[([^\]]*)\]", part, sentence))


def clean(v, deep=0):
    """What may be recorded: short texts, numbers, and small lists and tables of them. Never bytes, never a key."""
    if v is None or isinstance(v, (bool, int)):
        return v
    if isinstance(v, float):
        return round(v, 3) if v == v and abs(v) < 1e15 else None
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "(data)"
    if isinstance(v, (list, tuple)) and deep < 2:
        return [clean(x, deep + 1) for x in v[:12]]
    if isinstance(v, dict) and deep < 2:
        return {str(k)[:40]: clean(x, deep + 1) for k, x in list(v.items())[:40]}
    return SECRET.sub("***", str(v)[:1000])[:300]


class Silent:
    """Takes events and forgets them."""

    def add(self, *_a, **_v):
        pass
    alarm = clear = add


class Events:
    def __init__(self, folder, **limits):
        self.folder = folder
        self.keep_days = limits.get("keep_days", KEEP_DAYS)
        self.file_bytes, self.total_bytes = limits.get("file_bytes", FILE_BYTES), limits.get("total_bytes", TOTAL_BYTES)
        self.write_s, self.retry_s = limits.get("write_s", WRITE_S), limits.get("retry_s", RETRY_S)
        self.written, self.ok = 0, True         # lines so far; whether the last write worked
        self._q, self._lost, self._closed = queue.SimpleQueue(), 0, False
        self._lock, self._alarms = threading.Lock(), {}          # held for a moment only, never while writing
        self._waiting, self._retry_at = deque(maxlen=MAX_WAITING), 0.0      # (day, line), not written yet
        self._bursts = {}                       # (code, text) -> [first and last time, how many, the event]
        self._skew = None
        self._alarms_saved = self._day = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="events")
        self._thread.start()

    # --- recording: never waits, never raises -------------------------------
    def add(self, code, again=0, **v):
        """Record an event. With `again`, the same one within that many seconds is only counted."""
        try:
            self._put(self._event(code, v), again)
        except Exception:
            log.exception("event %s not recorded", code)

    def alarm(self, code, latched=False, **v):
        """Raise an alarm. Nothing happens while the same one is active already."""
        try:
            e = self._event(code, v)
            with self._lock:
                a = self._alarms.get(code)
                if a and a["active"]:
                    return
                self._alarms[code] = {"code": code, "t": e["t"], "text": e["text"], "v": e["v"], "source": e["source"],
                                      "active": True, "acked": False, "latched": latched}
                self._put({**e, "alarm": "raised"})
        except Exception:
            log.exception("alarm %s not recorded", code)

    def clear(self, code, acked=False):
        """The reason is gone. `acked`: a person has just dealt with it."""
        try:
            with self._lock:
                a = self._alarms.get(code)
                if a and a["active"]:
                    self._end(a, acked)
        except Exception:
            log.exception("alarm %s not cleared", code)

    def acknowledge(self):
        """A person has seen all the alarms."""
        with self._lock:
            for a in [a for a in self._alarms.values() if not a["acked"]]:
                a["acked"] = True
                self._put({**self._event(a["code"], a["v"]), "source": "operator", "alarm": "acknowledged"})
                if not a["active"]:
                    del self._alarms[a["code"]]
                elif a["latched"]:
                    self._end(a)

    def _end(self, a, acked=False):
        a["active"] = False
        if acked or a["acked"]:
            self._alarms.pop(a["code"], None)
        self._put({**self._event(a["code"], a["v"]), "alarm": "cleared"})

    def state(self):
        """For the screen: where the log is, how much there is, and the alarms, the active and newest ones first."""
        with self._lock:
            alarms = [dict(a) for a in self._alarms.values()]
        alarms.sort(key=lambda a: (a["active"], a["t"]), reverse=True)
        return {"folder": self.folder, "n": self.written, "ok": self.ok, "alarms": alarms}

    @staticmethod
    def _event(code, v):
        level, source, sentence = EVENTS[code]
        v = {k: clean(x) for k, x in v.items()}
        return {"t": datetime.now().astimezone().isoformat(timespec="milliseconds"), "level": level, "source": source,
                "code": code, "text": fill(sentence, v), "v": v}

    def _put(self, event, again=0):
        if self._closed:
            return
        if self._q.qsize() >= MAX_WAITING:
            self._lost += 1
            return
        self._q.put((event, again, time.monotonic()))

    # --- start and end ------------------------------------------------------
    def begin(self, version=""):
        """Note the start of the program and, if it was so, that the last run was cut off."""
        old = []
        try:
            with open(os.path.join(self.folder, "alarms.json")) as f:
                old = json.load(f)
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            log.warning("earlier alarms not readable: %s", e)
        last = self._last()
        if last and last["code"] != "program_end":
            self.add("unclean_end", last=last["t"])
        self.add("program_start", version=version)
        try:
            for a in old:                       # whatever still holds will be raised again
                a = {k: a[k] for k in ("code", "t", "text", "v", "source", "active", "acked", "latched")}
                if a["code"] in EVENTS and isinstance(a["v"], dict):
                    with self._lock:
                        if a["code"] not in self._alarms:
                            self._alarms[a["code"]] = a
                            if a["active"]:
                                self._end(a)
        except Exception as e:                  # a damaged file must not keep the machine from starting
            log.warning("earlier alarms not readable: %s", e)

    def _last(self):
        try:
            for day in days(self.folder)[:2]:
                rows, _ = read(self.folder, day, limit=1)
                if rows:
                    return rows[0]
        except OSError:
            pass
        return None

    def flush(self, timeout=5.0):
        """Wait until everything so far is written, or has failed to be."""
        done = threading.Event()
        self._q.put((done, 0, 0.0))
        return done.wait(timeout)

    def close(self, clean=True, timeout=3.0):
        """Write what is left. A disk that does not answer is not waited for."""
        if self._closed:
            return
        self._closed = True
        self._q.put((None, clean, 0.0))
        self._thread.join(timeout)

    # --- the writing thread -------------------------------------------------
    def _run(self):
        end = False
        while not end:
            try:
                end = self._round()
            except Exception:
                log.exception("event log")
                time.sleep(1)

    def _round(self):
        """Collect for a moment, then write once. True at the end."""
        idle = None
        if self._bursts or self._waiting:
            idle = self.write_s
        waiters, hurry, end, clean, until = [], False, False, False, None
        while True:
            try:
                if until is None:
                    item = self._q.get(timeout=idle)
                else:
                    item = self._q.get(timeout=max(0.0, 0.0 if hurry else until - time.monotonic()))
            except queue.Empty:
                break
            until = until or time.monotonic() + self.write_s
            event, again, at = item
            if event is None:
                end = hurry = True
                clean = again
            elif isinstance(event, threading.Event):
                waiters.append(event)
                hurry = True
            else:
                hurry |= "alarm" in event
                self._clock(event, at)
                self._take(event, again, at)
        now = time.monotonic()
        for key, (first, last, again, n, event) in list(self._bursts.items()):
            if end or now - last > again or now - first > BURST_S:
                self._burst_over(key)
        if self._lost:
            lost, self._lost = self._lost, 0
            self._line(self._event("events_lost", {"lost": lost}))
        if clean:                               # the very last line: `begin` looks for it
            self._line(self._event("program_end", {}))
        if self._waiting and (hurry or now >= self._retry_at):
            self._write(sync=hurry)
        if self._alarms_saved != (alarms := self.state()["alarms"]):
            self._save_alarms(alarms)
        for w in waiters:
            w.set()
        return end

    def _take(self, event, again, at):
        if not again:
            return self._line(event)
        key = event["code"], event["text"]
        b = self._bursts.get(key)
        if b and at - b[1] <= again:
            b[1], b[3], b[4] = at, b[3] + 1, event
            return
        if b:
            self._burst_over(key)
        self._bursts[key] = [at, at, again, 0, event]
        self._line(event)

    def _burst_over(self, key):
        *_, n, event = self._bursts.pop(key)
        if n:
            self._line({**event, "text": f"{event['text']} ({n} more times)", "times": n})

    def _clock(self, event, at):
        """The Pi has no clock of its own: after a start the time can jump when the network gives the right one."""
        skew = datetime.fromisoformat(event["t"]).timestamp() - at
        if self._skew is not None and abs(skew - self._skew) > 5:
            self._line({**self._event("clock_changed", {"seconds": round(skew - self._skew)}), "t": event["t"]})
        self._skew = skew

    def _line(self, event):
        self._waiting.append((event["t"][:10], json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"))

    def _write(self, sync=False):
        """Append all that waits; on an error nothing is lost and nothing is written twice."""
        try:
            while self._waiting:
                day = self._waiting[0][0]
                lines = []
                for d, line in self._waiting:
                    if d != day:
                        break
                    lines.append(line)
                self._append(day, b"".join(lines), sync)
                for _ in lines:
                    self._waiting.popleft()
                self.written += len(lines)
            self.ok = True
        except OSError as e:
            if self.ok:
                log.warning("event log not written: %s", e)
            self.ok, self._retry_at = False, time.monotonic() + self.retry_s

    def _append(self, day, data, sync):
        os.makedirs(self.folder, exist_ok=True)
        path = os.path.join(self.folder, day + ".jsonl")
        if day != self._day:
            self._prune()
            self._day = day
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            size = os.fstat(fd).st_size
            if size and os.pread(fd, 1, size - 1) != b"\n":      # cut off by a power loss: keep off that line
                data = b"\n" + data
            done = 0
            try:
                while done < len(data):
                    done += os.write(fd, data[done:])
                if sync:
                    os.fsync(fd)
            except OSError:
                os.ftruncate(fd, size)
                raise
        finally:
            os.close(fd)
        if size + len(data) > self.file_bytes:
            os.replace(path, os.path.join(self.folder, day + ".old.jsonl"))
            self._prune()

    def _prune(self):
        """Keep the newest days (by name: the clock may be wrong) that fit."""
        keep, total = days(self.folder)[:self.keep_days], 0
        for name in sorted(os.listdir(self.folder), key=lambda n: (n[:10], ".old" not in n), reverse=True):
            if m := NAME.fullmatch(name):
                path = os.path.join(self.folder, name)
                total += os.path.getsize(path)
                if m[1] not in keep or total > self.total_bytes:
                    os.remove(path)

    def _save_alarms(self, alarms):
        path = os.path.join(self.folder, "alarms.json")
        try:
            os.makedirs(self.folder, exist_ok=True)
            with open(path + ".tmp", "w") as f:
                json.dump(alarms, f)
            os.replace(path + ".tmp", path)
            self._alarms_saved = alarms
        except OSError:
            pass                                # tried again with the next event


# --- reading, for the screen ------------------------------------------------
def days(folder):
    """The days there is a log of, newest first."""
    try:
        return sorted({m[1] for n in os.listdir(folder) if (m := NAME.fullmatch(n))}, reverse=True)
    except FileNotFoundError:
        return []


def _back(f, end):
    """(offset, line) from `end` to the start, a block at a time. A last line without its end is left out."""
    rest, whole = b"", False
    while end > 0:
        n = min(BLOCK, end)
        end -= n
        f.seek(end)
        head, *lines = (f.read(n) + rest).split(b"\n")
        at = end + len(head) + 1
        found = []
        for line in lines:
            found.append((at, line))
            at += len(line) + 1
        if found and not whole:
            found.pop()                         # what follows the last line end
            whole = True
        yield from reversed(found)
        rest = head
    if whole:
        yield 0, rest


def read(folder, day, level=None, limit=50, before=None):
    """The newest events of a day, newest first -> (rows, where to go on or None). Damaged lines are skipped.

    `before` is the place an earlier call returned. Every row has its place in "id"."""
    files = []
    for name in (day + ".jsonl", day + ".old.jsonl"):
        try:
            files.append(open(os.path.join(folder, name), "rb"))
        except FileNotFoundError:
            pass
    rows = []
    try:
        for f in files:
            st = os.fstat(f.fileno())
            end = st.st_size
            if before:
                inode, at = before.split(":")
                if int(inode) != st.st_ino:
                    continue                    # the place is in the older file
                end, before = min(end, int(at)), None
            for at, line in _back(f, end):
                try:
                    e = json.loads(line)
                    if e["level"] not in LEVELS or not all(isinstance(e[k], str) for k in ("t", "source", "code", "text")):
                        continue
                    datetime.fromisoformat(e["t"])
                except (ValueError, KeyError, TypeError):
                    continue
                if level and e["level"] != level:
                    continue
                e["id"] = f"{st.st_ino}:{at}"
                rows.append(e)
                if len(rows) == limit:
                    return rows, e["id"]
    finally:
        for f in files:
            f.close()
    return rows, None
