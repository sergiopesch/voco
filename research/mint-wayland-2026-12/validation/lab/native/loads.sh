#!/bin/bash
# loads.sh: pastes beside BUSY (8) processes that never rest, on 4 processors, without VOCO's IBus
# engine and with it. The load average before and after each half shows they ran.
cd "$(dirname "$0")"; vm="python3 vm.py"; S=org.cinnamon.desktop.input-sources
load() { $vm root 'uptime; echo "busy processes: $(pgrep -fc "^/bin/sh -c while")"'; }
$vm user "gsettings set $S sources \"[('xkb','us')]\""
$vm root "for i in \$(seq ${BUSY:-8}); do systemd-run -q --unit=busy\$i /bin/sh -c 'while :; do :; done'; done; sleep 30"; load
$vm user 'echo 30 > /tmp/warm'
for b in before after held; do ./trial.sh busy-$b voco-$b 25 700; done; load
$vm user "echo 0 > /lab/delay; gsettings set $S sources \"[('xkb','us'),('ibus','voco')]\"; sleep 5; ibus engine voco"
for b in before after held; do ./trial.sh busyibus-$b voco-$b 25 700; done; load
$vm user 'rm /tmp/warm'; $vm root "systemctl stop 'busy*'"
