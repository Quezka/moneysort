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

from moneysort.domain import kinematics
from moneysort.domain.kinematics import JointAngles, Point
from moneysort.job import CoinJob, Stopped
from moneysort.rates import Rates
from moneysort.recognise import DeepSeek
from moneysort.settings import DATA, Settings
from moneysort.tally import Tally

log = logging.getLogger("moneysort.machine")

STATE_S, PICTURE_S = 0.2, 0.15
QUIET_S = 5.0                # the screen sends something every second; after this long it is frozen
JOG_MM_S = 80.0


class Refusal(Exception):
    """The command cannot be done now; the text is for the person at the screen."""


class Machine:
    def __init__(self, rig, settings=None, tally=None, recogniser=None, photos=None, system=None, rates=None):
        self.rig, self.arm = rig, rig.arm
        self.set = settings or Settings()
        self.tally = tally or Tally(os.path.join(DATA, "tally.jsonl"))
        self.rates = rates or Rates(os.path.join(os.path.dirname(os.path.abspath(self.set.path)), "rates.json"))
        self._closing = threading.Event()
        self.recogniser = recogniser or DeepSeek()
        self.job = CoinJob(rig, self.set, self.tally, self.recogniser, photos)
        self._system = system or (lambda what: subprocess.Popen(["sudo", "-n", "systemctl", what]))
        self._task, self._task_name = None, None
        self._seen = None                       # the coin observed in calibration step 1
        self._notice = {"n": 0, "text": "", "bad": False}
        self._lock = threading.Lock()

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
            fn(**{k: v for k, v in cmd.items() if k != "do"})
        except Exception as e:
            log.warning("command %s refused: %s", name, e)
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

    def _background(self, name, fn, done=None):
        """Moves take seconds; run them aside so that STOP is always heard."""
        self._free()

        def run():
            try:
                fn()
                if self.arm.status()["estopped"]:
                    return                              # a stopped move ends quietly: do not call it done
                if done:
                    self.tell(done)
            except Stopped:
                pass
            except Exception as e:
                log.warning("%s failed: %s", name, e)
                self.tell(str(e) or type(e).__name__, bad=True)
        self._task_name = name
        self._task = threading.Thread(target=run, daemon=True, name=name)
        self._task.start()

    def _do_stop(self, **_ignored):
        self.arm.disable()                              # first, and on its own
        self.job.stop()
        if self.rig.gripper:
            self.rig.gripper.release()
        self._seen = None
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

    def _do_jog(self, out=0.0, side=0.0, up=0.0, base=0.0, shoulder=0.0, elbow=0.0):
        """Hold to move: the arm stops by itself unless this is repeated. Speeds from -1 to 1."""
        self._free()
        v = [max(-1.0, min(1.0, float(x))) for x in (out, side, up, base, shoulder, elbow)]
        if any(v[:3]):
            self.arm.jog(cart=[x * JOG_MM_S for x in v[:3]], arm_frame=True)
        else:
            self.arm.jog(rates={"z": v[3] * 15, "y": v[4] * 8, "x": v[5] * 8})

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

    def _do_pump(self, on):
        self._free()
        if self.rig.gripper is None:
            raise Refusal("no pump fitted")
        self.rig.gripper.grip(3.0) if on else self.rig.gripper.release()    # releases by itself after 3 s

    def _do_new_count(self):
        """Count from zero, for when the counted coins have been taken away."""
        self._free()
        self.tally.reset()

    def _do_save_rate(self, currency, value):
        self.rates.save(currency, value)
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
            "coin_seen": self._seen is not None,
            "rows": self.tally.rows(), "unknown": self.tally.unknown, "totals": self.tally.totals(),
            "euro": self.rates.euro(*self.tally.exchangeable()), "rates_download": self.set["rates_download"],
            "drop_taught": self.set["drop_mm"] is not None,
            "language": self.set["language"], "notice": notice,
        }

    def watch_rates(self):
        """Keep the exchange rates fresh, aside. Only the real machine does it: never a test or a simulation."""
        threading.Thread(target=self.rates.keep_fresh, args=(lambda: self.set["rates_download"], self._closing),
                         daemon=True, name="rates").start()

    def close(self):
        self._closing.set()
        self.job.stop()
        self.job.join(30)
        if self._task is not None:
            self._task.join(30)
        self.rig.camera.close()
        if self.rig.gripper:
            self.rig.gripper.close()
        self.arm.close()


def serve(conn, machine):
    """Run until the screen goes away. Sending has its own thread: a slow screen cannot hold up a STOP."""
    done = threading.Event()

    def send():
        next_state = next_picture = 0.0
        while not done.wait(0.02):
            now, msg = time.monotonic(), {}
            try:
                if now >= next_state:
                    msg["state"], next_state = machine.state(), now + STATE_S
                if now >= next_picture:
                    msg["picture"], next_picture = machine.rig.camera.jpeg(), now + PICTURE_S
            except Exception:
                log.exception("could not read the state")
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
            elif time.monotonic() - heard > QUIET_S and machine.job.running and machine.job._go.is_set():
                log.error("nothing from the screen: pausing")
                machine.job.pause()
    except (EOFError, OSError):
        log.warning("the screen is gone: ending")
    finally:
        done.set()
        machine.close()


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
        s = Settings()
        machine = Machine(real_rig(s), s, photos=os.path.join(DATA, "photos"))
        machine.watch_rates()
    serve(conn, machine)
