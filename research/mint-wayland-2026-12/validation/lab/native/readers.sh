#!/bin/bash
# readers.sh: normal pastes, then pastes beside a program that reads PRIMARY ten times a second, each without
# an input method delay and with VOCO's own IBus engine taking 45 ms a key.
cd "$(dirname "$0")"; vm="python3 vm.py"; S=org.cinnamon.desktop.input-sources
$vm user "gsettings set $S xkb-options '[]'; gsettings set $S sources \"[('xkb','us')]\""
./trial.sh us-new voco-new 25 700; ./trial.sh back-to-back-new voco-new 40 0
reader() { $vm root "systemd-run -q --unit=reader --uid=mint --setenv=DISPLAY=:0 --setenv=XAUTHORITY=\$(ls /run/user/1000/.mutter-Xwayland* /run/user/1000/.muffin* 2>/dev/null | head -1) /bin/sh -c 'while :; do timeout 1 xclip -o -selection primary > /dev/null && echo read; sleep .1; done'"; }
reader; sleep 3; $vm root 'journalctl -u reader --no-pager | tail -2'
for b in ${BINS:-held new}; do ./trial.sh reader-$b voco-$b 40 0; done
$vm user "echo 45 > /lab/delay; gsettings set $S sources \"[('xkb','us'),('ibus','voco')]\"; sleep 5; ibus engine voco; sleep 1; ibus engine"
for b in ${BINS:-held new}; do ./trial.sh reader45-$b voco-$b 15 1000; done
$vm root 'journalctl -u reader --no-pager | grep -c " read$"; systemctl stop reader'
