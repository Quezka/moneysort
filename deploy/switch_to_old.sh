#!/bin/bash
# Go back from the new program to the old dashboard. Run ON THE PI:
#     bash ~/projects/moneysort/deploy/switch_to_old.sh
#
# The counts, settings and photos of the new program (data/) are kept.
set -e
DIR="/home/money-sorter/projects/moneysort"
MARK=/etc/moneysort-new-program

if [ "$(id -un)" != money-sorter ]; then echo "Run this as money-sorter, without sudo."; exit 1; fi
if [ "$1" != --yes ]; then
    echo "The motors may let go for a moment. Switch the motor power off, or support the arm."
    read -rp "Type yes to go back to the old program: " answer
    if [ "$answer" != yes ]; then echo "Nothing was changed."; exit 1; fi
fi

if [ -e /etc/systemd/system/moneysort.service ]; then
    echo "Stopping the new program (it finishes its move first) ..."
    sudo systemctl disable --now moneysort.service
fi
sudo rm -f "$MARK"
sudo systemctl restart moneysort-arm.service

# The browser on the touchscreen; kiosk.sh waits for the old program to answer.
pkill -x cog || true
setsid bash "$DIR/deploy/in_session.sh" bash "$DIR/kiosk.sh" >/dev/null 2>&1 </dev/null &

echo "Done. The old dashboard is back on the touchscreen and on http://money-sorter.local:8080"
