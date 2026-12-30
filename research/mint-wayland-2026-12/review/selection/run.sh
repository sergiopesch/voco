#!/bin/sh
set -eu
test ! -e /dev/uinput
test ! -e /dev/input
export DISPLAY=:177 LANG=C.UTF-8 HOME=/tmp/probe-home
mkdir -p "$HOME"
test ! -e /tmp/.X11-unix/X177
Xvfb :177 -screen 0 640x480x24 -nolisten tcp 2>/tmp/probe-x.log &
server=$!
trap 'kill "$server" 2>/dev/null || true' EXIT
for i in $(seq 1 100); do
    [ ! -S /tmp/.X11-unix/X177 ] || break
    sleep .02
done
kill -0 "$server"
test -S /tmp/.X11-unix/X177
dpkg-query -W xclip xvfb >&2
/lab/probe
