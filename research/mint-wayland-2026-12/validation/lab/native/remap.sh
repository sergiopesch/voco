#!/bin/bash
# remap.sh LABEL CONFIG: keyd with CONFIG over every keyboard, then old and new pastes.
cd "$(dirname "$0")"; out=${OUT:-out}
python3 vm.py root "mkdir -p /etc/keyd; printf '$2' > /etc/keyd/default.conf; pkill -x keyd.rvaiya; sleep 1; (setsid keyd.rvaiya > /tmp/keyd.log 2>&1 &); sleep 2"
for b in before held; do ./trial.sh $1-$b voco-$b 6 1000; done
python3 vm.py root 'pkill -x keyd.rvaiya; cat /tmp/keyd.log' | tee $out/$1.keyd
