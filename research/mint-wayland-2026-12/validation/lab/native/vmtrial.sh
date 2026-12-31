#!/bin/bash
# vmtrial.sh BIN COUNT [PAUSE] [vte|entry]: BIN pastes COUNT texts with `desktop_paste` into a
# fresh window, in the session this runs in, once /tmp/go exists (the window was clicked).
bin=$1 count=$2 pause=${3:-700} mode=${4:-vte}
rm -f /tmp/go; python3 -u /share/target.py $mode > /tmp/target.log 2>&1 & t=$!
for i in $(seq 200); do [ -e /tmp/go ] && break; sleep .3; done
LAB_WARM=${LAB_WARM:-$(cat /tmp/warm 2>/dev/null || echo 5)} LAB_COUNT=$count LAB_PAUSE=$pause RUST_LOG=off $bin lab_paste --ignored --nocapture 2>&1 | grep -E "^LAB|panicked|test result" > /tmp/paste.log
sleep 1.5; kill $t
python3 /share/verdict.py /tmp/paste.log /tmp/target.log $count
