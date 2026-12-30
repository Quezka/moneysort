# Money Sorter

Vision-guided 3-axis stepper robot arm on a Raspberry Pi 4, working toward a
coin/note sorter: a camera picks a target -> inverse kinematics -> the arm moves.

There are two programs, and the Pi runs one at a time:

| Program | What it is | Status |
|---|---|---|
| **Old** (`armd`) | dashboard in a browser, port **8080** | what the Pi runs until you switch |
| **New** (`python3 -m moneysort`) | coin counter on the touchscreen, no web page | works in simulation, not yet tried on the arm |

To switch, on the Pi:

1. Update: `bash ~/projects/moneysort/deploy/deploy.sh`
2. To the new program: `bash ~/projects/moneysort/deploy/switch_to_new.sh`
3. Back to the old one: `bash ~/projects/moneysort/deploy/switch_to_old.sh`

Read [`docs/MACHINE.md`](docs/MACHINE.md) first: it is short, and covers the key, safety and access from a PC.

## Quick links

- **New program:** [`docs/MACHINE.md`](docs/MACHINE.md) - install, go back, VNC, problems
- **Dashboard (old program):** `http://money-sorter.local:8080` (from any device on the LAN)
- **Architecture:** [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) - layers, modules, mechanisms
- **Wiring & calibration:** [`docs/PINOUT.md`](docs/PINOUT.md)
- **Picking coins:** [`docs/PICKING.md`](docs/PICKING.md) - `tools/center_coin.py`: detect, lock on, centre, descend, drop, calibration, settings, recovery
- **Camera mount:** [`docs/CAMERA_MOUNT.md`](docs/CAMERA_MOUNT.md) - printable D435 bracket for the front of the arm (`cad/`)
- **Gripper research:** [`docs/GRIPPER.md`](docs/GRIPPER.md) - suction cup options for coins
- **Commanding the arm:** [`docs/USAGE.md`](docs/USAGE.md) - `arm_test.py` + curl API
- **Project context / conventions:** [`CLAUDE.md`](CLAUDE.md)

## Hardware

Raspberry Pi 4B -> 3x 2DM442 open-loop stepper drivers, 24 V PSU. Common-cathode
direct-3.3 V wiring (no level shifter). Shared enable on GPIO26 (active-low).

| Axis | Joint | STEP / DIR | Home switch | Range |
|------|-------|-----------|-------------|-------|
| **x** | elbow | GPIO5 / GPIO6 | GPIO25 | 0 to -90 deg |
| **y** | shoulder | GPIO17 / GPIO27 | GPIO8 | 0 to 80 deg |
| **z** | base | GPIO23 / GPIO24 | none | continuous |

Measured arm geometry: upper arm 220 mm, forearm 310 mm, shoulder pivot 120 mm
above the base plane. Full details in `docs/PINOUT.md`.

## Layout

```
moneysort/            layered package (interface -> app -> hardware -> domain)
  domain/             pure logic: planning, kinematics, config (unit-tested)
  hardware/stepper.py lgpio STEP/DIR driver
  app/                Arm + ArmController (motion policy, e-stop)
  interface/          server (daemon+HTTP), dashboard, cli          (old program)
  machine.py, job.py  the machine process and the counting job      (new program)
  screen/             the touchscreen                               (new program)
  sim.py              pretend arm, camera and coins
armd.py, arm_test.py  thin root shims into the package
tests/                unit tests (no hardware)
deploy/               deploy.sh, switch_to_new.sh, switch_to_old.sh, setup_vnc.sh, setup.sh, services
```

## Run the old program

The daemon runs on the Pi as a systemd service (`moneysort-arm`), on the Pi's
**system** Python (which provides `lgpio`). The dashboard auto-starts fullscreen
via `kiosk.sh`.

Command the arm from a terminal (see `docs/USAGE.md` for the full API):

```sh
python3 arm_test.py z 40000            # base +40000 steps
python3 arm_test.py home y             # home the shoulder
python3 arm_test.py x:-11000 y:5000    # two axes together
# from any PC:
curl -s -X POST http://money-sorter.local:8080/return_zero
```

## Tests

No hardware needed. Tests whose libraries (OpenCV, PySide6) are missing are skipped:

```sh
QT_QPA_PLATFORM=offscreen python3 -m unittest discover tests
```

## Deploy

The repo is the single source of truth - **never edit or run code directly on
the Pi.** Author locally -> commit/push -> on the Pi:

```sh
bash ~/projects/moneysort/deploy/deploy.sh   # git pull + venv + pip + restart
```

It restarts whichever program is chosen; it never switches.

## Pi access (LAN only)

The Pi is reachable on the local network only (not internet-exposed).

- **Host:** `money-sorter.local` (mDNS) or `money-sorter.lan`
- **User:** `money-sorter`
- **Password:** `moneysort`

```sh
ssh money-sorter@money-sorter.local      # password: moneysort
```

For convenience, contributors can set up key auth so deploys/diagnostics run
without the password:

```sh
ssh-copy-id money-sorter@money-sorter.local
```

## Status

- **Old program:** motion, homing, emergency stop, camera and coin detection work on the real arm.
- **New program:** finds, photographs, recognises, moves and counts coins in simulation, with the total in euro. Next: the checks on the real
  arm, listed in `docs/superpowers/specs/2026-12-29-standalone-machine-design.md`.
- **Pump:** not fitted. Without it the new program can only count.
