"""The event log: writing, reading back, and what turns the machine's state into events."""
import errno
import json
import logging
import os
import re
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

from moneysort import events, watch
from moneysort.events import EVENTS, Events, days, read

TODAY = datetime.now().date().isoformat()


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = os.path.join(d.name, "events")
        self.ev = self.new()

    def new(self, **kw):
        ev = Events(self.dir, **{"write_s": 0.02, "retry_s": 0.05, **kw})
        self.addCleanup(ev.close)
        return ev

    def rows(self, **kw):
        """Oldest first."""
        self.assertTrue(self.ev.flush())
        return read(self.dir, TODAY, **{"limit": 100000, **kw})[0][::-1]

    def codes(self, **kw):
        return [r["code"] for r in self.rows(**kw)]


class LogTest(Base):
    def test_written_and_read_back(self):
        self.ev.add("setting", name="pps", old=6000, new=5000)
        self.ev.add("network_lost")
        a, b = self.rows()
        self.assertEqual((a["level"], a["source"], a["code"], a["text"], a["v"]),
                         ("info", "operator", "setting", "pps: 5000, before 6000", {"name": "pps", "old": 6000, "new": 5000}))
        self.assertLess(abs(datetime.now().astimezone() - datetime.fromisoformat(a["t"])), timedelta(seconds=5))
        self.assertEqual((b["code"], b["text"]), ("network_lost", "network lost"))
        self.assertEqual((self.ev.state()["n"], self.ev.state()["ok"]), (2, True))
        self.ev.close()
        self.ev = self.new()
        self.ev.add("pump_on")
        self.assertEqual(self.codes(), ["setting", "network_lost", "program_end", "pump_on"])

    def test_events_are_written_together(self):
        with mock.patch.object(Events, "_append", autospec=True, side_effect=Events._append) as f:
            ev = self.new(write_s=0.3)
            for _ in range(500):
                ev.add("pump_on")
            time.sleep(0.8)
        self.assertEqual((ev.written, f.call_count), (500, 1))

    def test_an_alarm_does_not_wait(self):
        ev = self.new(write_s=30)
        ev.add("pump_on")
        ev.alarm("camera_lost")
        t0 = time.monotonic()
        while ev.written < 2 and time.monotonic() - t0 < 3:
            time.sleep(0.01)
        self.assertEqual(ev.written, 2)

    def test_a_page_at_a_time(self):
        for i in range(2500):
            self.ev.add("coin_seen", coin=i)
        self.ev.add("network_lost")
        self.rows()
        got, at = [], None
        while True:
            rows, at = read(self.dir, TODAY, limit=40, before=at)
            self.assertLessEqual(len(rows), 40)
            got += rows
            if at is None:
                break
        self.assertEqual([r["v"].get("coin") for r in got], [None, *range(2499, -1, -1)])
        self.assertEqual([r["code"] for r in read(self.dir, TODAY, level="warning")[0]], ["network_lost"])
        self.assertEqual(len({r["id"] for r in got}), 2501)

    def test_a_crowded_day_keeps_its_newest_events(self):
        self.ev = self.new(file_bytes=20000)
        for i in range(1000):
            self.ev.add("coin_seen", coin=i)
            if i % 50 == 0:
                self.ev.flush()
        self.rows()
        self.ev.add("coin_seen", coin=1000)
        n = [r["v"]["coin"] for r in self.rows()]
        self.assertEqual(n, list(range(n[0], 1001)))            # the end, without a gap
        self.assertTrue(100 < len(n) < 600, len(n))
        self.assertEqual(sorted(x for x in os.listdir(self.dir) if x.endswith("l")), [TODAY + ".jsonl", TODAY + ".old.jsonl"])

    def test_a_place_survives_the_change_of_file(self):
        for i in range(100):
            self.ev.add("coin_seen", coin=i)
        self.ev.flush()
        _rows, at = read(self.dir, TODAY, limit=40)
        os.replace(os.path.join(self.dir, TODAY + ".jsonl"), os.path.join(self.dir, TODAY + ".old.jsonl"))
        self.ev.add("pump_on")
        self.ev.flush()
        self.assertEqual([r["v"]["coin"] for r in read(self.dir, TODAY, limit=3, before=at)[0]], [59, 58, 57])

    def fill(self, n, size=100):
        os.makedirs(self.dir, exist_ok=True)
        first = datetime(2026, 1, 1)
        for i in range(n):
            with open(os.path.join(self.dir, f"{(first + timedelta(i)).date()}.jsonl"), "w") as f:
                f.write("x" * size + "\n")

    def test_old_days_go(self):
        self.fill(45)
        with open(os.path.join(self.dir, "notes.txt"), "w") as f:
            f.write("mine")
        self.ev.add("pump_on")
        self.rows()
        left = days(self.dir)
        self.assertEqual((len(left), left[0], left[-1]), (31, TODAY, "2026-01-16"))
        self.assertIn("notes.txt", os.listdir(self.dir))

    def test_all_days_together_stay_small(self):
        self.fill(20, 1000)
        self.ev = self.new(total_bytes=5500)
        self.ev.add("pump_on")
        self.rows()
        self.assertEqual(days(self.dir), [TODAY, "2026-01-20", "2026-01-19", "2026-01-18", "2026-01-17", "2026-01-16"])

    def test_damaged_lines_are_skipped(self):
        self.ev.add("pump_on")
        self.rows()
        path = os.path.join(self.dir, TODAY + ".jsonl")
        with open(path, "ab") as f:
            f.write(b'\xff\xfe\n[]\n{"t": 5}\n\n{"t":"2026-12-30T10:00:00","level":"in')       # the power went here
        self.assertEqual(self.codes(), ["pump_on"])
        self.ev = self.new()
        self.ev.begin()
        self.assertEqual(self.codes(), ["pump_on", "unclean_end", "program_start"])
        with open(path, "wb") as f:
            f.write(b"half a line")
        self.assertEqual(self.codes(), [])

    def test_a_folder_that_cannot_be_written(self):
        with open(self.dir, "w") as f:                          # a file where the folder should be
            f.write("")
        t0 = time.monotonic()
        with self.assertLogs("moneysort.events", "WARNING") as said:
            for _ in range(20):
                self.ev.add("pump_on")
            self.ev.flush()
            self.ev.alarm("camera_lost")
            self.ev.flush()
        self.assertLess(time.monotonic() - t0, 2)
        self.assertEqual((self.ev.state()["ok"], len(self.ev.state()["alarms"]), len(said.output)), (False, 1, 1))
        os.remove(self.dir)                                     # mended: nothing was lost
        t0 = time.monotonic()
        while not self.ev.ok and time.monotonic() - t0 < 5:
            time.sleep(0.02)
        self.assertEqual(self.codes(), ["pump_on"] * 20 + ["camera_lost"])

    def test_a_full_disk_leaves_no_half_line_and_no_double(self):
        self.ev.add("pump_on")
        self.rows()
        real, left = os.write, [10]

        def write(fd, data):
            if left[0] is None:
                return real(fd, data)
            if not left[0]:
                raise OSError(errno.ENOSPC, "No space left on device")
            n, left[0] = left[0], 0
            return real(fd, data[:n])
        with mock.patch("moneysort.events.os.write", write), self.assertLogs("moneysort.events", "WARNING"):
            self.ev.add("pump_off")
            self.ev.flush()
            with open(os.path.join(self.dir, TODAY + ".jsonl")) as f:
                self.assertEqual(len(f.read().splitlines()), 1)
            left[0] = None
            self.assertEqual(self.codes(), ["pump_on", "pump_off"])

    def test_a_disk_that_hangs_holds_up_nobody(self):
        go = threading.Event()
        self.addCleanup(go.set)
        with mock.patch.object(Events, "_append", lambda *_: go.wait(20)):
            ev = self.new()
            ev.add("pump_on")
            time.sleep(0.1)
            t0 = time.monotonic()
            for _ in range(events.MAX_WAITING + 500):
                ev.add("pump_on")
            ev.alarm("camera_lost")
            ev.state()
            self.assertLess(time.monotonic() - t0, 2)
            self.assertLessEqual(ev._q.qsize(), events.MAX_WAITING)
            ev.close(timeout=0.1)
            self.assertLess(time.monotonic() - t0, 2.5)

    def test_too_many_at_once_are_counted(self):
        with mock.patch.object(events, "MAX_WAITING", 0):
            self.ev.add("pump_on")
            self.ev.add("pump_on")
        self.assertEqual([(r["code"], r["v"].get("lost")) for r in self.rows()], [("events_lost", 2)])

    def test_nonsense_never_raises(self):
        with self.assertLogs("moneysort.events", "ERROR"):
            self.ev.add("no such code")
            self.ev.alarm("no such code")
        self.ev.clear("no such code")
        self.ev.add("internal_error", why=object())
        self.assertEqual(self.codes(), ["internal_error"])

    def test_repeats_are_counted(self):
        for _ in range(30):
            self.ev.add("travel_limit", again=0.2, joint="elbow")
        self.ev.add("travel_limit", again=0.2, joint="base")
        time.sleep(0.5)
        self.assertEqual([(r["v"]["joint"], r.get("times")) for r in self.rows()], [("elbow", None), ("base", None), ("elbow", 29)])
        self.ev.add("travel_limit", again=0.2, joint="elbow")
        self.ev.add("travel_limit", again=60, joint="base")
        self.ev.add("travel_limit", again=60, joint="base")
        self.ev.close()                                         # the end does not swallow the count
        self.assertEqual([(r["code"], r.get("times")) for r in read(self.dir, TODAY)[0]][:3],
                         [("program_end", None), ("travel_limit", 1), ("travel_limit", None)])

    def test_start_end_and_a_run_that_was_cut_off(self):
        self.ev.begin("abc1234")
        self.ev.close()
        self.ev = self.new()
        self.ev.begin("abc1234")
        self.assertEqual(self.codes(), ["program_start", "program_end", "program_start"])
        self.assertEqual(self.rows()[0]["v"], {"version": "abc1234"})
        self.ev = self.new()                                    # the last one never said goodbye
        self.ev.begin()
        self.assertEqual(self.codes()[3:], ["unclean_end", "program_start"])

    def test_the_clock_jumps(self):
        self.ev.add("pump_on")
        self.rows()
        self.ev._skew -= 3600
        self.ev.add("pump_off")
        self.assertEqual([(r["code"], r["v"].get("seconds")) for r in self.rows()][1:], [("clock_changed", 3600), ("pump_off", None)])

    def test_nothing_secret(self):
        key = "sk-0123456789abcdef0123456789abcdef"
        for why in (f"bad key {key}", f"Authorization: Bearer {key[3:]}", "data:image/jpeg;base64,/9j/4AAQSkZJRg", b"\xff\xd8\xff\xe0JFIF",
                    "/9j/4AAQSkZJRgABAQAAAQABAAD" * 5, {"a": [key, b"\xff\xd8"]}):
            self.ev.add("internal_error", why=why)
        self.ev.alarm("start_failed", why=key)
        self.rows()
        for name in os.listdir(self.dir):
            with open(os.path.join(self.dir, name)) as f:
                raw = f.read()
            for bad in (key[3:], "9j/4AAQ", "JFIF", "xff"):
                self.assertNotIn(bad, raw)
            self.assertLess(max(map(len, raw.splitlines())), 700)


class AlarmTest(Base):
    def life(self):
        return [(r["code"], r["alarm"], r["source"]) for r in self.rows()]

    def active(self):
        return [(a["code"], a["active"], a["acked"]) for a in self.ev.state()["alarms"]]

    def test_raised_acknowledged_cleared(self):
        for _ in range(5):
            self.ev.alarm("camera_lost")
        self.assertEqual(self.active(), [("camera_lost", True, False)])
        self.ev.acknowledge()
        self.assertEqual(self.active(), [("camera_lost", True, True)])      # still there: the reason is
        self.ev.acknowledge()
        self.ev.clear("camera_lost")
        self.ev.clear("camera_lost")
        self.assertEqual(self.active(), [])
        self.assertEqual(self.life(), [("camera_lost", "raised", "camera"), ("camera_lost", "acknowledged", "operator"),
                                       ("camera_lost", "cleared", "camera")])

    def test_cleared_before_anybody_saw_it(self):
        self.ev.alarm("camera_lost")
        self.ev.clear("camera_lost")
        self.assertEqual(self.active(), [("camera_lost", False, False)])
        self.ev.alarm("hot", temp=81)
        self.assertEqual([a[0] for a in self.active()], ["hot", "camera_lost"])
        self.ev.acknowledge()
        self.assertEqual(self.active(), [("hot", True, True)])
        self.assertEqual(len(self.life()), 5)

    def test_one_without_an_end_of_its_own(self):
        self.ev.alarm("job_error", latched=True, why="x")
        self.ev.acknowledge()
        self.assertEqual((self.active(), [x[1] for x in self.life()]), ([], ["raised", "acknowledged", "cleared"]))

    def test_dealt_with_by_a_person(self):
        self.ev.alarm("needs_help", why="x")
        self.ev.clear("needs_help", acked=True)
        self.assertEqual(self.active(), [])

    def test_after_a_restart(self):
        self.ev.alarm("camera_lost")
        self.ev.acknowledge()
        self.ev.alarm("hot", temp=82)
        self.ev.close()
        self.ev = self.new()
        self.ev.begin()
        self.assertEqual(self.active(), [("hot", False, False)])    # nobody has confirmed that one
        self.assertEqual([x["code"] for x in self.rows()[-2:]], ["camera_lost", "hot"] if self.rows()[-1]["code"] == "hot"
                         else ["hot", "camera_lost"])
        with open(os.path.join(self.dir, "alarms.json"), "w") as f:
            f.write('[{"code": 3}, 7')
        self.ev = self.new()
        with self.assertLogs("moneysort.events", "WARNING"):
            self.ev.begin()
        self.assertEqual(self.active(), [])


class WatchTest(Base):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.w = watch.Watch(self.ev, self.clock)
        self.s = {"switches": {"x": False}, "camera_ok": True, "camera_mode": "m", "camera_error": None, "gripping": False,
                  "moving": False, "homing": False}
        self.look()

    def look(self, dt=0.2, **change):
        self.clock.now += dt
        self.s.update(change)
        self.w.look(**self.s)

    def new_codes(self):
        out = self.codes()[self.__dict__.get("n", 0):]
        self.n = self.__dict__.get("n", 0) + len(out)
        return out

    def test_a_switch(self):
        self.new_codes()
        self.look(switches={"x": True})
        self.look()
        self.assertEqual(self.new_codes(), [])                      # not settled yet
        self.look(1.0)
        self.assertEqual(self.new_codes(), ["switch_on"])
        self.look(switches={"x": False})
        self.look(1.2)
        self.look(1.2)
        self.assertEqual(self.new_codes(), ["switch_off"])

    def test_a_switch_that_chatters(self):
        self.new_codes()
        for i in range(41):
            self.look(switches={"x": i % 2 == 0})
        self.look(1.1)
        r = self.rows()[-1]
        self.assertEqual((self.new_codes(), r["v"]), (["switch_flicker"], {"joint": "elbow", "changes": 41, "seconds": 8.0,
                                                                          "pressed": True}))
        for i in range(1500):                                       # five minutes without a rest
            self.look(switches={"x": i % 2 == 1})
        self.assertIn(len(self.new_codes()), (4, 5))

    def test_homing_touches_its_switches(self):
        self.new_codes()
        for v in (True, False, False, True):
            self.look(1.5, switches={"x": v}, homing=True)
        self.look(0.2, homing=False)
        self.look(1.2)
        self.assertEqual(self.new_codes(), ["switch_on"])

    def test_the_camera(self):
        self.assertEqual(self.new_codes(), ["camera_on"])
        self.look(1, camera_ok=False)
        self.look(1, camera_ok=True)
        self.assertEqual(self.new_codes(), [])                      # a short gap
        for _ in range(10):
            self.look(1, camera_ok=False, camera_error="unplugged")
        self.look(1, camera_ok=True)
        self.look(1, camera_mode="other")
        self.assertEqual(self.new_codes(), ["camera_lost", "camera_lost", "camera_on", "camera_mode"])
        w = watch.Watch(self.ev, self.clock)                        # one that never came
        for _ in range(30):
            self.clock.now += 1
            w.look({}, False, None, "no device", False, False, False)
        self.assertEqual(self.new_codes(), ["camera_lost"])

    def test_moving_by_hand_is_one_event_and_its_end(self):
        self.new_codes()
        for _ in range(50):
            self.w.hand(["Up"])
            self.look(0.1, moving=True)
        self.w.hand(["Up", "Out"])
        self.look(0.8)
        self.look(0.2, moving=False)
        self.look()
        self.assertEqual(self.new_codes(), ["hand_start", "hand_end"])
        self.assertEqual(self.rows()[-1]["v"], {"way": ["Up", "Out"], "seconds": 5.0})

    def test_the_pump(self):
        self.new_codes()
        for on in (True, True, False, False):
            self.look(gripping=on)
        self.assertEqual(self.new_codes(), ["pump_on", "pump_off"])

    def test_what_the_arm_writes_in_its_log(self):
        self.new_codes()
        h = watch.ArmLog(self.ev)
        self.addCleanup(h.off)
        ctrl, arm = logging.getLogger("armd.ctrl"), logging.getLogger("armd.arm")
        ctrl.setLevel(logging.INFO)
        self.addCleanup(ctrl.setLevel, logging.NOTSET)
        for _ in range(9):
            ctrl.warning("jog: axis %s hit its travel limit at %d steps", "x", -33000)
        arm.warning("limit: axis %s asked %+d steps at %d (limits %d..%d) -> allowed %+d", "y", 9, 1, 0, 1, 0)
        ctrl.warning("%s failed: %s", "move", "TX queue stuck")
        ctrl.warning("%s failed: %s", "move", "out of reach")       # whoever asked for it reports that
        ctrl.info("pulse queue cleared by cancel; no restart needed")
        ctrl.error("jog loop crashed")
        self.assertEqual(self.new_codes(), ["travel_limit", "travel_limit", "arm_fault", "arm_fault", "arm_error"])
        self.assertEqual([r["v"]["joint"] for r in self.rows() if r["code"] == "travel_limit"], ["elbow", "shoulder"])

    def test_the_words_the_arm_uses(self):
        """The arm code is watched by its messages: they must still be these."""
        app = os.path.join(os.path.dirname(events.__file__), "app")
        for name, words in (("controller.py", ('"jog: axis %s', '"%s failed: %s"', '"pulse queue cleared', '"RECOVERY')),
                            ("arm.py", ('"limit: axis %s', '"find_home %s', "TX queue"))):
            with open(os.path.join(app, name)) as f:
                text = f.read()
            for w in words:
                self.assertIn(w, text)

    def test_the_computer(self):
        self.new_codes()
        pi = watch.PiWatch(self.ev)
        fine = {"temp": 50.0, "free": 9.0, "ip": "10.0.0.2", "weak": False, "slow": False, "was_weak": False}
        for change in ({}, {}, {"temp": 81.0}, {"temp": 82.0}, {"temp": 75.0}, {"temp": 60.0}, {"weak": True}, {"was_weak": True},
                       {"slow": True, "was_weak": True}, {"was_weak": True}, {"free": 0.5}, {"free": 1.1}, {}, {"ip": ""}, {},
                       {"ip": ""}, {"ip": ""}, {"ip": ""}, {"ip": ""}, {},
                       {k: None for k in ("temp", "free", "weak", "slow", "was_weak")}):
            pi.look({**fine, **change})
        self.assertEqual(self.new_codes(), ["network_on", "hot", "hot", "undervoltage", "undervoltage", "undervoltage_brief",
                                            "throttled", "throttled_end", "disk_full", "disk_full", "network_lost", "network_on"])

    def test_reading_the_computer(self):
        now = watch.read_pi(self.dir)
        self.assertEqual(set(now), {"temp", "free", "weak", "slow", "was_weak", "ip"})
        with mock.patch.object(watch, "_file", lambda p: [("/x/hwmon1/name", "rpi_volt")] if "name" in p else
                               [("a", "1")] if "crit" in p else [("a", "50008")]):
            now = watch.read_pi(self.dir)
        self.assertEqual((now["weak"], now["slow"], now["was_weak"]), (True, True, True))


class TableTest(unittest.TestCase):
    def test_every_code_used_is_in_the_table_and_the_other_way_round(self):
        root, used = os.path.dirname(events.__file__), set()
        text = ""
        for name in ("machine.py", "job.py", "trial.py", "teach.py", "rates.py", "watch.py", "events.py", "camera_settings.py"):
            with open(os.path.join(root, name)) as f:
                text += f.read()
        for call in re.findall(r"(?:\.add|\.alarm|\.clear|_event)\(([^\n]*)", text):
            used |= set(re.findall(r'"([a-z]+(?:_[a-z]+)*)"', call.split("=")[0]))
        used |= {f"{a}_{b}" for a in ("homing", "moving", "calibrating", "approaching", "testing", "teaching") for b in ("start", "done", "stopped", "failed")}
        used |= {c for c in EVENTS if c.startswith("op_")}
        self.assertEqual({c for c in used if c not in EVENTS and "_" in c}, set())
        self.assertEqual({c for c in EVENTS if c not in used}, set())
        for level, source, _ in EVENTS.values():
            self.assertIn(level, events.LEVELS)
            self.assertIn(source, ("operator", "arm", "switch", "camera", "job", "recognition", "rates", "pump", "system"))


if __name__ == "__main__":
    unittest.main()
