#!/bin/bash
# Pull latest code and restart the arm daemon so changes take effect.
#
# This is the canonical deploy script; deploy/setup.sh installs a copy to
# ~/deploy.sh so the familiar `bash ~/deploy.sh` now also restarts moneysort-arm
# (a plain git pull isn't enough -- the daemon holds the old code in memory).
set -e
cd /home/money-sorter/projects/moneysort
git pull
source .env/bin/activate
pip install -r requirements.txt
if [ -e /etc/moneysort-new-program ]; then      # made by deploy/switch_to_new.sh
    sudo install -m 644 deploy/moneysort.service /etc/systemd/system/moneysort.service
    sudo systemctl daemon-reload
    sudo systemctl restart moneysort && echo "restarted the new program"
else
    sudo systemctl restart moneysort-arm 2>/dev/null && echo "restarted moneysort-arm" || true
fi
echo "deploy complete"
