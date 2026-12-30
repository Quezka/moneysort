# Standalone Machine Implementation Plan

> **For agentic workers:** execute inline, task by task, with superpowers:executing-plans. The owner asked for the work
> to continue without questions. Leave changes uncommitted on branch `standalone-machine` until they ask for a commit.

**Goal:** One application on the Pi that picks, recognises (any currency), sorts and counts coins from a touchscreen.

**Architecture:** A machine process owns the arm, camera, pump and sorting job. A Qt screen process shows state and
sends commands over a local pipe. A simulated rig stands in for the hardware so the whole cycle runs on a PC.

**Tech stack:** Python 3.11+, OpenCV, NumPy, PySide6, lgpio (Pi only), DeepSeek `deepseek-flash` over HTTPS using the
standard library.

**Spec:** `docs/superpowers/specs/2026-12-29-standalone-machine-design.md`

## Global constraints

- No HTTP server anywhere. The only HTTP is the outgoing recognition call.
- `domain/`, `hardware/stepper.py` and `app/arm.py` keep their behaviour. The old interface stays until the new one
  works on the real arm.
- Never move at power-on. A move that ends because of a stop must never count as a completed move.
- An uncertain, malformed or refused answer is "unknown" and goes to the reject bin. No network means pause, not guess.
- The API key is read from `secrets/deepseek.key` (git-ignored) or `DEEPSEEK_API_KEY`; never logged or shown.
- Screen text is Italian, with English available. Minimum 800x480, large text, strong contrast.
- No OTA updates: `deploy/deploy.sh` stays the way to update.

## Review focus

- STOP pressed during a move: the job ends, the coin is released and nothing is counted.
- The network drops halfway through a run: the job pauses with a message and resumes without losing the coin in hand.
- The picked coin slips: it is not counted, is tried again, and three failures in a row pause the job.
- More than eight kinds of coin: extras go to the reject bin but are still counted.
- The screen process dies: the machine finishes the move, stops the job and exits.

## Tasks

### Task 1: Coin identity, recogniser and measurement
**Files:** `domain/coins.py`, `recognise.py`, `measure.py`; tests `test_coins.py`, `test_recognise.py`, `test_measure.py`
**Produces:** `CoinId(country, currency, value, unit, confidence)` with `.key`, `.label`, `.amount`;
`parse_answer(text) -> CoinId | None`; `DeepSeek(key, model).identify(jpeg, diameter_mm) -> CoinId | None`, raising
`Offline` (worth retrying) or `Refused` (needs a person: key, credit); `measure(bgr, px, py, r) -> Measured(px, py, diameter_px, spread)`;
`crop_jpeg(bgr, measured) -> bytes`.
- [ ] Tests: valid answer; unknown; low confidence; blank content; non-JSON; wrong types; 401/402 -> `Refused`;
  429/500/timeout -> `Offline`; key absent from every error message; diameter within 1.5% on drawn coins (0.35 mm on a 23 mm coin; the model is told to allow 1 mm).
- [ ] Implement, run, pass.

### Task 2: Bins and tally
**Files:** `domain/bins.py`, `tally.py`; tests `test_bins.py`, `test_tally.py`
**Produces:** `Bins(n=8).bin_for(key) -> int` (0 = reject); `Tally(path).add(coin, bin)`, `.reject()`, `.reset()`,
`.rows()`, `.totals()`; an append-only JSONL file replayed at start.
- [ ] Tests: first-come assignment; ninth kind -> 0; fixed bins; totals per currency are exact (Decimal); restart
  keeps counts; a half-written last line is ignored.

### Task 3: Simulated rig
**Files:** `sim.py`; test `test_sim.py`; small refactor in `hardware/camera.py` so vision works without `pyrealsense2`
**Produces:** `SimArm` (the `ArmController` methods the job uses), `SimCamera`, `SimGripper`, `SimRecogniser`.
- [ ] Tests: the real detector finds the drawn coins; moving the arm shifts the picture; gripping removes a coin.

### Task 4: Sorting job
**Files:** `job.py`, `settings.py`; test `test_job.py`
**Consumes:** Tasks 1 to 3. **Produces:** `SortJob(rig, settings, tally, bins, recogniser, notify)` with `start(mode)`,
`pause()`, `resume()`, `stop()`, `state()`; modes `sort` and `count`.
- [ ] Tests: a mixed pile is sorted and counted exactly; every Review Focus line above that concerns the job.

### Task 5: Machine process
**Files:** `machine.py`; test `test_machine.py`
**Produces:** `serve(conn, rig)`; commands as dicts `{"do": name, ...}`; state messages five times a second.
- [ ] Tests: the stop command works while a job runs; losing the pipe ends the job; an unknown command gives an error.

### Task 6: Screen
**Files:** `screen/`, `__main__.py`; test `test_screen.py` (offscreen)
- [ ] `python3 -m moneysort --sim` opens the main page; Start, Pause, STOP and Service work; screenshots checked at 800x480.

### Task 7: Install files and docs
**Files:** `deploy/`, `README.md`, `CLAUDE.md`, `docs/ARCHITECTURE.md`
- [x] Autostart unit, VNC setup, switch scripts and updated docs (`docs/MACHINE.md`).
- [ ] Installed by the owner, after the arm checks.
