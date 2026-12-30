#!/bin/bash
# pin.sh K cmd... : session's compositor, IBus and target share CPU 0 with K busy loops
K=$1; shift; PIDS=$(for p in $(pgrep -f 'cinnamon --wayland|ibus|target.py|Xvfb :77|dbus-daemon'); do [ "$(readlink /proc/$p/root)" = $ROOT ] && echo $p; done)
for p in $PIDS; do taskset -acp 0 $p >/dev/null 2>&1; done
B=(); for i in $(seq 1 $K); do taskset -c 0 bash -c 'while :; do :; done' & B+=($!); done
"$@"; [ $K -gt 0 ] && kill "${B[@]}"; wait 2>/dev/null
for p in $PIDS; do taskset -acp 0-3 $p >/dev/null 2>&1; done
