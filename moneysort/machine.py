"""The machine process: the only owner of the arm, camera, pump and counting job.

`Machine.do(command)` takes one command from the screen, `Machine.state()` is everything the screen shows,
`serve(conn, machine)` joins the two over a local pipe. Commands are dicts {"do": name, ...}.

STOP is handled right in the thread that reads the pipe, never queued behind a move: it cuts the motors first
and tidies up afterwards. Losing the screen ends the job after the move in progress.
"""
import logging
import os
import subprocess
import threading
import time
from types import SimpleNamespace

from moneysort.camera_settings import CameraSettings
from moneysort.domain import kinematics
from moneysort.domain.kinematics import JointAngles, Point
from moneysort.events import Events
from moneysort.job import CoinJob, Stopped
from moneysort.library import Library
from moneysort.rates import Rates
from moneysort.recognise import DeepSeek
from moneysort.settings import DATA, ROOT, Settings
from moneysort.tally import Tally
from moneysort.teach import Teacher
from moneysort.trial import Trial
from moneysort.watch import ArmLog, PiWatch, Watch

log = logging.getLogger("moneysort.machine")

STATE_S, PICTURE_S = 0.2, 0.15
QUIET_S = 5.0                # the screen sends something every second; after this long it is frozen
# Moving by hand: (nozzle mm/s, base deg/s, shoulder and elbow deg/s, seconds to full speed and back)
SPEEDS = {"fine": (12.0, 2.0, 1.5, 0.2), "fast": (50.0, 10.0, 5.0, 0.3)}
NUDGE_MM, NUDGE_DEG = 1.0, 0.2      # what a short tap moves at the fine speed
PRESSED = {     # commands that are a button, by the name on it; the others are noted by what they change
    "enable": "Motors on", "home": "Home", "start": "Start", "pause": "Pause", "resume": "Resume",
    "go_look": "Go above the pile", "go_drop": "Go to the drop place", "save_drop": "Save this place",
    "calibrate_look": "Look at the coin", "calibrate_touch": "Save the touch", "pump": "Test the pump",
    "test_coin": "Test the coin", "photo_coin": "Photo only", "approach": "Go closer",
    "new_count": "New count", "reboot": "Restart", "poweroff": "Power off",
}


class Refusal(Exception):
    """The command cannot be done now; the text is for the person at the screen."""


class Machine:
    def __init__(self, rig, settings=None, tally=None, recogniser=None, photos=None, system=None, rates=None,
                 events=None):
        self.rig, self.arm = rig, rig.arm
        self.set = settings or Settings()
        self.tally = tally or Tally(os.path.join(DATA, "tally.jsonl"))
        self.rates = rates or Rates(os.path.join(os.path.dirname(os.path.abspath(self.set.path)), "rates.json"))
        folder = os.path.dirname(os.path.abspath(self.set.path))
        self.events = events or Events(os.path.join(folder, "events"))
        if not events:
            self.events.begin(version())
        self.rates.events = self.events
        self.set.changed = lambda key, old, new: key == "camera" or self.events.add("setting", name=key, old=old, new=new)
        self.watch, self._arm_log = Watch(self.events), ArmLog(self.events)
        self._closing = threading.Event()
        self.recogniser = recogniser or DeepSeek(edges=lambda: self.set["red_edges"])
        self.job = CoinJob(rig, self.set, self.tally, self.recogniser, photos, self.events)
        self.trial = Trial(rig.camera, self.set, self.recogniser, os.path.join(folder, "tests"), self.events,
                           self._nozzle_height)
        self.library = Library(os.path.join(folder, "samples"))        # the user's own coins: counting and testing
        self.job.library = self.trial.library = self.library
        self.teacher = Teacher(rig.camera, self.set, self.library, self.events)
        self._system = system or (lambda what: subprocess.Popen(["sudo", "-n", "systemctl", what]))
        self._task, self._task_name = None, None
        self._seen = None                       # the coin observed in calibration step 1
        self._notice = {"n": 0, "text": "", "bad": False}
        self._lock = threading.Lock()
        self.sensor = CameraSettings(rig.camera, self.set, self.events, self.tell)

    # --- commands -----------------------------------------------------------
    def do(self, cmd):
        """Run one command. Never raises: a refusal becomes a notice on the screen."""
        name = cmd.get("do") if isinstance(cmd, dict) else None
        if name == "ping":
            return
        fn = getattr(self, f"_do_{name}", None) if isinstance(name, str) else None
        try:
            if fn is None:
                raise Refusal(f"unknown command {name!r}")
            button = cmd.get("what") if name == "system" else name
            if button in PRESSED:
                self.events.add("op_" + button, button=PRESSED[button])
            fn(**{k: v for k, v in cmd.items() if k != "do"})
        except Exception as e:
            log.warning("command %s refused: %s", name, e)
            self.events.add("refused", again=3, why=str(e) or type(e).__name__)
            self.tell(str(e) or type(e).__name__, bad=True)

    def tell(self, text, bad=False):
        with self._lock:
            self._notice = {"n": self._notice["n"] + 1, "text": text, "bad": bad}

    @property
    def busy(self):
        return self.job.running or (self._task is not None and self._task.is_alive())

    def _free(self):
        if self.busy:
            raise Refusal("the machine is busy: stop it first")

    def _background(self, name, fn, done=None, moves=True):
        """Moves take seconds; run them aside so that STOP is always heard. `moves` False: works with the motors off."""
        self._free()

        t0 = time.monotonic()

        def note(how):
            self.events.add(f"{name}_{how}", seconds=round(time.monotonic() - t0, 1))

        def run():
            if name == "homing":                            # tried again: this time decides
                self.events.clear("homing_failed", acked=True)
            self.events.add(f"{name}_start")
            try:
                fn()
                if moves and self.arm.status()["estopped"]:
                    note("stopped")
                    return                              # a stopped move ends quietly: do not call it done
                note("done")
                if done:
                    self.tell(done)
            except Stopped:
                note("stopped")
            except Exception as e:
                log.warning("%s failed: %s", name, e)
                (self.events.alarm if name == "homing" else self.events.add)(f"{name}_failed", why=str(e) or type(e).__name__)
                self.tell(str(e) or type(e).__name__, bad=True)
        self._task_name = name
        self._task = threading.Thread(target=run, daemon=True, name=name)
        self._task.start()

    def _do_stop(self, **_ignored):
        self.arm.disable()                              # first, and on its own
        self.job.stop()
        self.trial.stop()
        self.teacher.stop()
        if self.rig.gripper:
            self.rig.gripper.release()
        self._seen = None
        self.events.add("op_stop")
        self.watch.hand_over()
        self.tell("stopped: motors off", bad=True)

    def _do_enable(self):
        self._free()
        self.arm.enable()
        self.tell("motors on: home the arm before using it")

    def _do_start(self, mode="count"):
        self._free()
        self.job.start(mode)

    def _do_pause(self):
        self.job.pause()

    def _do_resume(self):
        self.job.resume()

    def _do_home(self):
        self._background("homing", self.arm.home, "the arm is home")

    @staticmethod
    def _hand_way(axes, names=("out", "side", "up", "base", "shoulder", "elbow")):
        """Six numbers from -1 to 1, one for each way to move by hand."""
        if not set(axes) <= set(names):
            raise ValueError(axes)
        return [max(-1.0, min(1.0, float(axes.get(n, 0.0)))) for n in names]

    def _hand_moves(self, v):
        names = (("Out", "In"), ("Left", "Right"), ("Up", "Down"), ("Base",) * 2, ("Shoulder",) * 2, ("Elbow",) * 2)
        self.watch.hand([n[x < 0] for x, n in zip(v, names) if x])

    def _do_jog(self, speed="fine", **axes):
        """Hold to move: the arm stops by itself unless this is repeated. Speeds from -1 to 1; all 0 = stop now."""
        v = self._hand_way(axes)
        mm, base, joint, ramp = SPEEDS[speed]
        if not any(v):
            if not self.busy and not self.arm.status()["estopped"]:
                self.arm.jog()
            return
        self._free()
        if self.arm.nudging:                    # the finger stayed down after a tap: it goes on in a moment
            return
        if any(v[:3]):
            self.arm.jog(cart=[x * mm for x in v[:3]], arm_frame=True, ramp_s=ramp)
        else:
            self.arm.jog(rates={"z": v[3] * base, "y": v[4] * joint, "x": v[5] * joint}, ramp_s=ramp)
        self._hand_moves(v)

    def _do_nudge(self, **axes):
        """A short tap: one small move, always the same."""
        v = self._hand_way(axes)
        self._free()
        if any(v[:3]):
            self.arm.nudge(cart=[x * NUDGE_MM for x in v[:3]], arm_frame=True)
        else:
            self.arm.nudge(rates={k: x * NUDGE_DEG for k, x in zip("zyx", v[3:])})
        self._hand_moves(v)

    def _tip(self):
        j = self.arm.status()["joints"]
        return kinematics.forward(JointAngles(j["x"], j["y"], j["z"]))

    def _homed(self):
        if not {"x", "y"} <= set(self.arm.status()["homed"]):
            raise Refusal("home the arm first")

    def _go(self, p):
        """Rise, turn, then come down: never sweep sideways while low."""
        self._homed()
        high = self.job._high_pose()

        def at(q):
            r = (q.x ** 2 + q.y ** 2) ** 0.5
            return Point(high.x * q.x / r, high.x * q.y / r, high.z)
        for q in (at(self._tip()), at(p), p):
            if self.arm.status()["estopped"]:
                raise Stopped
            self.arm.move_to(q, self.set["pps"])

    def _do_go_look(self):
        self._free()
        self._homed()
        x, z = self.set["look_mm"]
        self._background("moving", lambda: self._go(Point(x, 0.0, z)))

    def _do_go_drop(self, reject=False):
        self._free()
        p = self.set["reject_mm" if reject else "drop_mm"]
        if p is None:
            raise Refusal("teach the drop place first")
        self._homed()
        self._background("moving", lambda: self._go(Point(*p)))

    def _do_save_drop(self, reject=False):
        """The nozzle is now where the coins must be let go (`reject`: only those not recognised)."""
        self._free()
        self._homed()
        t = self._tip()
        if self.job.sees(t):
            raise Refusal("too near the pile: the coins would be counted again")
        self.set["reject_mm" if reject else "drop_mm"] = [round(t.x, 1), round(t.y, 1), round(t.z, 1)]
        self.tell("drop place saved")

    def _do_calibrate_look(self):
        self._free()
        self._homed()

        def look():
            self._seen = None
            self._seen = self.job.observe()
        self._background("calibrating", look, "coin seen: now move the nozzle until it touches the middle of the coin")

    def _do_calibrate_touch(self):
        self._free()
        self._homed()                                   # a stop since step 1 lost the position
        if self._seen is None:
            raise Refusal("look at the coin first")
        self.job.learn_touch(self._seen)
        self._seen = None
        self.tell("calibration saved")

    def _can_look(self):
        self._free()
        if self.arm.status()["moving"]:
            raise Refusal("the arm is moving: wait until it stands still")
        if not self.rig.camera.ok:
            raise Refusal(f"camera not ready: {self.rig.camera.error}")

    def _nozzle_height(self):
        return self._tip().z if {"x", "y"} <= set(self.arm.status()["homed"]) else None

    def _do_test_coin(self, ask=True):
        """Photograph the coin under the camera and ask what it is. Moves nothing, counts nothing."""
        self._can_look()
        self.trial.ready()
        self._background("testing", lambda: self.trial.run(ask), moves=False)

    def _do_photo_coin(self):
        """The same photo and figures, but nothing is asked: no request leaves the machine."""
        self._do_test_coin(ask=False)

    def _do_approach(self):
        """One move: above the coin nearest the middle, down to the photo distance."""
        self._can_look()
        if self.arm.status()["estopped"]:
            raise Refusal("the motors are off: enable them first")
        self._homed()
        self.trial.ready()                              # the last answer was about another view
        self._background("approaching", self.job.approach, "close to the coin: now press Test")

    def _do_teach(self, what, **args):
        """The page Teach a coin (teach.py). Moves nothing, sends nothing."""
        self.teacher.command(self, what, **args)

    def _do_pump(self, on):
        self._free()
        if self.rig.gripper is None:
            raise Refusal("no pump fitted")
        self.rig.gripper.grip(3.0) if on else self.rig.gripper.release()    # releases by itself after 3 s

    def _do_camera(self, **change):
        """The camera page (camera_settings.py). Works with the motors off; not while counting."""
        self._free()
        self.sensor.command(**change)

    def _do_new_count(self):
        """Count from zero, for when the counted coins have been taken away."""
        self._free()
        coins, totals, unknown = sum(r["count"] for r in self.tally.rows()), self.tally.totals(), self.tally.unknown
        self.tally.reset()
        self.events.add("count_cleared", coins=coins, unknown=unknown, totals=totals)

    def _do_ack_alarms(self):
        self.events.acknowledge()

    def _do_save_rate(self, currency, value):
        old = self.rates.rate(currency) if isinstance(currency, str) else None
        self.rates.save(currency, value)
        self.events.add("rate_typed", currency=currency, old=old and str(old[0]), new=str(self.rates.rate(currency)[0]))
        self.tell("exchange rate saved")

    def _do_rates_download(self, on):
        if not isinstance(on, bool):
            raise Refusal("unknown command")
        self.set["rates_download"] = on

    def _do_language(self, value):
        if value not in ("it", "en"):
            raise Refusal("no such language")
        self.set["language"] = value

    def _do_system(self, what):
        if what not in ("reboot", "poweroff"):
            raise Refusal("unknown command")
        self._free()
        self._system(what)

    # --- state --------------------------------------------------------------
    def state(self):
        st = self.arm.status()
        task = self._task_name if self._task is not None and self._task.is_alive() else None
        j, tip = st["joints"], self._tip()
        with self._lock:
            notice = dict(self._notice)
        cam, grip = self.rig.camera, self.rig.gripper
        self.watch.look(st["home"], cam.ok, cam.desc, cam.error, bool(grip and grip.gripping), st["moving"],
                        task == "homing")
        return {
            "running": self.job.running, "waiting": self.job.waiting, "phase": self.job.phase, "task": task,
            "message": self.job.message, "current": self.job.current, "target": self.job.target,
            "pausing": self.job.running and not self.job._go.is_set() and not self.job.waiting,
            "estopped": st["estopped"], "homed": {"x", "y"} <= set(st["homed"]), "moving": st["moving"],
            "joints": {k: round(v, 1) for k, v in j.items()}, "tip": [round(tip.x), round(tip.y), round(tip.z)],
            "switches": st["home"], "arm_error": st["debug"]["last_error"],
            "camera": {"ok": self.rig.camera.ok, "error": self.rig.camera.error, "desc": self.rig.camera.desc},
            "pump": self.rig.gripper is not None,
            "calibrated": self.set["tool_offset_mm"] is not None and self.set["touch_margin_mm"] is not None,
            "coin_seen": self._seen is not None, "test": self.trial.state(), "teach": self.teacher.state(),
            "rows": self.tally.rows(), "unknown": self.tally.unknown, "totals": self.tally.totals(),
            "euro": self.rates.euro(*self.tally.exchangeable()), "rates_download": self.set["rates_download"],
            "drop_taught": self.set["drop_mm"] is not None,
            "language": self.set["language"], "notice": notice, "events": self.events.state(),
            "sensor": self.sensor.state(),
        }

    def watch_rates(self):
        """Keep the exchange rates fresh, aside. Only the real machine does it: never a test or a simulation."""
        threading.Thread(target=self.rates.keep_fresh, args=(lambda: self.set["rates_download"], self._closing),
                         daemon=True, name="rates").start()

    def watch_pi(self):
        """Note when the computer gets hot, weak, full or loses the network. Only on the real machine."""
        threading.Thread(target=PiWatch(self.events).run, args=(self.events.folder, self._closing), daemon=True,
                         name="pi").start()

    def close(self):
        self._closing.set()
        self.job.stop()
        self.trial.stop()
        self.teacher.stop()
        self.job.join(30)
        if self._task is not None:
            self._task.join(30)
        self.sensor.save()
        self.rig.camera.close()
        if self.rig.gripper:
            self.rig.gripper.close()
        self.arm.close()
        self._arm_log.off()
        self.events.close()


def serve(conn, machine):
    """Run until the screen goes away. Sending has its own thread: a slow screen cannot hold up a STOP."""
    done = threading.Event()

    def send():
        next_state = next_picture = 0.0
        photo = crop = None                             # the last photos of a coin test and of teaching that were sent
        while not done.wait(0.02):
            now, msg = time.monotonic(), {}
            try:
                if now >= next_state:
                    msg["state"], next_state = machine.state(), now + STATE_S
                    if machine.trial.photo is not photo:
                        msg["photo"] = photo = machine.trial.photo
                    if machine.teacher.photo is not crop:
                        msg["crop"] = crop = machine.teacher.photo
                if now >= next_picture:
                    msg["picture"], next_picture = machine.rig.camera.jpeg(), now + PICTURE_S
            except Exception as e:
                log.exception("could not read the state")
                machine.events.add("internal_error", again=5, why=str(e) or type(e).__name__)
                next_state = now + 1
                continue
            if msg:
                try:
                    conn.send(msg)
                except (OSError, ValueError):
                    return
    threading.Thread(target=send, daemon=True, name="send").start()
    heard = time.monotonic()
    try:
        while True:
            if conn.poll(0.1):
                machine.do(conn.recv())
                heard = time.monotonic()
                machine.sensor.tick()
            elif time.monotonic() - heard > QUIET_S and machine.job.running and machine.job._go.is_set():
                log.error("nothing from the screen: pausing")
                machine.events.add("screen_silent")
                machine.job.pause()
            else:
                machine.sensor.tick()
    except (EOFError, OSError):
        log.warning("the screen is gone: ending")
        machine.events.add("screen_closed")
    finally:
        done.set()
        machine.close()


def version():
    """The commit this program is from, or ""."""
    git = os.path.join(ROOT, ".git")
    try:
        with open(os.path.join(git, "HEAD")) as f:
            head = f.read().strip()
        if head.startswith("ref: "):
            with open(os.path.join(git, head[5:])) as f:
                head = f.read().strip()
        return head[:7]
    except OSError:
        return ""


def real_rig(settings):
    """The actual hardware. Claims the pins; moves nothing."""
    from moneysort.app.controller import ArmController
    from moneysort.config import PUMP_PIN, VALVE_PIN
    from moneysort.hardware.camera import Camera
    from moneysort.hardware.gripper import Gripper
    arm = ArmController()
    grip = Gripper(arm.arm.h, PUMP_PIN, VALVE_PIN) if settings["pump_fitted"] else None
    return SimpleNamespace(arm=arm, camera=Camera(), gripper=grip)


def main(conn, simulated=False):
    """Entry point of the process."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if simulated:
        import tempfile

        from moneysort import sim
        d = tempfile.mkdtemp(prefix="moneysort-sim-")          # never mix pretend coins into the real count
        s = Settings(os.path.join(d, "settings.json"))
        s["tool_offset_mm"], s["touch_margin_mm"] = [sim.CAM_OUT, sim.CAM_SIDE], sim.CAM_UP
        s["drop_mm"], s["rates_download"] = list(sim.DROP), False
        keys = ("EUR:2", "USD:0.25", "RUB:5", "USD:0.01", "EUR:2", "JPY:100", "EUR:0.2")
        machine = Machine(sim.rig(keys, speed=0.5, homed=False), s, Tally(os.path.join(d, "tally.jsonl")),
                          sim.SimRecogniser(delay=1.0), system=lambda what: log.info("would %s", what))
        for currency, value in (("USD", "1.10"), ("RUB", "90")):       # pretend rates; the yen shows a missing one
            machine.rates.save(currency, value)
    else:
        events = Events(os.path.join(DATA, "events"))
        events.begin(version())
        try:
            s = Settings()
            machine = Machine(real_rig(s), s, photos=os.path.join(DATA, "photos"), events=events)
        except Exception as e:
            events.alarm("start_failed", latched=True, why=str(e) or type(e).__name__)
            events.close(clean=False)
            raise
        machine.watch_rates()
        machine.watch_pi()
    machine.library.warm()
    serve(conn, machine)
