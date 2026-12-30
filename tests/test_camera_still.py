"""High-resolution stills from the RealSense, against a fake pyrealsense2."""
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

try:
    import numpy as np

    from moneysort import sim
    from moneysort.hardware import camera
except ImportError:
    camera = None

FX = {(640, 480): 615.0, (1280, 720): 922.5, (1920, 1080): 1383.75, (424, 240): 305.6}
USB2_MODES = [(1280, 720, 15), (1280, 720, 6), (640, 480, 30), (640, 480, 6), (424, 240, 6)]


class Profile:
    def __init__(self, w, h, fps, stream="color", fmt="bgr8"):
        self.w, self.h, self.rate, self.s, self.f = w, h, fps, stream, fmt
        # The lens axis is a little off the middle, as on a real camera.
        self.intrinsics = SimpleNamespace(fx=FX.get((w, h), 1.0), fy=FX.get((w, h), 1.0), ppx=w / 2 + 3, ppy=h / 2 - 2)

    def stream_type(self): return self.s
    def format(self): return self.f
    def fps(self): return self.rate
    def width(self): return self.w
    def height(self): return self.h
    def as_video_stream_profile(self): return self
    def get_intrinsics(self): return self.intrinsics


class RoiSensor:
    """The part of the colour sensor that says where the automatic exposure looks."""

    def __init__(self, early=0, get=False, put_back=0):
        self.early, self.get, self.put_back = early, get, put_back      # what goes wrong, how many times
        self.sets, self.modes, self.fake = [], set(), None

    def get_region_of_interest(self):
        if self.get or self.early:
            self.early = max(0, self.early - 1)
            raise RuntimeError("hwmon command failed")
        return SimpleNamespace(min_x=1, min_y=2, max_x=3, max_y=4)

    def set_region_of_interest(self, a):
        self.sets.append((a.min_x, a.min_y, a.max_x, a.max_y))
        self.modes.add(self.fake.active.mode)
        if len(self.sets) > 1 and self.put_back:
            self.put_back -= 1
            raise RuntimeError("hwmon command failed")


class FakeRS:
    """The few parts of pyrealsense2 that Camera uses, with one device that allows one stream at a time."""
    stream = SimpleNamespace(color="color", depth="depth")
    format = SimpleNamespace(bgr8="bgr8", z16="z16")
    camera_info = SimpleNamespace(usb_type_descriptor=0)
    option = SimpleNamespace(enable_auto_exposure=1, enable_auto_white_balance=2, white_balance=3)

    frame_metadata_value = SimpleNamespace(actual_exposure="exposure", gain_level="gain")
    region_of_interest = SimpleNamespace
    roi = None                                    # a camera or library without that feature

    def as_roi_sensor(self):
        if self.roi is None:
            raise RuntimeError("Could not downcast")
        self.roi.fake = self
        return self.roi

    def __init__(self, usb="2.1", modes=USB2_MODES):
        self.usb, self.modes = usb, modes
        self.refuse, self.stall = set(), set()    # colour modes that do not start / start but send nothing
        self.unplugged = False
        self.active, self.started, self.threads, self.errors = None, [], set(), []
        fake = self

        class Config:
            def __init__(self): self.streams = {}
            def enable_stream(self, s, w, h, fmt, fps): self.streams[s] = (w, h, fps)

        class Pipeline:
            def start(self, cfg):
                fake.threads.add(threading.current_thread().name)
                if fake.active is not None:
                    fake.errors.append("two streams at once")
                self.mode, self.depth = cfg.streams["color"], "depth" in cfg.streams
                if fake.unplugged or self.mode in fake.refuse:
                    raise RuntimeError("Couldn't resolve requests")
                fake.active = self
                fake.started.append((self.mode, self.depth))
                return SimpleNamespace(get_device=lambda: fake, get_stream=lambda _s: Profile(*self.mode))

            def wait_for_frames(self, _ms):
                time.sleep(0.001)
                if fake.active is not self or fake.unplugged or self.mode in fake.stall:
                    raise RuntimeError("Frame didn't arrive")
                w, h, fps = self.mode
                f = SimpleNamespace(get_data=lambda: np.zeros((h, w, 3), np.uint8), profile=Profile(w, h, fps),
                                    supports_frame_metadata=lambda _m: True, get_frame_metadata={"exposure": 156, "gain": 64}.get)
                d = SimpleNamespace(get_data=lambda: np.zeros((h, w), np.uint16), profile=Profile(w, h, fps))
                return SimpleNamespace(get_color_frame=lambda: f, get_depth_frame=lambda: d)

            def stop(self):
                if fake.active is not self:
                    raise RuntimeError("stop() cannot be called before start()")
                fake.active = None
        self.config, self.pipeline = Config, Pipeline
        self.align = lambda _to: SimpleNamespace(process=lambda frames: frames)

    # context, device and sensor in one
    def context(self): return self
    def query_devices(self): return [] if self.unplugged else [self]
    def get_info(self, _what): return self.usb
    def first_depth_sensor(self): return SimpleNamespace(get_depth_scale=lambda: 0.001)
    def first_color_sensor(self): return self
    def supports(self, _option): return False

    def get_stream_profiles(self):
        return [Profile(*m) for m in self.modes] + [Profile(1920, 1080, 6, fmt="yuyv"), Profile(1280, 800, 6, "infrared")]


@unittest.skipIf(camera is None, "OpenCV not installed")
class StillTest(unittest.TestCase):
    def make(self, **kw):
        self.rs = FakeRS(**kw)
        for p in (mock.patch.object(camera, "rs", self.rs, create=True), mock.patch.object(camera, "_LIBS", True),
                  mock.patch.object(camera, "WARMUP_FRAMES", 3)):
            p.start()
            self.addCleanup(p.stop)
        self.cam = camera.Camera()
        self.addCleanup(self.shut)                       # before the patches go
        self.until(lambda: self.cam.count)
        return self.cam

    def shut(self):
        self.cam.close()
        self.until(lambda: self.rs.active is None)
        self.assertEqual(self.rs.errors, [])

    def until(self, what, timeout=8):
        end = time.monotonic() + timeout
        while not what():
            self.assertLess(time.monotonic(), end, self.cam.error)
            time.sleep(0.005)

    def normal(self):
        return ((640, 480, 6), True)

    def test_usb2_uses_the_largest_reported_mode_at_the_slowest_rate_then_goes_back(self):
        cam = self.make()
        img, px, py, r = cam.still(323 + 60, 238 - 30, 40)
        self.assertEqual(img.shape, (720, 1280, 3))
        self.assertAlmostEqual(px, 643 + 90)             # 1.5 times as far from the lens axis, though 1280 is 2 x 640
        self.assertAlmostEqual(py, 358 - 45)
        self.assertAlmostEqual(r, 60)
        self.assertTrue(cam.wait_new(2, 5))
        self.assertEqual(self.rs.started, [self.normal(), ((1280, 720, 6), False), self.normal()])
        self.assertEqual((cam.frame_size(), cam.ok, len(self.rs.threads)), ((640, 480), True, 1))

    def test_usb3_takes_full_hd(self):
        cam = self.make(usb="3.2", modes=[(1920, 1080, 6), (1920, 1080, 30), (1920, 1080, 60), (640, 480, 30)])
        self.assertEqual(cam.still(320, 240, 40)[0].shape, (1080, 1920, 3))
        self.assertIn(((1920, 1080, 30), False), self.rs.started)

    def test_no_larger_mode_leaves_the_stream_alone(self):
        cam = self.make(modes=[(640, 480, 6), (424, 240, 6)])
        self.assertIsNone(cam.still(320, 240, 40))
        self.assertEqual(self.rs.started, [self.normal()])

    def test_unreadable_modes_do_not_lose_the_camera(self):
        with mock.patch.object(FakeRS, "get_stream_profiles", side_effect=RuntimeError("busy")):
            cam = self.make()
        self.assertTrue(cam.ok)
        self.assertIsNone(cam.still(320, 240, 40))

    def test_a_mode_that_fails_is_replaced_and_not_tried_again(self):
        cam = self.make()
        self.rs.stall.add((1280, 720, 6))
        self.assertEqual(cam.still(320, 240, 40)[0].shape, (720, 1280, 3))
        self.assertTrue(cam.wait_new(1, 5))
        self.assertIsNotNone(cam.still(320, 240, 40))
        modes = [m for m, _ in self.rs.started]
        self.assertEqual((modes.count((1280, 720, 6)), modes.count((1280, 720, 15))), (1, 2))

    def test_all_modes_failing_falls_back_and_the_normal_stream_returns(self):
        cam = self.make()
        self.rs.stall.add((1280, 720, 6))
        self.rs.refuse.add((1280, 720, 15))
        self.assertIsNone(cam.still(320, 240, 40))
        self.assertTrue(cam.wait_new(2, 5))
        self.assertTrue(cam.ok)
        n = len(self.rs.started)
        self.assertIsNone(cam.still(320, 240, 40))       # known by now: no more interruptions
        self.assertEqual(len(self.rs.started), n)

    def test_the_exposure_follows_the_coin_and_is_put_back(self):
        cam = self.make()
        self.rs.roi = RoiSensor()
        cam.still(323 + 60, 238 - 30, 40)
        self.assertTrue(cam.wait_new(1, 5))
        coin, after = self.rs.roi.sets
        self.assertEqual(coin, (691, 271, 775, 355))            # inside the circle at (733, 313), radius 60
        self.assertEqual((after, self.rs.roi.modes), ((1, 2, 3, 4), {(1280, 720, 6)}))      # never in the normal stream
        self.assertEqual(cam.still_info, {"exposure": None, "gain": None, "on_coin": True})

    def test_the_exposure_area_may_fail_in_any_way(self):
        for bad in ({"early": 1}, {"early": 9}, {"get": True}, {"put_back": 1}, {"put_back": 2}):
            with self.subTest(bad):
                cam = self.make()
                self.rs.roi = roi = RoiSensor(**bad)
                self.assertEqual(cam.still(320, 240, 40)[0].shape, (720, 1280, 3))
                self.assertTrue(cam.wait_new(1, 5))
                self.assertEqual(cam.still_info["on_coin"], bad not in ({"early": 9}, {"get": True}))
                if "put_back" in bad:
                    self.assertEqual(roi.sets[-1], (0, 0, 1279, 719))       # then at least the whole picture
                    n = len(roi.sets)
                    self.assertIsNotNone(cam.still(320, 240, 40))
                    self.assertEqual(len(roi.sets) > n, bad["put_back"] == 1)       # stuck: left alone from now on
                self.shut()

    def test_the_exposure_is_put_back_when_the_still_fails(self):
        cam = self.make()
        self.rs.roi = RoiSensor()
        with mock.patch.object(camera, "_exposure", side_effect=RuntimeError("Frame didn't arrive")):
            self.assertIsNone(cam.still(320, 240, 40))
        self.assertEqual(self.rs.roi.sets[1::2], [(1, 2, 3, 4)] * 2)
        self.assertIsNone(cam.still_info)

    def test_stop_ends_the_wait_and_the_stream_returns(self):
        cam = self.make()
        with mock.patch.object(camera, "WARMUP_FRAMES", 300):
            self.assertIsNone(cam.still(320, 240, 40, giveup=lambda: True))
        self.assertTrue(cam.wait_new(2, 5))
        self.assertIsNone(cam._want)

    def test_unplugged_during_a_still_reports_it_and_recovers(self):
        cam = self.make()
        with mock.patch.object(FakeRS, "supports", side_effect=lambda _o: setattr(self.rs, "unplugged", True)):
            self.assertIsNone(cam.still(320, 240, 40))
        self.until(lambda: not cam.ok)
        self.assertFalse(cam.wait_new(1, 0.1))           # and does not wait for ever
        self.rs.unplugged = False
        self.until(lambda: cam.ok and cam.frame())

    def test_many_threads_never_open_two_streams(self):
        cam = self.make()
        out = []
        ts = [threading.Thread(target=lambda: out.append(cam.still(320, 240, 40))) for _ in range(4)]
        for t in ts:
            t.start()
        while any(t.is_alive() for t in ts):             # what the old dashboard does meanwhile
            self.assertIsNotNone(cam.jpeg())
            cam.shift()
            cam.detect()
            time.sleep(0.002)
        self.assertEqual([o[0].shape for o in out], [(720, 1280, 3)] * 4)


@unittest.skipIf(camera is None, "OpenCV not installed")
class JobPhotoTest(unittest.TestCase):
    """What the job sends to the recogniser."""

    def photograph(self, still=None):
        from moneysort.job import CoinJob
        rig = sim.rig(("EUR:2",))
        job = CoinJob(rig, {"photo_mm": 250.0, "settle_s": 0.0, "pps": 6000, "tool_offset_mm": None}, None, None)
        if still:
            rig.camera.still = still
        rig.arm.move_to(sim.Point(295.0, 0.0, 190.0))
        with mock.patch("moneysort.job.crop_jpeg", side_effect=lambda img, m: (img.shape, m)):
            coin, (shape, m), mm = job._photograph(job._look()[0])
        self.assertAlmostEqual(mm, 25.75, delta=0.4)
        self.assertLess(coin["r"], 45)                   # the arm goes on working in the normal picture
        return coin, shape, m

    def test_the_photo_is_the_sharp_one(self):
        coin, shape, m = self.photograph()
        self.assertEqual(shape, (720, 1280, 3))
        self.assertAlmostEqual(m.diameter_px / 2 / coin["r"], 1.5, delta=0.03)

    def test_no_still_or_no_coin_in_it_uses_the_normal_picture(self):
        blank = np.full((720, 1280, 3), 90, np.uint8)
        for still in (lambda *a: None, lambda px, py, r, stop: (blank, 640, 360, 60)):
            self.assertEqual(self.photograph(still)[1], (480, 640, 3))


if __name__ == "__main__":
    unittest.main()
