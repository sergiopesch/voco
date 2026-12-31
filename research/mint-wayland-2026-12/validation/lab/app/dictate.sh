#!/bin/bash
# dictate.sh MODE COUNT WAV: opens a target window, then COUNT times starts dictation with `voco --toggle`,
# plays WAV into the private microphone and stops. Run in the session, once /tmp/go exists.
mode=$1 count=$2 wav=$3; app=$(readlink /proc/$(pgrep '^(voco|app-)' | head -1)/exe)
rm -f /tmp/go; : > /tmp/target.log; python3 -u /share/target.py $mode >> /tmp/target.log 2>&1 & t=$!
for i in $(seq 200); do [ -e /tmp/go ] && break; sleep .3; done
perf=~/.local/state/voco/performance/performance.jsonl
ended() { grep -c dictation_interrupted $perf; }
for i in $(seq $count); do before=$(ended)
  python3 -c 'import time; print(round(time.monotonic(), 3), "toggle on", flush=True)' >> /tmp/target.log
  $app --toggle; sleep 4; paplay --device=lab /share/$wav; sleep 1
  # VOCO ends a dictation itself when this slow computer drops sound or speech falls behind.
  if [ "$(ended)" = "$before" ]; then $app --toggle; word="toggle off"; else word=interrupted; fi
  python3 -c 'import sys, time; print(round(time.monotonic(), 3), sys.argv[1], flush=True)' "$word" >> /tmp/target.log
  sleep ${AFTER:-8}
done
kill $t
