#!/usr/bin/env python3
"""Can the model read our coins? Photograph one coin, crop it and (with --ask) identify it. No arm, no Pi.

    python3 tools/coin_photo.py --ask                 # RealSense colour camera on this PC, 1920x1080
    python3 tools/coin_photo.py --image coin.jpg      # an existing picture
    python3 tools/coin_photo.py --ask --name eur-0.20 # label the saved photos with the right answer

Photos are saved in data/photos/ (git-ignored). Only --ask sends the close-up to the recognition service.
"""
import argparse
import glob
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import cv2                                            # noqa: E402

from moneysort.measure import crop_jpeg, measure      # noqa: E402
from moneysort.recognise import DeepSeek, Offline, Refused  # noqa: E402


def realsense_nodes():
    """/dev/video* nodes of a RealSense (it has several: depth, infrared and colour)."""
    out = []
    for path in glob.glob("/sys/class/video4linux/video*"):
        with open(os.path.join(path, "name")) as f:
            if "realsense" in f.read().lower():
                out.append(int(path.rsplit("video", 1)[1]))
    return sorted(out)


def grab(node):
    """A settled 1920x1080 colour picture from one video node, or None if it is not the colour one."""
    cap = cv2.VideoCapture(node, cv2.CAP_V4L2)
    try:
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"YUYV"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        if not cap.isOpened() or int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) != 1920:
            return None
        img = None
        t0 = time.monotonic()
        while time.monotonic() - t0 < 2.5:             # let exposure and white balance settle
            ok, frame = cap.read()
            if not ok:
                break
            img = frame
        return img if img is not None and img.ndim == 3 else None
    finally:
        cap.release()


def find_coin(img):
    """The clear round object nearest the middle of the picture, or None."""
    k = min(1.0, 960 / img.shape[1])
    g = cv2.medianBlur(cv2.cvtColor(cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA),
                                    cv2.COLOR_BGR2GRAY), 5)
    c = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT, 1.2, 40, param1=100, param2=30, minRadius=20, maxRadius=200)
    if c is None:
        return None
    h, w = g.shape
    for x, y, r in sorted(c[0], key=lambda v: (v[0] - w / 2) ** 2 + (v[1] - h / 2) ** 2):
        m = measure(img, x / k, y / k, r / k)
        if m and m.coverage > 0.6:
            return m
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--image")
    p.add_argument("--ask", action="store_true")
    p.add_argument("--mm", type=float, help="the coin's diameter, if known")
    p.add_argument("--name", default="coin")
    a = p.parse_args()
    if a.image:
        img = cv2.imread(a.image)
    else:
        nodes = realsense_nodes()
        if not nodes:
            sys.exit("no RealSense camera on this PC")
        img = next((i for i in map(grab, nodes) if i is not None), None)
    if img is None:
        sys.exit("no picture")
    out = os.path.join(ROOT, "data", "photos")
    os.makedirs(out, exist_ok=True)
    base = os.path.join(out, time.strftime("%Y%m%d-%H%M%S-") + os.path.basename(a.name))
    cv2.imwrite(base + "-full.jpg", img)
    m = find_coin(img)
    if m is None:
        sys.exit(f"no coin found; whole picture: {base}-full.jpg")
    jpeg = crop_jpeg(img, m)
    with open(base + "-coin.jpg", "wb") as f:
        f.write(jpeg)
    print(f"coin: {m.diameter_px:.0f} px across\nclose-up: {base}-coin.jpg")
    if a.ask:
        model = DeepSeek()
        t0 = time.monotonic()
        try:
            c = model.identify(jpeg, a.mm)
        except (Offline, Refused) as e:
            sys.exit(str(e))
        print(f"answer: {c.label + f' ({c.country}, {c.confidence:.0%})' if c else 'unknown'} "
              f"in {time.monotonic() - t0:.1f} s; tokens {model.tokens}")


if __name__ == "__main__":
    main()
