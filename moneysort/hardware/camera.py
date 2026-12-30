"""RealSense D435 owned by the daemon: one process holds the camera and serves
frames to everything else (like armd is the single GPIO owner).

A background thread continuously grabs aligned depth+colour frames and keeps the
latest under a lock. `jpeg()` returns the latest colour as JPEG (for the MJPEG
feed); `detect()` runs coin detection on the latest frame and returns the coins
(camera-frame 3D) plus an annotated JPEG.

All heavy imports are guarded: if pyrealsense2 / OpenCV aren't installed or no
device is present, the Camera comes up `ok=False` with an `error` message and the
daemon keeps running arm-only.

`still()` takes one sharp colour picture. The normal stream has to stop for it, because USB 2 has no room for both.
Only the background thread ever starts or stops a stream; other threads ask it. Nobody who does not call `still()`
notices any difference.

Manual settings (hardware/controls.py) exist only after `controls.load()`; the old program never calls it. With a
manual exposure the metering on the coin stays off.
"""
import logging
import threading
import time

from moneysort.hardware.controls import Controls

try:
    import numpy as np
    import cv2
    from moneysort import vision
    import pyrealsense2 as rs            # last: sim.SimCamera needs the ones above, not this
    _LIBS = True
except ImportError as e:                 # noqa: F841 -- reported via Camera.error
    _LIBS = False
    _IMPORT_ERR = str(e)

# (depth w,h,fps), (colour w,h,fps). USB2 can't sustain colour 640@15 continuously
# (the colour stream stalls while depth keeps flowing), so use low fps -- the feed
# only polls a few fps anyway. USB3 first, then USB2-safe.
USB3 = [((640, 480, 30), (640, 480, 30))]
USB2 = [((480, 270, 6), (640, 480, 6)),
        ((480, 270, 6), (424, 240, 6)),
        ((480, 270, 15), (424, 240, 15))]

JPEG_Q = 70

# The modes for still() are read from the device. For reference, the D400 datasheet (table 4-7) gives the D435's colour
# camera on USB 2 at most 1280x720, at 6 or 15 fps; 1920x1080 needs USB 3.
STILL_TRIES = 2          # modes tried for one still before giving up
STILL_S = 30.0           # longest wait for a still

log = logging.getLogger("moneysort.camera")

# Colour tuning. Auto-WB is fine but needs time to settle -- a too-short warm-up
# locks it on a bad (often warm) value, and it re-does that on every reconnect.
# If auto still lands wrong for your lighting, set AUTO_WB=False and tune
# WHITE_BALANCE (Kelvin; lower = warmer correction).
AUTO_WB = True
WHITE_BALANCE = 4600
WARMUP_FRAMES = 30


class _Sensor:
    """The colour sensor as hardware/controls.py wants it: options by their name."""

    def __init__(self, sensor):
        self.s = sensor

    def supports(self, name):
        option = getattr(rs.option, name, None)
        return option is not None and self.s.supports(option)

    def range(self, name):
        r = self.s.get_option_range(getattr(rs.option, name))
        return r.min, r.max, r.step, r.default

    def get(self, name):
        return self.s.get_option(getattr(rs.option, name))

    def set(self, name, value):
        self.s.set_option(getattr(rs.option, name), value)


def still_modes(profiles, larger_than, usb3):
    """[(w, h, fps)] worth trying for a still, best first: the most pixels, then the frame rate.

    USB 2 gets the slowest rate, because faster streams stall there; USB 3 gets the fastest up to 30 (settles sooner).
    """
    found = set()
    for p in profiles:
        if p.stream_type() == rs.stream.color and p.format() == rs.format.bgr8 and p.fps() <= 30:
            v = p.as_video_stream_profile()
            if v.width() * v.height() > larger_than[0] * larger_than[1]:
                found.add((v.width(), v.height(), p.fps()))
    return sorted(found, key=lambda m: (-m[0] * m[1], -m[2] if usb3 else m[2]))


def rescale(px, py, r, old, new):
    """The same circle in a picture of another size from the same lens. `old`, `new`: intrinsics of the two pictures.

    Not just a ratio of the sizes: 640x480 is cut out of the middle of the wide sensor, 1280x720 is not.
    """
    return ((px - old.ppx) / old.fx * new.fx + new.ppx, (py - old.ppy) / old.fy * new.fy + new.ppy, r * new.fx / old.fx)


class _Metering:
    """Lets the automatic exposure look only at the coin while a still is taken, then puts its area back.

    The area is kept in the camera, so it is put back while the same stream still runs. An extra: whatever fails here,
    or is missing in an older library or camera, only means that the whole picture is metered, as always.
    """
    TRIES = 3                           # the camera may refuse before its first pictures

    def __init__(self, px, py, r, intr):
        self.circle, self.intr = (px, py, r), intr
        self.on, self.stuck = False, False      # metering the coin; could not be put back
        self._left, self._roi, self._before = self.TRIES, None, None

    def begin(self, profile):
        """Called at each of the first pictures, which are waited for anyway: this takes no extra time."""
        if self.on or not self._left:
            return
        self._left -= 1
        try:
            v = profile.get_stream(rs.stream.color).as_video_stream_profile()
            px, py, r = rescale(*self.circle, self.intr, v.get_intrinsics())
            h = r * 0.7                                             # a square inside the coin: nothing of the table
            w, t = v.width() - 1, v.height() - 1
            box = [int(x) for x in (max(0, px - h), max(0, py - h), min(w, px + h), min(t, py + h))]
            if box[2] - box[0] < 8 or box[3] - box[1] < 8:
                self._left = 0
                return
            sensor = profile.get_device().first_color_sensor().as_roi_sensor()
            before = sensor.get_region_of_interest()                # without it nothing could be put back
            self._full, self._before, self._roi = self._area(0, 0, w, t), before, sensor
            self.on = True                                          # from here on it has to be put back
            sensor.set_region_of_interest(self._area(*box))
        except Exception as e:
            log.info("the exposure cannot follow the coin: %s", e)
            self.end()

    def end(self):
        if not self._roi:
            return
        sensor, self._roi = self._roi, None
        self.on = False
        for area in (self._before, self._full):
            try:
                sensor.set_region_of_interest(area)
                return
            except Exception as e:
                log.warning("the area of the exposure was not put back: %s", e)
        self.stuck, self._left = True, 0

    @staticmethod
    def _area(x0, y0, x1, y1):
        a = rs.region_of_interest()
        a.min_x, a.min_y, a.max_x, a.max_y = x0, y0, x1, y1
        return a


def _metadata(frame, name):
    try:
        what = getattr(rs.frame_metadata_value, name)
        return int(frame.get_frame_metadata(what)) if frame.supports_frame_metadata(what) else None
    except Exception:
        return None


def _exposure(frame):
    """(exposure in tenths of a millisecond, gain) of a colour picture taken with manual exposure; None for what the
    driver does not report. In automatic mode these are still the manual registers: not used then."""
    return [_metadata(frame, "actual_exposure"), _metadata(frame, "gain_level")]


class _Still:
    """One request for a still, passed to the background thread."""

    def __init__(self, circle=None, intr=None):
        self.circle, self.intr = circle, intr   # the coin in the normal picture, and that picture's intrinsics
        self.info = None
        self.done = threading.Event()
        self.result = None              # (picture, its intrinsics)
        self.off = False                # nobody is waiting any more


class Camera:
    controls = None                     # the manual settings (see __init__)
    _want = None                        # the _Still being waited for or taken
    still_info = None                   # how the last still was exposed: {"exposure", "gain", "on_coin"}
    _meter = True                       # False once the exposure area could not be put back
    fps = None                          # of the normal stream
    _sensor = None                      # the colour sensor of the running stream

    def __init__(self):
        self.ok = False
        self.error = None
        self.desc = None
        self.controls = Controls(AUTO_WB)
        self._lock = threading.Lock()
        self._color = None
        self.count = 0                  # pictures taken so far
        self._depth = None
        self._intr = None
        self._depth_scale = 1.0
        self._pipe = None
        self._align = None
        self._run = True
        self._still_lock = threading.Lock()  # one still at a time
        self._modes = []                     # (w, h, fps) for stills, from the device
        self._bad = set()                    # (usb3, mode) that did not work: not tried again until a restart
        self._usb3 = False
        self._ref = None                     # reference frame for shift() (set by mark_ref)
        self._stab_lock = threading.Lock()
        self._stab_thumb = None              # tiny grey copy of the last detected frame
        self._stab_hist = []                 # coins detected in the last 2 calls (static scene)
        if not _LIBS:
            self._run = False
            self.error = f"camera libs missing ({_IMPORT_ERR})"
            return
        threading.Thread(target=self._supervise, daemon=True).start()

    def _supervise(self):
        """Keep the camera open and recover automatically from unplug/replug."""
        while self._run:
            try:
                self._open()                 # sets pipe/align/desc, or raises
                self.ok, self.error = True, None
                self._capture()              # runs until a persistent failure
            except Exception as e:
                self.error = f"camera unavailable: {e}"
            self.ok = False
            try:
                if self._pipe is not None:
                    self._pipe.stop()
            except RuntimeError:
                pass
            self._pipe = None
            with self._lock:
                self._color = self._depth = self._intr = None
            if self._run:
                time.sleep(2.0)              # let a re-plug settle, then retry

    def _open(self):
        ctx = rs.context()
        if len(ctx.query_devices()) == 0:
            raise RuntimeError("no RealSense device")
        dev = ctx.query_devices()[0]
        try:
            usb3 = dev.get_info(rs.camera_info.usb_type_descriptor).startswith("3")
        except RuntimeError:
            usb3 = False
        self._usb3 = usb3
        last = None
        for (dw, dh, dfps), (cw, ch, cfps) in (USB3 if usb3 else USB2):
            try:
                modes = still_modes(dev.first_color_sensor().get_stream_profiles(), (cw, ch), usb3)
            except Exception as e:                   # stills are an extra: never lose the camera over them
                log.warning("cannot read the colour modes: %s", e)
                modes = []
            try:
                pipe, profile = self._stream((rs.stream.depth, dw, dh, rs.format.z16, dfps),
                                             (rs.stream.color, cw, ch, rs.format.bgr8, cfps))
                self._modes = modes
                self._pipe = pipe
                self._align = rs.align(rs.stream.color)
                self._depth_scale = profile.get_device().first_depth_sensor().get_depth_scale()
                self.fps = cfps
                self.desc = f"colour {cw}x{ch}@{cfps} ({'USB3' if usb3 else 'USB2'})"
                return
            except RuntimeError as e:
                last = e
                time.sleep(0.5)
        raise RuntimeError(f"no stream config held ({last})")

    def _stream(self, *streams, metering=None):
        """Start these streams and let the colours settle -> (pipe, profile). Raises RuntimeError, with nothing left on."""
        pipe, cfg = rs.pipeline(), rs.config()
        for s in streams:
            cfg.enable_stream(*s)
        try:
            profile = pipe.start(cfg)
            self._tune_color(profile)
            for _ in range(self._warmup()):           # let auto-exposure + WB settle
                pipe.wait_for_frames(2000)
                if metering:
                    metering.begin(profile)
            return pipe, profile
        except Exception:
            if metering:
                metering.end()
            self._halt(pipe)
            raise

    def _warmup(self):
        """Pictures to wait for after a start. A long manual exposure makes each of them slow, and nothing has to
        settle on it: about five seconds at most."""
        e = self.controls.exposure()
        return WARMUP_FRAMES if not e else max(min(8, WARMUP_FRAMES), min(WARMUP_FRAMES, int(50000 / e)))

    @property
    def manual_white_balance(self):
        """True: the colours are the operator's, so nothing may be corrected afterwards."""
        return self.controls.manual_white_balance

    @staticmethod
    def _halt(pipe):
        try:
            pipe.stop()
        except RuntimeError:                         # was not running
            pass

    # --- stills -------------------------------------------------------------
    def _good_modes(self):
        return [m for m in self._modes if (self._usb3, m) not in self._bad]

    def still(self, px, py, r, giveup=lambda: False):
        """One sharp colour picture -> (BGR picture, px, py, r), with the given circle moved to where it is in it.

        None if there is no larger mode or it did not work: use frame(). Takes several seconds. Afterwards the normal
        stream starts again by itself; until then the pictures stand still, and wait_new() waits for it.
        """
        with self._still_lock:
            self.still_info = None
            with self._lock:
                old = self._intr
            if not self.ok or old is None or not self._good_modes():
                return None
            req, end = _Still((px, py, r), old), time.monotonic() + STILL_S
            self._want = req
            while not req.done.wait(0.02):
                if giveup() or not self.ok or not self._run or time.monotonic() > end:
                    break
            req.off = True
            if req.result is None:
                return None
            self.still_info = req.info
            img, new = req.result
            return (img, *rescale(px, py, r, old, new))

    def _take_still(self, req):
        """In the background thread: stop the normal stream, take the picture, start the normal stream again."""
        try:
            if req.off:
                return
            pipe, self._pipe = self._pipe, None
            self._halt(pipe)
            modes, e = self._good_modes(), self.controls.exposure()
            if e:       # first the rates whose frame is long enough for the manual exposure, at the same size
                modes.sort(key=lambda m: (-m[0] * m[1], m[2] * e > 10000))
            for mode in modes[:STILL_TRIES]:
                if req.off or not self._run:
                    break
                w, h, fps = mode
                pipe = None
                metering = (_Metering(*req.circle, req.intr)
                            if self._meter and not self.controls.manual_exposure else None)
                try:
                    pipe, _ = self._stream((rs.stream.color, w, h, rs.format.bgr8, fps), metering=metering)
                    color = pipe.wait_for_frames(2000).get_color_frame()
                    if not color:
                        raise RuntimeError("no colour picture")
                    exposure, gain = _exposure(color)
                    if not self.controls.manual_exposure:
                        exposure = gain = None
                    req.info = {"exposure": exposure, "gain": gain, "on_coin": bool(metering and metering.on)}
                    req.result = (np.array(color.get_data()), color.profile.as_video_stream_profile().intrinsics)
                    break
                except RuntimeError as e:
                    log.warning("no still at %dx%d@%d: %s", w, h, fps, e)
                    self._bad.add((self._usb3, mode))
                finally:
                    if metering:
                        metering.end()
                        self._meter = not metering.stuck
                    if pipe is not None:
                        self._halt(pipe)
            req.done.set()                           # the caller need not wait for the restart
            if self._run:
                self._open()
        finally:
            req.done.set()
            if self._want is req:                    # the next request may be waiting already
                self._want = None

    def _tune_color(self, profile):
        """Set colour white-balance/exposure so it's consistent across reconnects."""
        try:
            cs = profile.get_device().first_color_sensor()
            if cs.supports(rs.option.enable_auto_exposure):
                cs.set_option(rs.option.enable_auto_exposure, 1)
            if cs.supports(rs.option.enable_auto_white_balance):
                cs.set_option(rs.option.enable_auto_white_balance, 1 if AUTO_WB else 0)
            if not AUTO_WB and cs.supports(rs.option.white_balance):
                cs.set_option(rs.option.white_balance, float(WHITE_BALANCE))
            self._sensor = _Sensor(cs)
        except Exception:
            pass
        if self.controls.active and self._sensor:    # the operator's choice, over the automatic modes set above
            self.controls.apply(self._sensor, restart=True)

    def _capture(self):
        fails = 0
        while self._run:
            if self._want is not None:
                self._take_still(self._want)         # raises if the normal stream does not come back
                fails = 0
                continue
            if self._sensor and self.controls.due():
                self.controls.apply(self._sensor)
            try:
                frames = self._align.process(self._pipe.wait_for_frames(2000))
                depth = frames.get_depth_frame()
                color = frames.get_color_frame()
                if not depth or not color:
                    continue
                # COPY into plain arrays -- holding pyrealsense frames/views starves
                # the frame pool and freezes the stream. intrinsics is a value copy.
                img = np.array(color.get_data())                 # BGR
                dep = np.array(depth.get_data())                 # uint16 HxW
                intr = depth.profile.as_video_stream_profile().intrinsics
                if self.controls.active and self._sensor:
                    self.controls.look(self._sensor, img)
                with self._lock:
                    self._color, self._depth, self._intr = img, dep, intr
                    self.count += 1
                fails = 0
            except RuntimeError:
                fails += 1
                if fails > 5:               # persistent disconnect -> reopen device
                    raise
                time.sleep(0.1)

    def _encode(self, img):
        if img is None:
            return None
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_Q])
        return buf.tobytes() if ok else None

    def jpeg(self):
        """Latest colour frame as JPEG bytes, or None if not ready."""
        with self._lock:
            img = None if self._color is None else self._color.copy()
        return self._encode(img)

    def frame_size(self):
        """(width, height) of the latest colour frame, or None."""
        with self._lock:
            return None if self._color is None else (int(self._color.shape[1]), int(self._color.shape[0]))

    def _small_gray(self):
        with self._lock:
            if self._color is None:
                return None
            img = self._color
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return cv2.resize(g, (320, 240), interpolation=cv2.INTER_AREA).astype(np.float32)

    def mark_ref(self):
        """Remember the current frame as the reference for shift(). False if there is no frame."""
        g = self._small_gray()
        self._ref = g
        return g is not None

    def shift(self):
        """How far the whole picture moved since mark_ref(): {dx, dy, response} in full-res pixels.

        Phase correlation of the two frames: with the camera on the arm and a static table, every
        object moves by the same amount when the arm moves, so this tells where a coin went
        WITHOUT identifying it (in a pile, neighbouring coins look alike and tracking by nearest
        circle jumps to the wrong one). response ~1 = reliable, near 0 = no usable texture.
        """
        cur, ref = self._small_gray(), self._ref
        if cur is None or ref is None:
            return None
        win = cv2.createHanningWindow((320, 240), cv2.CV_32F)
        (dx, dy), resp = cv2.phaseCorrelate(ref, cur, win)
        return {"dx": float(dx) * 2.0, "dy": float(dy) * 2.0, "response": float(resp)}

    @staticmethod
    def _deproject(intr, x, y, d):
        return rs.rs2_deproject_pixel_to_point(intr, [x, y], d)

    def wait_new(self, n, timeout, giveup=lambda: False):
        """Wait for `n` more pictures (at 6 a second on USB 2 the latest one can be from before a move).
        The time a still takes does not count."""
        e = self.controls.exposure() if self.controls else None
        if e:
            timeout += n * e / 10000                     # a long exposure slows the pictures down
        want, end = self.count + n, time.monotonic() + timeout
        while self.count < want:
            if self._want is not None and self.ok:
                end = time.monotonic() + timeout
            if giveup() or time.monotonic() > end:
                return False
            time.sleep(0.01)
        return True

    def frame(self):
        """(BGR picture, focal length in px) for measuring a coin, or None if there is no picture."""
        with self._lock:
            return None if self._color is None else (self._color.copy(), float(self._intr.fx))

    def depth_mm(self, px, py, r):
        """Distance of the surface around a pixel (median within half of `r`), or None if the sensor sees nothing there."""
        with self._lock:
            depth, scale = self._depth, self._depth_scale
        if depth is None:
            return None
        h = max(2, int(r / 2))
        patch = depth[max(int(py) - h, 0):int(py) + h + 1, max(int(px) - h, 0):int(px) + h + 1]
        valid = patch[patch > 0]
        return float(np.median(valid)) * scale * 1000 if valid.size and valid.size >= patch.size / 4 else None

    def detect(self, **params):
        """Detect coins on the latest frame -> (coins, annotated_jpeg)."""
        with self._lock:                              # grab copies, then work unlocked
            if self._color is None:
                return [], None
            img = self._color.copy()
            depth, intr, scale = self._depth, self._intr, self._depth_scale

        def depth_at(x, y, half=6):
            # Median of the valid readings in a small patch, not one pixel: the sensor has
            # holes (shiny metal, USB2's low-res depth) and a single 0 made a near coin yellow.
            if not (0 <= y < depth.shape[0] and 0 <= x < depth.shape[1]):
                return 0.0
            patch = depth[max(y - half, 0):y + half + 1, max(x - half, 0):x + half + 1]
            valid = patch[patch > 0]
            if valid.size < max(4, patch.size // 10):  # mostly holes: no trustworthy depth
                return 0.0
            return float(np.median(valid)) * scale    # z16 counts -> metres

        coins, annotated = vision.detect_coins(
            img, depth_at,
            lambda x, y, d: self._deproject(intr, x, y, d),
            **params)
        coins = self._hold_missed(coins, img, annotated, params.get("square", True))
        return coins, self._encode(annotated)

    def _hold_missed(self, coins, img, annotated, square):
        """Stop coins from flickering: Hough misses a coin in ~1 frame of 6 on a pile.

        While the scene is static (a tiny thumbnail of the frame barely changes between calls), a
        coin that was seen in either of the previous two calls and is missing now is kept
        (drawn orange, `held: True`). If the camera moved or the scene changed, nothing is held.
        """
        thumb = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (80, 60), interpolation=cv2.INTER_AREA)
        with self._stab_lock:
            prev = self._stab_thumb
            static = prev is not None and float(np.mean(cv2.absdiff(thumb, prev))) < 2.5
            hist = self._stab_hist if static else []
            seen = [c for c in coins]                      # what was really detected this time
            H, W = img.shape[:2]
            ox = (W - min(H, W)) // 2 if (square and W != H) else 0
            oy = (H - min(H, W)) // 2 if (square and W != H) else 0
            held = []
            for old in (c for frame in hist for c in frame):
                if any((old["px"] - c["px"]) ** 2 + (old["py"] - c["py"]) ** 2 < (0.5 * min(old["r"], c["r"])) ** 2
                       for c in seen + held):
                    continue
                keep = dict(old, held=True)
                held.append(keep)
                cv2.circle(annotated, (old["px"] - ox, old["py"] - oy), old["r"], (0, 165, 255), 2)
            self._stab_thumb = thumb
            self._stab_hist = (hist + [seen])[-2:]
        return coins + held

    def close(self):
        self._run = False
        if self._pipe is not None:
            try:
                self._pipe.stop()
            except RuntimeError:
                pass
