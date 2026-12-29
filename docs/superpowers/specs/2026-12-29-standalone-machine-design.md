# Money Sorter: standalone machine

Status: **approved 2026-12-29**, then changed the same day: coins of any currency, recognised by an online AI model.
"Decided" = the owner said it. "Proposed" = a suggestion that can be changed.

## Purpose

A self-contained, industrial-style coin sorter. You switch it on, put a pile of coins under the arm and press
Start. It picks the coins one by one, works out what each one is, drops it in the right bin and shows the count
and the total.

## Goals

- Works on its own: its own touchscreen, no PC needed. Recognising coins needs internet. (Decided)
- Can also be managed from a PC on the network. One shared screen is fine. (Decided)
- Much simpler than today: no HTTP, no browser, no separate terminal scripts. (Decided)
- Recognises, sorts and counts coins of **any currency**: euro, US cents, roubles, yuan, yen and others. (Decided)
- Everything rechecked on the real arm from the beginning, watched by a webcam. (Decided)

## Not in this version

- Banknotes. (Proposed)
- Detecting fakes. Anything not recognised goes to the reject bin. (Proposed)
- Converting between currencies: each currency has its own total. (Proposed)
- A separate PC interface, or using it over the internet.

It has failed if it miscounts without saying so, needs a terminal for normal use, or can only be stopped by software.

## Structure

One installed application that starts at power-on, made of two processes:

```
 touchscreen ----+
                 +--> SCREEN (Qt) <-- local pipe --> MACHINE
 PC, VNC viewer -+    draws, sends buttons           arm, camera, pump, sorting job, counts
```

- **Machine** is the only owner of the motors, camera and pump. The sorting job runs here.
- **Screen** shows state and sends commands: start, pause, stop, home, jog, settings. It has no machine logic.
- Two processes, because drawing the screen must not delay the pulses sent to the motors. If the screen stops
  responding, the machine finishes the current move, pauses and holds position.
- **PC access:** VNC shows the touchscreen, with a password, on the local network only.

### Approaches considered

| Approach | Result |
|---|---|
| **One native app + VNC** | **Chosen.** One interface, no web layer. Cost: PC and touchscreen show the same page, and the PC needs a viewer. |
| Keep the web dashboard, move sorting into the daemon | Rejected: keeps HTTP and the kiosk browser workarounds. |
| Rewrite everything | Rejected: throws away motor fixes that were found on the real arm. |

### Code

| Keep | Change | Remove at the end |
|---|---|---|
| `domain/`, `hardware/stepper.py`, `app/arm.py` | `app/controller.py`, `hardware/camera.py`, `vision.py`, `hardware/gripper.py` (connect it) | `interface/`, the HTTP tools in `tools/`, `kiosk.sh` |

The pick cycle in `tools/center_coin.py` becomes a job with named steps instead of prints and keyboard questions.
Its settings and calibration files become one settings file. The old code is removed only after its replacement
works on the arm.

## Screen

Large text, strong contrast, big touch targets. Italian, with an English option.

```
+--------------------------------------------------------------+
|  READY                                       [ SERVICE ]     |
+-----------------------------+--------------------------------+
|                             |   Bin 1  2 EUR     x 4         |
|                             |   Bin 2  25 US c   x 7         |
|        live camera          |   Bin 3  5 RUB     x 3         |
|     (coin outlined and      |   Rejected         x 1         |
|          named)             |                                |
|                             |   EUR 8.00  USD 1.75  RUB 15   |
+-----------------------------+--------------------------------+
|   [      START      ]    [  PAUSE  ]    [      STOP      ]   |
+--------------------------------------------------------------+
```

- **Pause** finishes the current coin. **STOP** halts movement and cuts motor torque at once. After STOP the arm must be homed.
- **Service page:** homing, manual movement, bin positions, calibration, pump test, settings, log, restart, power off.
- Problems are shown in plain words with the next action, for example "Shoulder switch not found. Check the cable."

## Recognising the coins

### Approaches considered

| Approach | Result |
|---|---|
| **Online AI model, given a photo and the measured size** | **Chosen.** No fixed list of coins can cover every currency. Cost: needs internet, an account and payment. |
| Measure size and colour only | Rejected as the main method: needs a table of every coin, and different currencies share sizes. The measurement is kept as extra evidence. |
| Train our own model | Rejected: needs labelled photos of every coin. |

### How it works

1. Choose the top coin of the pile, so that its whole face is visible.
2. Move above it, stop, take a sharp close-up and measure the diameter in millimetres.
3. Send the cropped photo, the diameter and the colours to the model. It must answer in a fixed form: country,
   currency, value, confidence, or "unknown".
4. The arm goes on to pick the coin while the answer is on its way. It waits above the bins if it has to.
5. A coin is accepted only if the answer is well-formed and confident. Otherwise it goes to the reject bin.
6. A coin is counted only when the pick is confirmed: by the vacuum sensor, or, without one, by the coin no longer
   being where it was.

**One camera (proposed).** The photo is taken before the pick: once the arm holds a coin, the cup hides its top face
and the coin is out of the arm camera's view. The RealSense must take these stills at 1920x1080. At 25 cm a 23 mm coin
is then about 130 pixels wide, against about 55 at today's 640x480 (both calculated). Whether that is sharp enough is
tested on a table with `tools/coin_photo.py` before anything is built on it.

**Second camera (optional, only if the test shows a need).** Fixed to the base, looking up, with its own light. The arm
passes each held coin over it, so the model gets both faces. It only needs to be used for coins the first photo
could not settle.

- **Provider:** DeepSeek, model `deepseek-flash` (decided). It sits behind one small interface, so it can be changed in the settings without touching the sorting code.
- **Key:** stored in a file on the machine that git ignores, readable only by the machine's user. Never shown or logged.
- **What is sent:** only the cropped coin photo and its measurements.
- **No internet:** retry, then pause with a clear message. The machine never guesses.
- Every photo, answer and measurement is saved on the machine, so mistakes can be reviewed.

A fixed light next to the camera is strongly advised, because the model has to read worn, shiny faces.

**Target:** on a labelled test set of mixed currencies, no more than 1% wrong and no more than 10% rejected (proposed).
Compare providers on that same set before choosing one.

## Bins

Nine positions in an arc around the base: eight for coins, one for rejects. With many currencies the bins cannot be
fixed, so each new kind of coin takes the next free bin and the screen shows what is in each one. A bin can also be
set by hand. When all eight are taken, further kinds go to the reject bin but are still counted. Each position is
taught on the service page.

## Safety

- **Physical emergency stop** (needed, not in the current wiring notes): a latching red button that cuts the
  24 V motor supply without involving the Pi. An extra contact to the Pi lets the screen show it.
- The drivers are enabled by default when the Pi is not driving the enable pin. If the program dies, the motors stay
  powered, so the software stop cannot be the only one.
- The machine always starts stopped. It never moves at power-on without someone pressing a button.
- Any stop loses the arm's position, so homing is required before the next run.
- The pump releases the coin on a stop.

## Rechecking the arm, with the webcam

The webcam gives still photos from the side. It confirms where the arm ended up; it cannot stop a crash.
For each movement: say what will move, take a photo, make a small slow move, take another photo and compare.
Someone stands at the arm with a hand on the motor power for every movement.

| # | Check | Passes when |
|---|---|---|
| 1 | Wiring and switches, no movement | each switch changes when pressed by hand |
| 2 | Software stop | motors go loose, and stay loose until re-enabled |
| 3 | Each axis alone, small move | right axis, right direction, returns to its mark |
| 4 | Homing, 5 times | same place each time, within 1 mm at the tip |
| 5 | 90 degree moves | the angle looks right in the photo and on a protractor |
| 6 | Go to 5 measured points | tip within 10 mm (the current model's fit is about 1 cm) |
| 7 | Camera | steady picture on USB3 for 30 minutes |
| 8 | Centre over one coin, 10 times | tip within 2 mm of the coin's centre |
| 9 | Pick, once the pump is fitted | 18 out of 20 |
| 10 | Full run with mixed coins | the target above |

A failed check is fixed before moving on.

## Build order

1. Machine process and sorting job, tested against a simulated arm and camera.
2. Screen and VNC.
3. Coin recognition: first with a stand-in model, then with real photos once there is an account and key.
4. Checks 1 to 8 on the arm.
5. Pump, bins and checks 9 and 10.

Without a pump the machine can still run **count only**: it recognises and counts the coins without picking them.

## Still to confirm

- Whether the pump, valve, nozzle and vacuum sensor are fitted. Assumed: no.
- The touchscreen's size and resolution. The layout must adapt; assumed minimum 800x480.
- The operating system version on the Pi, which decides the Qt and VNC packages.
- Where the webcam plugs in. Assumed: the PC, with the arm in view.
