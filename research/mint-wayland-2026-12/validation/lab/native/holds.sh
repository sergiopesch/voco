#!/bin/bash
# holds.sh LABEL BIN ACCEL KEYS key|hold: the shortcut is held down through every paste, whole (key)
# or with its modifiers let go first (hold).
cd "$(dirname "$0")"; out=${OUT:-out}; vm="python3 vm.py"
$vm user "rm -f /tmp/toggled; /share/bind.sh '$3'"
$vm user "/share/vmtrial.sh /lab/$2 6 1200" > $out/$1.verdict &
for i in $(seq 60); do sleep 1; $vm root 'grep -c connected /tmp/target.log; ls /tmp/go 2>/dev/null' | grep -qx 1 && break; done
sleep 2; python3 hid.py click 400 330; sleep 1; $vm user 'touch /tmp/go'; sleep 3
python3 hid.py $5 $4 14000; wait
$vm user 'cat /tmp/paste.log; echo; cat /tmp/target.log' > $out/$1.log
echo "$1: commands $($vm user 'wc -l < /tmp/toggled') $(cat $out/$1.verdict)"
