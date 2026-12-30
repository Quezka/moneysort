"""The Money Sorter: `python3 -m moneysort`, or `--sim` to try it without the machine (`--window` = not full screen)."""
import argparse
import signal
import sys


def main():
    p = argparse.ArgumentParser(prog="moneysort", description=__doc__)
    p.add_argument("--sim", action="store_true", help="pretend machine: no arm, camera or internet needed")
    p.add_argument("--window", action="store_true", help="in a window instead of full screen")
    a = p.parse_args()

    from PySide6.QtGui import QGuiApplication

    from moneysort.screen.link import Link
    from moneysort.screen.window import Window
    app = QGuiApplication(sys.argv[:1])
    link = Link(a.sim)
    try:
        w = Window(link)
        for s in (signal.SIGINT, signal.SIGTERM):          # heard at the next timer tick
            signal.signal(s, lambda *_: app.quit())
        if a.window or a.sim:
            w.resize(1280, 800)
            w.show()
        else:
            w.showFullScreen()
        code = app.exec()
        w.shut()
        return code
    finally:
        link.close()


if __name__ == "__main__":
    sys.exit(main())
