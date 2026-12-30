#!/bin/bash
# Switch this machine from the old dashboard to the new program. Run ON THE PI:
#     bash ~/projects/moneysort/deploy/switch_to_new.sh
#
# The new program needs the motors and the camera for itself, so this turns the old one off, also after a reboot.
# If the new one does not start, the old one is put back. To go back later: deploy/switch_to_old.sh
set -e
DIR="/home/money-sorter/projects/moneysort"
MARK=/etc/moneysort-new-program

if [ "$(id -un)" != money-sorter ]; then echo "Run this as money-sorter, without sudo."; exit 1; fi

echo "== 1. Check that everything the new program needs is there =="
PACKAGES="python3-pyside6.qtquick qml6-module-qtquick qt6-wayland fonts-noto-core"
if ! dpkg -s $PACKAGES >/dev/null 2>&1; then
    echo "Installing the screen library ..."
    sudo apt-get update
    sudo apt-get install -y $PACKAGES
fi
cd "$DIR"
if ! /usr/bin/python3 -c "import lgpio, pyrealsense2, moneysort.machine, moneysort.screen.window"; then
    echo "Something is missing (see above). Nothing was changed."
    exit 1
fi
[ -s "$DIR/secrets/deepseek.key" ] || echo "NOTE: secrets/deepseek.key is missing, so coins cannot be recognised yet."

echo
echo "== 2. Make it safe =="
echo "The motors may let go for a moment. Switch the motor power off, or support the arm."
read -rp "Type yes to switch: " answer
if [ "$answer" != yes ]; then echo "Nothing was changed."; exit 1; fi

echo "== 3. Switch =="
sudo install -m 644 "$DIR/deploy/moneysort.service" /etc/systemd/system/moneysort.service
sudo install -D -m 644 "$DIR/deploy/moneysort-arm-off.conf" /etc/systemd/system/moneysort-arm.service.d/off.conf
sudo systemctl daemon-reload

start_new() {
    sudo systemctl stop moneysort-arm.service &&
    sudo touch "$MARK" &&
    { pkill -x cog; pkill -f 'chromium.*localhost:8080'; true; } &&
    sudo systemctl enable moneysort.service &&
    sudo systemctl restart moneysort.service &&
    sleep 12 &&
    systemctl is-active --quiet moneysort.service &&
    [ "$(systemctl show -p NRestarts --value moneysort.service)" = 0 ]
}
if ! start_new; then
    echo
    echo "The new program did not start. Its last messages:"
    sudo journalctl -u moneysort.service -n 20 --no-pager || true
    echo "Putting the old one back ..."
    bash "$DIR/deploy/switch_to_old.sh" --yes
    exit 1
fi
echo
echo "Done. The new program is on the touchscreen, also after a restart. The arm must be homed before use."
echo "To go back:  bash $DIR/deploy/switch_to_old.sh"
