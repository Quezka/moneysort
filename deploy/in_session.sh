#!/bin/bash
# Run a program on the touchscreen from outside the desktop (a service, SSH). Waits for the desktop to be ready.
#     bash in_session.sh PROGRAM [ARGUMENTS]
XDG_RUNTIME_DIR="/run/user/$(id -u)"
export XDG_RUNTIME_DIR
while true; do
    for s in "$XDG_RUNTIME_DIR"/wayland-[0-9]; do
        if [ -S "$s" ]; then
            WAYLAND_DISPLAY="$(basename "$s")"
            export WAYLAND_DISPLAY
            exec "$@"
        fi
    done
    sleep 1
done
