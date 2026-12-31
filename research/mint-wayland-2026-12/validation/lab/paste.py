"""Private lab: N pastes as VOCO's wl-copy route does them, over XTEST on the private Xvfb.
usage: paste.py METHOD N LABEL [hold_ms]   METHOD: wl|x"""
import subprocess, sys, time
from Xlib import X, display
from Xlib.ext import xtest
d = display.Display(':77')
def key(code, down):
    xtest.fake_input(d, X.KeyPress if down else X.KeyRelease, code); d.sync()
method, n, label = sys.argv[1], int(sys.argv[2]), sys.argv[3]
hold = float(sys.argv[4]) / 1000 if len(sys.argv) > 4 else .012
gap = .012
pre = float(sys.argv[5]) / 1000 if len(sys.argv) > 5 else 0
for i in range(n):
    text = f"{label}{i:02d}z".encode()
    for prim in (False, True):
        if method == 'wl':
            cmd = ['wl-copy'] + (['--primary'] if prim else []) + ['--type', 'text/plain;charset=utf-8']
        else:
            cmd = ['xclip', '-selection', 'primary' if prim else 'clipboard', '-in']
        subprocess.run(cmd, input=text, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    print(round(time.monotonic(), 3), 'keys', i, flush=True)
    time.sleep(pre); key(50, 1); time.sleep(gap); key(118, 1); time.sleep(gap); key(118, 0); time.sleep(hold); key(50, 0)
    time.sleep(.45)
