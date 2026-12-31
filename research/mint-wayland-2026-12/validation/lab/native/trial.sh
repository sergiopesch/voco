#!/bin/bash
# trial.sh LABEL BIN COUNT [PAUSE] [vte|entry]: one trial, its window clicked as by hand. Logs go to OUT.
out=${OUT:-out}; vm="python3 $(dirname "$0")/vm.py"
$vm user "/share/vmtrial.sh /lab/$2 $3 ${4:-700} ${5:-vte}" > $out/$1.verdict &
for i in $(seq 60); do sleep 1; $vm root 'grep -c connected /tmp/target.log; ls /tmp/go 2>/dev/null' | grep -qx 1 && break; done
sleep 3; python3 $(dirname "$0")/hid.py click 400 330; sleep 1; $vm user 'touch /tmp/go'; wait
$vm user 'cat /tmp/paste.log; echo; cat /tmp/target.log' > $out/$1.log
echo "$1: $(cat $out/$1.verdict)"
