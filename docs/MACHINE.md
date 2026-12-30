# The new program: install, use, go back

The new program moves a pile of coins to one place and counts them, from the touchscreen, with no web page. It is ready to install but **not yet tried on the
real arm**. Until you switch, the Pi keeps running the old dashboard, also after `deploy.sh`.

Only one of the two can run, because each needs the motors and the camera for itself.

## Try it on a PC first

```sh
python3 -m moneysort --sim      # pretend arm, camera and coins (needs PySide6 with QtQuick, and OpenCV)
```

## Switch to the new program

On the Pi, in a terminal:

1. Get the latest code: `bash ~/projects/moneysort/deploy/deploy.sh`
2. Put the OpenRouter key (`sk-or-...`) or the DeepSeek key in `~/projects/moneysort/secrets/deepseek.key`, then
   `chmod 600 ~/projects/moneysort/secrets/deepseek.key`. The key is not in the repo.
3. Switch the motor power off, or support the arm.
4. Run `bash ~/projects/moneysort/deploy/switch_to_new.sh` and type `yes`.
5. Look at the touchscreen: the new program should be there within a minute.
6. Motor power on, then home the arm.

The script installs the screen library if it is missing (`python3-pyside6.qtquick`, `qml6-module-qtquick`,
`qt6-wayland` and the font `fonts-noto-core`). If the new program does not start, the script puts the old one
back by itself.

From then on `deploy.sh` updates and restarts the new program.

## Go back to the old dashboard

1. Switch the motor power off, or support the arm.
2. Run `bash ~/projects/moneysort/deploy/switch_to_old.sh` and type `yes`.

Counts, settings and coin photos stay in `data/`.

## See the touchscreen from a PC (VNC)

It works with either program and always asks for a login.

1. On the Pi: `bash ~/projects/moneysort/deploy/setup_vnc.sh`, and choose a password.
2. If it says another VNC server is running, turn that one off as it explains and run it again.
3. On the PC: open TigerVNC Viewer and connect to `money-sorter.local`.
4. Accept the machine's certificate the first time, then log in as `money-sorter` with that password.

- Change the password: run the script again.
- Turn it off: `sudo systemctl disable --now moneysort-vnc`

The connection is encrypted and works from the home network only. Whoever logs in can move the arm, so choose a good password.

## Before the first count with the pump

1. Calibrate the nozzle.
2. Put a deep box to the side, out of the camera's view. Move the nozzle well above it and save the drop place.
3. Make the pile 30 to 33 cm from the base, straight ahead, and lower than 9 cm.
4. Pause before adding coins to the pile.

Check the count by hand at first: two thin coins lifted together count as one, and a coin that falls on the way to the box
is counted anyway. The machine cannot notice either.

## The value in euro

Rates come once a day from the European Central Bank, then the Bank of Italy for the other currencies. Neither gives one for
the rouble: type it in, as roubles for one euro. Coins without a rate, or no longer in use, are left out of the euro total.
Without internet the last rates are used, with their date.

## The coin photos

For each coin the camera stops its normal picture, takes one sharp photo and starts again.

| Cable | Photo | Extra time per coin (calculated) |
|---|---|---|
| USB 2 (now) | 1280x720 | about 12 s |
| USB 3 | 1920x1080 | about 3 s |

The live picture stands still meanwhile. If the sharp photo fails, the normal picture is used.

**Prova moneta** (in the Menu) photographs one coin under the camera and shows the photo and the answer; the arm stays still and nothing is counted.
A touch on the coin photo switches to the same photo with the edges of its relief in red, and back. The recogniser gets
both; `"red_edges": false` in `data/settings.json` sends the plain one only (restart after editing).
**Avvicina**, on the same page, does move the arm: down to the photo distance above the coin. The last 50 tests are in `data/tests/`.

## The camera settings (Fotocamera)

**Auto** leaves exposure or white balance to the camera. It cannot tell which values it chose, so the page shows
"Automatico" instead of a number. **Manuale** and **Copia dall'automatico** try values until the picture is as bright and
as warm as the automatic one: this takes some seconds, and nothing may move in the picture meanwhile. If it does not
succeed the page says so.

## Teaching your own coins (Impara moneta)

A coin you have taught is recognised from its photos, on the machine: at once, without internet and at no cost. Only a
coin the photos do not know is sent to DeepSeek; **DeepSeek: no** on the page stops that, and such a coin then counts as
not recognised. A counted coin still needs a measured diameter.

Menu, then **Impara moneta**: choose the currency and the value (**Altra** for an old currency, or **Gettone** for
something that is not a coin), then side 1. Press **Scatta**, turn the coin by a sixth, and again: 6 photos, at least 4.
Then turn it over and do side 2. Use the same lamp as when counting. The arm does not move and nothing is sent.
**Monete imparate** lists what is learnt and deletes a coin. The photos are in `data/samples/` and stay after an update.

Photos from earlier coin tests can be taken over (with a `labels.json`, see the top of the script):
`python3 tools/import_samples.py FOLDER`, then restart the program.

## The event log (Registro)

**Spegni** (in the Menu, bottom right) switches the machine off after asking. Wait about 15 seconds, then cut the power.

Menu, then **Registro**: everything that happened, newest first, with its time: buttons pressed, homing, moves, coins, camera,
home switches, pump, exchange rates, faults. It stays after a restart.

- **Avvisi** and **Allarmi** show only those. The arrows at the top choose the day.
- An alarm stays at the top of the page, and as a number beside Menu, until its reason is gone. **Conferma allarmi** means "I have seen it".
- While you read further down the list stands still. **Nuovi eventi** takes you to what came meanwhile.

The files are in `data/events/`, one per day, one line per event. About 30 days are kept, at most 40 MB. After a power cut the last
half a minute can be missing. The recognition key and pictures are never in them.

## If something is wrong

| Problem | Do this |
|---|---|
| Which program is running? | `systemctl status moneysort moneysort-arm` |
| Messages of the new program | `journalctl -u moneysort -n 50` |
| Messages of VNC | `journalctl -u moneysort-vnc -n 50` |
| Is the sharp photo working? | the messages say `no still at ...` when it is not |
