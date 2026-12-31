#!/bin/bash
# trial.sh LABEL METHOD N BURNERS [hold]
R=${ROOT:-/opt/stonking}; L=$(wc -l < $R/lab/vte.log)
P=(); for i in $(seq 1 $4); do (while :; do :; done) & P+=($!); done
chroot $R /lab/run.sh python3 /lab/paste.py $2 $3 $1 ${5:-12} ${6:-0} > /tmp/lab/p.log 2>&1; sleep .6
[ ${#P[@]} -gt 0 ] && kill "${P[@]}"; wait 2>/dev/null
tail -n +$((L+1)) $R/lab/vte.log > /tmp/lab/$1.txt
echo "$1 $2 burners=$4 hold=${5:-12}: sent $3, Insert+Shift $(grep -c 'key-press-event 118 Insert 1$' /tmp/lab/$1.txt), plain Insert $(grep -c 'key-press-event 118 Insert 0$' /tmp/lab/$1.txt), focus-out $(grep -c focus-out /tmp/lab/$1.txt), pasted $(grep -ohE "$1[0-9]{2}z" /tmp/lab/$1.txt | sort -u | wc -l), pty: $(grep ' pty ' /tmp/lab/$1.txt | sed 's/.* pty [0-9a-f]* //' | grep -v "$1" | tr '\n' ' ' | head -c 300)"
