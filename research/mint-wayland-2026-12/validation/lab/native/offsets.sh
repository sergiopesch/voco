#!/bin/bash
# offsets.sh: one other read of PRIMARY at a set time after each Insert, with VOCO's IBus engine taking 45 and 150 ms a key.
cd "$(dirname "$0")"; vm="python3 vm.py"; S=org.cinnamon.desktop.input-sources
$vm user "gsettings set $S sources \"[('xkb','us'),('ibus','voco')]\"; sleep 5; ibus engine voco; sleep 1; ibus engine"
for d in ${DELAYS:-45 150}; do $vm user "echo $d > /lab/delay"
  for o in ${OFFSETS:-0 100 250 400}; do
    $vm root "systemctl stop offset 2>/dev/null; systemctl reset-failed offset 2>/dev/null; systemd-run -q --unit=offset --setenv=DISPLAY=:0 --setenv=XAUTHORITY=\$(ls /run/user/1000/.muffin-Xwaylandauth* | head -1) python3 -u /share/offset-reader.py $o"
    ./trial.sh ime$d-read$o-${BIN:-final} voco-${BIN:-final} ${COUNT:-15} 1000
    $vm root 'journalctl -u offset -o cat --no-pager | awk "/keyboard/{t=\"\"}{t=t\$0\"\n\"}END{printf t}"' > $OUT/ime$d-read$o-${BIN:-final}.reader
  done; done
$vm root 'systemctl stop offset'; $vm user "echo 0 > /lab/delay; gsettings set $S sources \"[('xkb','us')]\""
