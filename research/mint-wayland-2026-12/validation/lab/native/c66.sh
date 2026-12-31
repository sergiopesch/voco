#!/bin/bash
# c66.sh: old and final code on Cinnamon 6.6, in the same kind of computer.
cd "$(dirname "$0")"; vm="python3 vm.py"; S=org.cinnamon.desktop.input-sources
$vm user 'cinnamon --version; dpkg -l muffin cinnamon ibus xclip | tail -4'
for b in before held; do ./trial.sh c66-us-$b voco-$b 15 700; done
./trial.sh c66-entry-held voco-held 10 700 entry
$vm user "gsettings set $S sources \"[('xkb','us'),('xkb','de')]\"; gsettings set $S xkb-options \"['grp:lshift_toggle']\""; sleep 3
for b in before held; do ./trial.sh c66-lshift-$b voco-$b 10 700; done
$vm user "gsettings set $S xkb-options '[]'; gsettings set $S sources \"[('xkb','us')]\""
$vm root 'systemd-run -q --unit=busy python3 /share/busy.py 8; sleep 3; uptime'
for b in before held; do ./trial.sh c66-load-$b voco-$b 25 700; done
$vm root 'uptime; systemctl stop busy'; echo done
