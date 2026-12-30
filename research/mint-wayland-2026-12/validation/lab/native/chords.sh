#!/bin/bash
# chords.sh LABEL BIN ACCEL KEYS: presses a Cinnamon shortcut that runs a command, on the emulated
# keyboard, before and during pastes: short and past the repeat delay, letter or modifiers up first.
cd "$(dirname "$0")"; out=${OUT:-out}; vm="python3 vm.py"
$vm user "rm -f /tmp/toggled; /share/bind.sh '$3'"
$vm user "/share/vmtrial.sh /lab/$2 8 1200" > $out/$1.verdict &
for i in $(seq 60); do sleep 1; $vm root 'grep -c connected /tmp/target.log; ls /tmp/go 2>/dev/null' | grep -qx 1 && break; done
sleep 2; python3 hid.py click 400 330; sleep 1; presses=0; $vm user 'touch /tmp/go'
while kill -0 $! 2>/dev/null; do
  python3 hid.py key $4 80; sleep .4; python3 hid.py key $4 80 modsfirst; sleep .4
  python3 hid.py key $4 900; sleep .4; python3 hid.py key $4 900 modsfirst; sleep .4; presses=$((presses+4))
done
$vm user 'cat /tmp/paste.log; echo; cat /tmp/target.log' > $out/$1.log
echo "$1: presses $presses commands $($vm user 'wc -l < /tmp/toggled') $(cat $out/$1.verdict)"
