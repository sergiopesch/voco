#!/bin/bash
# caps.sh: pastes with the option that makes Shift cancel Caps Lock, with Caps Lock off, then on before each
# run (the emulated keyboard's own key), and a stock layout with Caps Lock on.
cd "$(dirname "$0")"; vm="python3 vm.py"; S=org.cinnamon.desktop.input-sources
caps() { $vm root 'for l in /sys/class/leds/*::capslock; do echo "$l $(cat $l/brightness)"; done'; }
opt() { $vm user "gsettings set $S sources \"[('xkb','de')]\"; gsettings set $S xkb-options '[]'; sleep 1; gsettings set $S sources \"[('xkb','us')]\"; gsettings set $S xkb-options \"$1\"; sleep 2"; }
opt "['shift:both_capslock_cancel']"
for b in ${BINS:-before new}; do
  echo "caps off:"; caps; ./trial.sh caps-off-$b voco-$b 10 700
  python3 hid.py key caps_lock; sleep 1; echo "caps on:"; caps; ./trial.sh caps-on-$b voco-$b 10 700; echo after:; caps
  [ "$(caps | grep -c ' 0$')" = "$(caps | wc -l)" ] || python3 hid.py key caps_lock
done
opt "[]"; python3 hid.py key caps_lock; sleep 1; caps; ./trial.sh caps-on-stock-new voco-new 10 700; python3 hid.py key caps_lock
