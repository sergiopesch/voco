#!/bin/bash
# keysay.sh LABEL APP COUNT WAV: dictates into a terminal, started and stopped with the emulated keyboard's own Super+X,
# bound to `voco --toggle` in Cinnamon's custom shortcuts.
cd "$(dirname "$0")"; vm="python3 vm.py"; l=$OUT/$1-$2
$vm user "printf '#!/bin/sh\nexec /lab/app-$2 --toggle\n' > /tmp/toggle.sh; chmod +x /tmp/toggle.sh; sed 's#/share/toggle.sh#/tmp/toggle.sh#' /share/bind.sh > /tmp/bind.sh; bash /tmp/bind.sh '<Super>x'"
$vm user ': > /tmp/target.log; (setsid nohup python3 -u /share/target.py vte >> /tmp/target.log 2>&1 &)'; sleep 6; python3 hid.py click 400 330; sleep 2
: > /tmp/vmshare/near.txt
mark() { $vm user "python3 -c 'import time; print(round(time.monotonic(), 3), \"$1\", flush=True)' >> /tmp/target.log"; }
ended() { $vm user 'grep -c dictation_interrupted ~/.local/state/voco/performance/performance.jsonl'; }
for i in $(seq $3); do n=$(ended); mark "toggle on"; python3 hid.py key meta_l+x; sleep 4; $vm user "paplay --device=lab /share/$4"; sleep 1
  if [ "$(ended)" = "$n" ]; then python3 hid.py key meta_l+x; mark "toggle off"; else mark interrupted; fi; sleep ${AFTER:-8}; done
$vm user 'cat /tmp/target.log; pkill -f target.py' > $l.log; cp /tmp/vmshare/near.txt $l.speech; python3 said.py $l.log $l.speech
