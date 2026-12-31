#!/bin/bash
# say.sh LABEL MODE COUNT WAV: one run of dictate.sh, its window clicked as by hand.
out=${OUT:-out}; vm="python3 $(dirname "$0")/vm.py"
$vm user "AFTER=${AFTER:-8} /share/dictate.sh $2 $3 $4" > $out/$1.dictate &
for i in $(seq 60); do sleep 1; $vm root 'grep -c connected /tmp/target.log; ls /tmp/go 2>/dev/null' | grep -qx 1 && break; done
sleep 3; python3 $(dirname "$0")/hid.py click 400 330; sleep 1; $vm user 'touch /tmp/go'; wait
$vm user 'cat /tmp/target.log' > $out/$1.log
