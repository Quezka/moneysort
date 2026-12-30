#!/usr/bin/env python3
"""Turn a folder of coin-test photos into samples: *-sent.jpg with its *-data.json, and labels.json {"HHMMSS": coin}.

    python3 tools/import_samples.py FOLDER [--into data/samples] [--dry-run]

A coin is "EUR 0.20", "ITL 500", or "TOKEN (car wash)" for something that is not a coin. All are side 1. The folder is
only read. Blurred, cut-off and unmeasured photos and near-identical shots are left out, and it says which. A running
program reads the new samples at its next start.
"""
import argparse
import glob
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from moneysort import library as lib            # noqa: E402
from moneysort.measure import Measured, sharpness   # noqa: E402
from moneysort.settings import DATA             # noqa: E402

LABEL = re.compile(r"(TOKEN(?: \([^)]*\))?|[A-Z]{3})(?: ([0-9.]+))?")


def parse(text):
    """"EUR 0.20" or "TOKEN (car wash)" -> Label, or ValueError."""
    m = LABEL.fullmatch(text.strip())
    if not m or not (m[2] or m[1].startswith(lib.TOKEN)):
        raise ValueError(f"not a coin: {text!r}")
    return lib.label_of(m[1], m[2] or "1")


def run(folder, into, say=print):
    """-> (names of the photos taken, [(name, why) left out])"""
    with open(os.path.join(folder, "labels.json"), encoding="utf-8") as f:
        labels = json.load(f)
    library, taken, left = lib.Library(into), [], []
    for path in sorted(glob.glob(os.path.join(glob.escape(folder), "*-sent.jpg"))):
        name = os.path.basename(path)[:-len("-sent.jpg")]
        when = name.split("-")[1] if "-" in name else name

        def skip(why):
            left.append((name, why))
            say(f"skipped {name} ({labels.get(when, '?')}): {why}")

        try:
            if when not in labels:
                skip("no label")
                continue
            label = parse(labels[when])
            with open(path[:-len("sent.jpg")] + "data.json", encoding="utf-8") as f:
                data = json.load(f)
            with open(path, "rb") as f:
                jpeg = f.read()
            circle = lib.circle_in(jpeg)
            if circle is None:
                skip("no coin seen")
            elif lib.cut_off(lib.picture(jpeg).shape, circle):
                skip("cut off")
            elif not data.get("mm"):
                skip("diameter not measured")
            elif data.get("sharp") is False or (data.get("sharpness") or sharpness(
                    lib.picture(jpeg), Measured(circle[0], circle[1], 2 * circle[2], 0, 1))) < lib.MIN_SHARP:
                skip("blurred")
            elif library.hardly_turned(jpeg, label, "1", circle):
                skip("nearly the same as an earlier photo")
            else:
                library.add(jpeg, label, "1", float(data["mm"]), circle)
                taken.append(name)
                say(f"taken   {name} ({labels[when]})")
        except Exception as e:                  # one bad photo must not stop the rest
            skip(str(e) or type(e).__name__)
    library.load()
    say(f"\n{len(taken)} photos taken, {len(left)} skipped")
    for c in library.coins:
        have = ", ".join(f"side {side}: {n} ({lib.PER_SIDE} wanted)" for side, n in sorted(c["sides"].items()))
        say(f"  {c['title']}: {have}")
    return taken, left


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder")
    p.add_argument("--into", default=os.path.join(DATA, "samples"), help="the samples folder (default data/samples)")
    p.add_argument("--dry-run", action="store_true", help="only say what would happen")
    a = p.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        run(a.folder, tmp if a.dry_run else a.into)


if __name__ == "__main__":
    main()
