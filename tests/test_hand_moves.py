"""Moving by hand, on the real controller and stepper code in pretend time: when each step comes, on the model of lgpio."""
import heapq
import statistics
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import test_lgpio_model as model
from moneysort.app import arm
from moneysort.app import controller as ctl
from moneysort.domain import jog, kinematics
from moneysort.domain.kinematics import JointAngles, Point
from moneysort.hardware import stepper as st

lg = sys.modules["lgpio"]
SPEEDS = {"fine": (12.0, 2.0, 1.5, 0.2), "fast": (50.0, 10.0, 5.0, 0.3)}        # as in machine.py (needs OpenCV; see the last test)


class Pulses(model.Model):
    """The model on a clock, noting the time of every step."""

    def __init__(self):
        super().__init__(5_000_000)
        self.now = self.wake = 0                 # microseconds
        self.steps = {}                          # pin -> times

    def pulse(self, gpio, on, off, cycles):
        self.delay, whole = self.wake - self.now, self.delay      # a new train starts from now, not from the last wake-up
        try:
            return super().pulse(gpio, on, off, cycles)
        finally:
            r = self.find(gpio)
            if r is self.recs[0] and r.next_micros > 0 and whole != self.delay and len(r.entries) == 1:
                r.next_micros += whole - self.delay               # the next pass takes the whole pause off
            self.delay = whole

    def until(self, now):
        while self.wake <= now and not self.wedged:
            before = [(r, r.next_level) for r in self.recs if r.active and r.entries[0][0]]
            self.run_pass()
            for r, level in before:
                if level == 1 and r.next_level == 0:
                    self.steps.setdefault(r.gpio, []).append(self.wake / 1e6)
            self.wake += max(self.delay, 1)
        self.now = now


class HandMoveTest(unittest.TestCase):
    def setUp(self):
        self.m = m = Pulses()
        self.todo, self.n = [], 0                # what happens when: (time, n, function)
        clock = SimpleNamespace(monotonic=lambda: m.now / 1e6, sleep=self.sleep, strftime=lambda f: "")
        thread = SimpleNamespace(Thread=self.thread, Lock=threading.Lock, Event=threading.Event)
        for what, name, new in (
                (lg, "tx_pulse", lambda h, pin, on, off, o, cyc: m.pulse(pin, on, off, cyc)), (lg, "tx_room", lambda h, p, k: m.room(p)),
                (lg, "tx_busy", lambda h, p, k: m.busy(p)), (lg, "gpiochip_open", lambda n: 1), (lg, "gpio_claim_output", lambda *a: 0),
                (lg, "gpio_claim_input", lambda *a: 0), (lg, "gpio_write", lambda *a: 0), (lg, "gpio_read", lambda *a: 0),
                (lg, "TX_PWM", 0), (ctl, "time", clock), (st, "time", clock), (ctl, "threading", thread)):
            p = mock.patch.object(what, name, new, create=True)
            p.start()
            self.addCleanup(p.stop)
        st.ANCHOR = st.TxAnchor()
        st.ANCHOR._thread = object()             # no real watcher thread
        for module in (arm, ctl):
            p = mock.patch.object(module, "ANCHOR", st.ANCHOR)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: setattr(st, "ANCHOR", st.TxAnchor()))
        self.c = ctl.ArmController()
        self.c.arm.homed = {"x", "y"}
        self.pose(kinematics.inverse(Point(300, 40, 120)))
        self.pins = {a: s.step_pin for a, s in self.c.arm.motors.items()}
        self.queue = []

    def pose(self, ang):
        for a, s in self.c.arm.motors.items():
            s.position = round(getattr(ang, a) / 360 * s.eff_spr)

    def thread(self, target, daemon=None):
        t = SimpleNamespace(alive=True, is_alive=lambda: t.alive)

        def start():
            self.queue.append((t, target))
        t.start = start
        return t

    def sleep(self, s):
        end = self.m.now + max(1, round(s * 1e6))
        while self.todo and self.todo[0][0] <= end:
            at, _n, fn = heapq.heappop(self.todo)
            self.m.until(max(at, self.m.now))
            fn()
        self.m.until(end)

    def at(self, seconds, fn):
        self.n += 1
        heapq.heappush(self.todo, (round(seconds * 1e6), self.n, fn))

    def play(self, seconds):
        """Run whatever threads were started, one after the other, until this time."""
        while self.m.now < seconds * 1e6:
            if self.queue:
                t, target = self.queue.pop(0)
                target()
                t.alive = False
            else:
                self.sleep(0.005)

    def hold(self, start, end, speed, cart=None, rates=None, halt=True):
        mm, base, joint, ramp = SPEEDS[speed]
        cart = cart and [v * mm for v in cart]
        rates = rates and {a: v * (base if a == "z" else joint) for a, v in rates.items()}
        t = start
        while t < end:
            self.at(t, lambda: self.c.jog(rates=rates, cart=cart, arm_frame=True, ramp_s=ramp))
            t += 0.1
        if halt:
            self.at(end, lambda: self.c.jog())

    def gaps(self, axis, start, end):
        t = [x for x in self.m.steps.get(self.pins[axis], []) if start < x < end]
        return [b - a for a, b in zip(t, t[1:])]

    # --- even steps ----------------------------------------------------------
    def test_steps_are_even_at_the_fine_speed(self):
        for axis, rate in (("z", 2.0), ("y", 1.5), ("x", -1.5)):
            with self.subTest(axis=axis):
                self.setUp()
                self.hold(0, 2.0, "fine", rates={axis: 1 if rate > 0 else -1})
                self.play(3)
                gaps, pace = self.gaps(axis, 0.4, 1.9), 360 / abs(rate) / self.c.arm.motors[axis].eff_spr
                self.assertAlmostEqual(statistics.mean(gaps) / pace, 1, delta=0.01)
                self.assertLess(max(gaps), pace * 1.1 + 5e-5)
                self.assertGreater(min(gaps), pace * 0.9 - 5e-5)
                self.assertFalse(self.m.wedged)

    def test_steps_are_even_when_an_axis_moves_ten_times_slower_still(self):
        """2.2 steps for each 40 ms slice: sent as 2, 2, 2, 2, 3 in equal times, the pace would jump by half."""
        self.hold(0, 3.0, "fine", rates={"y": 0.1})
        self.play(4)
        gaps, pace = self.gaps("y", 0.5, 2.9), 360 / 0.15 / self.c.arm.motors["y"].eff_spr
        self.assertAlmostEqual(statistics.mean(gaps) / pace, 1, delta=0.02)
        self.assertLess(max(abs(g / pace - 1) for g in gaps), 0.12)

    def test_steps_are_even_for_a_slow_axis_of_a_straight_move(self):
        self.hold(0, 2.0, "fine", cart=(0, 0, 1))
        self.play(3)
        for axis in "xy":
            gaps = self.gaps(axis, 0.4, 1.9)
            self.assertGreater(len(gaps), 30)
            near = [statistics.median(gaps[max(0, i - 5):i + 6]) for i in range(len(gaps))]      # the pace changes slowly by itself
            uneven = max(abs(g / n - 1) for g, n in zip(gaps, near))
            self.assertLess(uneven, 0.15, axis)

    def test_without_the_ramp_it_is_the_old_jog(self):
        """What armd asks for: the same slices as ever, filling 40 ms each, and the old acceleration."""
        calls = []
        self.c.arm.jog_slice = lambda steps, dt, **kw: calls.append((steps, dt, kw)) or dict(steps)
        self.at(0, lambda: self.c.jog(rates={"z": 15}))
        self.play(1)
        v = want = carry = 0
        target = 15 / 360 * self.c.arm.motors["z"].eff_spr
        for i, (steps, dt, kw) in enumerate(calls):
            v = jog.slew(v, target if i * ctl.JOG_DT < 0.25 else 0.0, 50000.0, 0.04, 0.0)
            want, carry = jog.take_steps(v, 0.04, carry)
            self.assertEqual((steps, dt, kw), ({"z": want} if want else {}, 0.04, {}), i)
        self.assertIn(len(calls), (10, 11, 12))

    # --- soft start, dead-man, STOP ------------------------------------------
    def test_soft_start_and_stop(self):
        for speed in SPEEDS:
            with self.subTest(speed=speed):
                self.setUp()
                ramp = SPEEDS[speed][3]
                self.hold(0, 1.0, speed, rates={"z": 1})
                self.play(2)
                full = SPEEDS[speed][1] / 360 * self.c.arm.motors["z"].eff_spr
                t = self.m.steps[self.pins["z"]]
                pace = [sum(a <= x < a + 0.1 for x in t) / 0.1 / full for a in (0, 0.5, 1.02)]
                self.assertLess(pace[0], 0.5)
                self.assertAlmostEqual(pace[1], 1, delta=0.05)
                self.assertTrue(0.2 < pace[2] < 0.98, pace)
                self.assertTrue(1.0 < t[-1] < 1.0 + ramp + 0.12, t[-1])
                self.assertFalse(self.c._move_lock.locked())

    def test_it_stops_by_itself_when_nothing_more_comes(self):
        for speed in SPEEDS:
            with self.subTest(speed=speed):
                self.setUp()
                self.hold(0, 0.95, speed, cart=(1, 0, 0), halt=False)          # the last order comes at 0.9 s
                self.play(3)
                last = max(max(t) for t in self.m.steps.values())
                self.assertTrue(1.1 < last < 0.9 + ctl.JOG_TTL + SPEEDS[speed][3] + 0.12, last)
                self.assertFalse(self.c.moving)

    def test_emergency_stop(self):
        for what in ("hold", "tap"):
            with self.subTest(what=what):
                self.setUp()
                if what == "hold":
                    self.hold(0, 0.1, "fast", rates={"z": 1}, halt=False)
                else:
                    for t in (0.0, 0.01, 0.02):
                        self.at(t, lambda: self.c.nudge(rates={"z": 5}))
                self.at(0.1, self.c.disable)
                self.at(0.3, self.c.enable)
                self.play(1.5)
                self.assertTrue(0.05 < max(self.m.steps[self.pins["z"]]) < 0.105)
                self.assertEqual((self.c._nudges, self.c._move_lock.locked(), self.c.arm.homed), ([], False, set()))

    def test_limits(self):
        lo, hi = self.c.arm._limits["y"]
        y = self.c.arm.motors["y"]
        for what in ("hold", "tap"):
            y.position = hi - 20
            self.c.homed = {"x", "y"}
            self.hold(self.m.now / 1e6, self.m.now / 1e6 + 1, "fast", rates={"y": 1}) if what == "hold" else \
                self.at(self.m.now / 1e6, lambda: self.c.nudge(rates={"y": 0.2}))
            with self.assertLogs("armd.ctrl", "WARNING") as log:
                self.play(self.m.now / 1e6 + 2)
            self.assertEqual(y.position, hi, what)
            self.assertIn("jog: axis y hit its travel limit", log.output[0])

    # --- a short tap ----------------------------------------------------------
    def tip(self):
        return kinematics.forward(JointAngles(*(self.c.arm.motors[a].angle for a in "xyz")))

    def test_a_tap_is_always_the_same_small_move(self):
        for cart in ((1, 0, 0), (0, -1, 0), (0, 0, 1)):
            for taps in (1, 3):
                with self.subTest(cart=cart, taps=taps):
                    self.setUp()
                    a = self.tip()
                    for i in range(taps):
                        self.at(i * 0.12, lambda: self.c.nudge(cart=cart, arm_frame=True))      # faster than one lasts
                        self.at(i * 0.12 + 0.05, lambda: self.c.jog())                          # and the finger is off
                    self.play(2)
                    b = self.tip()
                    self.assertAlmostEqual(((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2) ** 0.5, taps, delta=0.1 * taps)
        self.setUp()
        z = self.c.arm.motors["z"]
        before = z.position
        self.at(0, lambda: self.c.nudge(rates={"z": 0.2}))
        self.play(1)
        self.assertEqual(z.position - before, round(0.2 / 360 * z.eff_spr))
        self.assertEqual(len(self.m.steps[self.pins["z"]]), z.position - before)               # every step was really sent

    def test_a_tap_starts_and_ends_gently(self):
        self.assertEqual([sum(jog.nudge_slices(n, 5)) for n in (87, -87, 1, 0)], [87, -87, 1, 0])
        s = jog.nudge_slices(100, 5)
        self.assertTrue(s[0] < s[1] < s[2] > s[3] > s[4] > 0, s)

    def test_a_tap_while_something_else_moves_is_dropped(self):
        self.c._move_lock.acquire()
        with mock.patch.object(self.c, "_move_lock", SimpleNamespace(acquire=lambda timeout: False)):
            self.at(0, lambda: self.c.nudge(rates={"z": 0.2}))
            with self.assertLogs("armd.ctrl", "WARNING"):
                self.play(0.5)
        self.assertEqual((self.c._nudges, self.m.steps), ([], {}))

    def test_refused_as_a_jog(self):
        self.c.arm.homed = set()
        with self.assertRaisesRegex(RuntimeError, "home x & y"):
            self.c.nudge(cart=(1, 0, 0))
        self.c.estopped = True
        with self.assertRaisesRegex(RuntimeError, "e-stopped"):
            self.c.nudge(rates={"z": 1})

    def test_the_speeds_are_those_of_the_machine(self):
        try:
            from moneysort import machine
        except ImportError:
            self.skipTest("OpenCV not installed")
        self.assertEqual(machine.SPEEDS, SPEEDS)


if __name__ == "__main__":
    unittest.main()
