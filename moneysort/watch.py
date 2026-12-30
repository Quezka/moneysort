"""Turns what the machine process already knows into events: states that changed, warnings of the arm, the Pi itself.

`Watch.look` is called with every state sent to the screen, five times a second, and asks the hardware nothing.
"""
import glob
import logging
import shutil
import threading
import time

from moneysort.interface.dashboard import cpu_temp_c, ip_addr

JOINTS = {"x": "elbow", "y": "shoulder", "z": "base"}
CALM_S = 1.0                    # a home switch counts as settled after this long without a change
FLICKER_S = 60.0                # one that never settles is reported this often
HOMING_CHANGES = 6              # homing touches and leaves the switch by itself
HAND_S = 0.6                    # a hand move is over this long after the last command
CAMERA_S, CAMERA_START_S = 3.0, 20.0
PI_S = 10.0


class Watch:
    def __init__(self, events, clock=time.monotonic):
        self.ev, self.clock = events, clock
        self._lock = threading.Lock()
        self._switch = {}                       # axis -> [settled value, last value, first change, last, how many, homing]
        self._camera, self._camera_since, self._mode = None, None, None
        self._start = clock()
        self._pump = False
        self._hand = None                       # [start, last command, ways]

    def hand(self, ways):
        """The arm took a hold-to-move command; they come ten times a second."""
        now = self.clock()
        with self._lock:
            if self._hand:
                self._hand[1] = now
                self._hand[2] += [w for w in ways if w not in self._hand[2]]
            elif ways:
                self._hand = [now, now, list(ways)]
                self.ev.add("hand_start", way=list(ways))

    def hand_over(self):
        """The hand move has ended, by itself or because of a STOP."""
        hand, self._hand = self._hand, None
        if hand:
            self.ev.add("hand_end", way=hand[2], seconds=round(hand[1] - hand[0], 1))

    def look(self, switches, camera_ok, camera_mode, camera_error, gripping, moving, homing):
        if not self._lock.acquire(blocking=False):
            return
        try:
            now = self.clock()
            for axis, value in switches.items():
                self._look_switch(axis, bool(value), homing, now)
            self._look_camera(camera_ok, camera_mode, camera_error, now)
            if gripping != self._pump:
                self._pump = gripping
                self.ev.add("pump_on" if gripping else "pump_off")
            if self._hand and not moving and now - self._hand[1] > HAND_S:
                self.hand_over()
        finally:
            self._lock.release()

    def _look_switch(self, axis, value, homing, now):
        s = self._switch.get(axis)
        if s is None:
            self._switch[axis] = [value, value, now, now, 0, False]
            return
        if value != s[1]:
            if not s[4]:
                s[2] = now
            s[1], s[3], s[4] = value, now, s[4] + 1
        s[5] = s[4] > 0 and (s[5] or homing)
        if not s[4] or homing or (now - s[3] < CALM_S and now - s[2] < FLICKER_S):
            return
        joint = JOINTS.get(axis, axis)
        if s[4] > (HOMING_CHANGES if s[5] else 2):
            self.ev.add("switch_flicker", joint=joint, changes=s[4], seconds=round(s[3] - s[2], 1), pressed=value)
        elif value != s[0]:
            self.ev.add("switch_on" if value else "switch_off", joint=joint)
        s[0], s[4], s[5] = value, 0, False

    def _look_camera(self, ok, mode, error, now):
        if ok:
            if self._camera is not True:
                self.ev.clear("camera_lost")
                self.ev.add("camera_on", mode=mode)
            elif mode != self._mode:
                self.ev.add("camera_mode", mode=mode)
            self._camera, self._camera_since, self._mode = True, None, mode
            return
        self._camera_since = self._camera_since or now
        # at the start it takes a while, and a short gap is not a loss
        if self._camera is not False and now - self._camera_since >= (CAMERA_S if self._camera else CAMERA_START_S):
            self._camera = False
            self.ev.alarm("camera_lost", why=error)


class ArmLog(logging.Handler):
    """The arm code is shared with the old program and only writes to the Python log: listen to that."""

    def __init__(self, events):
        super().__init__()
        self.ev = events
        logging.getLogger("armd").addHandler(self)

    def emit(self, r):
        try:
            msg = str(r.msg)
            if msg.startswith(("jog: axis", "limit: axis")):
                self.ev.add("travel_limit", again=3, joint=JOINTS.get(r.args[0], r.args[0]))
            elif msg.startswith("RECOVERY") or (msg == "%s failed: %s" and "TX queue" in str(r.args[1])):
                self.ev.alarm("arm_fault", why=r.getMessage())
            elif msg.startswith("pulse queue cleared"):
                self.ev.clear("arm_fault")
            elif r.levelno >= logging.ERROR and not msg.startswith("find_home"):    # homing reports that itself
                self.ev.add("arm_error", again=5, why=r.getMessage())
        except Exception:
            self.handleError(r)

    def off(self):
        logging.getLogger("armd").removeHandler(self)


def _file(pattern):
    for path in glob.glob(pattern):
        try:
            with open(path) as f:
                yield path, f.read().strip()
        except OSError:
            continue


def read_pi(folder):
    """{temp, free (GB), ip, weak, slow, was_weak}; None where the system does not say."""
    weak = slow = was_weak = None
    for path, name in _file("/sys/class/hwmon/hwmon*/name"):
        if name == "rpi_volt":
            weak = any(v == "1" for _, v in _file(path[:-4] + "in0_lcrit_alarm"))
    for _, v in _file("/sys/devices/platform/soc*/soc*firmware/get_throttled"):
        bits = int(v, 16)
        weak, slow, was_weak = bool(weak) or bool(bits & 1), bool(bits & 0b1110), bool(bits & 1 << 16)
    ip = ip_addr()                              # asks the system for its route only: nothing is sent
    try:
        free = round(shutil.disk_usage(folder).free / 1e9, 1)
    except OSError:
        free = None
    return {"temp": cpu_temp_c() or None, "free": free, "weak": weak, "slow": slow, "was_weak": was_weak,
            "ip": "" if ip in ("?", "0.0.0.0") or ip.startswith("127.") else ip}


class PiWatch:
    """The computer: heat, power, disk, network. Only small files of the system are read."""

    def __init__(self, events):
        self.ev = events
        self._ip, self._gone = None, 0
        self._slow = self._was_weak = None

    def look(self, now):
        if now["temp"] is not None:
            if now["temp"] >= 80:
                self.ev.alarm("hot", temp=round(now["temp"]))
            elif now["temp"] < 72:
                self.ev.clear("hot")
        if now["weak"] is not None:
            self.ev.alarm("undervoltage") if now["weak"] else self.ev.clear("undervoltage")
        if now["was_weak"] and self._was_weak is False and not now["weak"]:
            self.ev.add("undervoltage_brief")
        self._was_weak = now["was_weak"]
        if now["slow"] is not None and now["slow"] != bool(self._slow):
            self.ev.add("throttled" if now["slow"] else "throttled_end")
        self._slow = now["slow"]
        if now["free"] is not None:
            if now["free"] < 1:
                self.ev.alarm("disk_full", free=now["free"])
            elif now["free"] > 1.2:
                self.ev.clear("disk_full")
        self._gone = 0 if now["ip"] else self._gone + 1
        if now["ip"] and now["ip"] != self._ip:
            self._ip = now["ip"]
            self.ev.add("network_on", ip=now["ip"])
        elif self._gone == (3 if self._ip else 6) and self._ip != "":       # not for a gap of a few seconds
            self._ip = ""
            self.ev.add("network_lost")

    def run(self, folder, stop):
        """Body of a thread, until the event `stop`."""
        while not stop.is_set():
            try:
                self.look(read_pi(folder))
            except Exception as e:
                self.ev.add("internal_error", again=60, why=str(e) or type(e).__name__)
            stop.wait(PI_S)
