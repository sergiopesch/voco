#!/bin/bash
# restart.sh SOURCES : new private Cinnamon + VTE target, clicked for focus
R=${ROOT:-/opt/stonking}
for p in $(pgrep -f 'cinnamon --wayland --nested|/lab/target.py|Xvfb :77|ibus-daemon --panel disable|/usr/libexec/ibus|voco_ibus_engine|wl-copy|dbus-daemon --session --address=unix:path=/tmp/rt/sys'); do [ "$(readlink /proc/$p/root)" = $R ] && kill $p; done; sleep 1
(setsid chroot $R env WM="$WM" SOURCES="$1" XKBOPT="$XKBOPT" PERWIN="$PERWIN" /lab/up.sh >/tmp/lab/up.out 2>&1 &); sleep 9
(setsid chroot $R /lab/run.sh env GDK_BACKEND=wayland $TENV python3 -u /lab/target.py ${2:-vte} > $R/lab/vte.log 2>&1 &); sleep 3
chroot $R env DISPLAY=:77 xdotool mousemove 400 300 click 1; sleep 1
chroot $R /lab/run.sh ibus engine 2>&1 | tail -1; grep -q focus-in $R/lab/vte.log || { echo NOT READY; grep -E "ERROR|rror:" $R/lab/cinnamon.log | head -4; exit 1; }
