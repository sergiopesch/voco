#!/bin/bash
# As root: gives VOCO's IBus engine a delay for each key, read from /lab/delay in milliseconds.
f=/usr/lib/voco/ibus/voco_ibus_engine.py; [ -f /lab/engine.orig ] || cp $f /lab/engine.orig
python3 - $f <<'P'
import re, sys
s = open("/lab/engine.orig").read()
s, n = re.subn(r"(def do_process_key_event\(.*?\)[^\n]*:\n(?:\s+\"\"\".*?\"\"\"\n)?)", lambda m: m[1] + "        import time; time.sleep(int(open('/lab/delay').read())/1000)\n", s, count=1, flags=re.S)
assert n == 1; open(sys.argv[1], "w").write(s)
P
echo 0 > /lab/delay; chmod 666 /lab/delay
