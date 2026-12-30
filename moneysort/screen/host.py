"""What the Pi says about itself: address, name, user, temperature, time since start.

Read by a thread of its own, so that nothing slow in the system can hold up the screen.
"""
import os
import pwd
import socket
import threading

from moneysort.interface.dashboard import cpu_temp_c, ip_addr, uptime_str

EVERY_S = 10.0


def read():
    """`ip` is "" without a network, `temp` None where there is no sensor."""
    ip = ip_addr()                          # asks the system for its route only: nothing is sent
    return {"ip": "" if ip in ("?", "0.0.0.0") or ip.startswith("127.") else ip, "name": socket.gethostname(),
            "user": pwd.getpwuid(os.getuid()).pw_name, "temp": cpu_temp_c() or None, "up": uptime_str()}


class Host:
    def __init__(self, read=read, every=EVERY_S):
        self.now = None                     # the latest reading, replaced as a whole
        self._read, self._every, self._end = read, every, threading.Event()
        threading.Thread(target=self._run, daemon=True, name="host").start()

    def _run(self):
        while True:
            try:
                self.now = self._read()
            except Exception:               # a detail that cannot be read must not cost the others their update
                self.now = None
            if self._end.wait(self._every):
                return

    def close(self):
        self._end.set()
