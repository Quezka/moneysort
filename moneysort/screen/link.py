"""Starts the machine process, talks to it, and starts it again if it dies (the arm code ends the process on
purpose when the pulse queue jams). A restarted machine never moves by itself: the arm needs homing."""
import multiprocessing as mp
import time

from moneysort.machine import main

RETRY_S = 2.0


class Link:
    def __init__(self, simulated=False, target=main):
        self._ctx, self._sim, self._target = mp.get_context("spawn"), simulated, target
        self._proc = self._conn = None
        self._retry_at = 0.0
        self.state, self.picture, self.lost = None, None, 0
        self.photo = None               # (number of the coin test, its photo)
        self.crop = None                # (number of the learning photo, its close-up)
        self._start()

    def _start(self):
        self._conn, there = self._ctx.Pipe()
        self._proc = self._ctx.Process(target=self._target, args=(there, self._sim), name="machine")
        self._proc.start()
        there.close()

    def send(self, do, **args):
        """False if it could not be delivered."""
        try:
            self._conn.send({"do": do, **args})
            return True
        except (OSError, ValueError, AttributeError):
            return False

    def poll(self):
        """Take in what arrived. True if there is something new."""
        if self._conn is None:
            if time.monotonic() >= self._retry_at and not self._proc.is_alive():    # never two owners of the arm
                self._start()
            return False
        new = False
        try:
            while self._conn.poll():
                msg = self._conn.recv()
                self.state = msg.get("state", self.state)
                self.picture = msg.get("picture", self.picture)
                self.photo = msg.get("photo", self.photo)
                self.crop = msg.get("crop", self.crop)
                new = True
        except (EOFError, OSError):
            self._conn.close()
            self._conn = self.state = self.picture = self.photo = self.crop = None
            self.lost += 1
            self._retry_at = time.monotonic() + RETRY_S
            return True
        return new

    def close(self):
        """The machine ends the move in progress and exits when the pipe closes."""
        if self._conn:
            self._conn.close()
        self._proc.join(35)
