#!/bin/bash
# See and use the touchscreen from a PC (VNC). Run ON THE PI; run it again to change the password:
#     bash ~/projects/moneysort/deploy/setup_vnc.sh
#
# Always needs the login chosen here and is always encrypted. Reachable from the home network only.
# The password is kept in ~/.config/moneysort-vnc/config, readable only by this user, never in the repo.
set -e
umask 077
DIR="/home/money-sorter/projects/moneysort"
CONF="$HOME/.config/moneysort-vnc"
NAME=money-sorter

if [ "$(id -un)" != money-sorter ]; then echo "Run this as money-sorter, without sudo."; exit 1; fi
command -v wayvnc >/dev/null || { echo "wayvnc is missing: sudo apt install wayvnc"; exit 1; }

sudo systemctl stop moneysort-vnc.service 2>/dev/null || true
if ss -Hltn 'sport = :5900' | grep -q .; then
    echo "Another VNC server is already running (port 5900), with its own login settings."
    echo "Turn it off first:  sudo raspi-config  ->  Interface Options  ->  VNC  ->  No"
    echo "Then run this script again."
    exit 1
fi

echo "Choose a VNC password: at least 10 characters, not the password of the Pi."
while true; do
    read -rsp "Password: " pass; echo
    read -rsp "Again: " again; echo
    if [ "$pass" != "$again" ]; then echo "They differ."
    elif [ "${#pass}" -lt 10 ]; then echo "Too short."
    elif [[ "$pass" =~ ^[[:space:]]|[[:space:]]$ ]]; then echo "No spaces at the start or end."
    else break; fi
done

mkdir -p "$CONF"
chmod 700 "$CONF"
if [ ! -s "$CONF/rsa_key.pem" ]; then
    ssh-keygen -q -m pem -t rsa -b 3072 -N "" -f "$CONF/rsa_key.pem"
fi
if [ ! -s "$CONF/tls_cert.pem" ]; then
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:secp384r1 -sha384 -days 3650 -nodes \
        -keyout "$CONF/tls_key.pem" -out "$CONF/tls_cert.pem" -subj "/CN=$(hostname).local" \
        -addext "subjectAltName=DNS:$(hostname).local,DNS:$(hostname)" 2>/dev/null
fi
printf '%s\n' use_relative_paths=true address=0.0.0.0 port=5900 enable_auth=true "username=$NAME" "password=$pass" \
    rsa_private_key_file=rsa_key.pem private_key_file=tls_key.pem certificate_file=tls_cert.pem > "$CONF/config"
chmod 600 "$CONF"/*

sudo install -m 644 "$DIR/deploy/moneysort-vnc.service" /etc/systemd/system/moneysort-vnc.service
sudo systemctl daemon-reload
sudo systemctl enable moneysort-vnc.service
sudo systemctl restart moneysort-vnc.service
sleep 3
if ! systemctl is-active --quiet moneysort-vnc.service; then
    sudo journalctl -u moneysort-vnc.service -n 20 --no-pager
    echo "VNC did not start (see above)."
    exit 1
fi
echo
echo "Done. On the PC open TigerVNC Viewer, connect to money-sorter.local, user: $NAME"
echo "To turn it off:  sudo systemctl disable --now moneysort-vnc"
