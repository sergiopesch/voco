"""chord.py KEYSYMCODES : press chord, run one paste while the last key is still down, release. mods released first or kept."""
import subprocess,sys,time
from Xlib import X,display
from Xlib.ext import xtest
d=display.Display(':77')
def k(c,v): xtest.fake_input(d,X.KeyPress if v else X.KeyRelease,c); d.sync(); time.sleep(.012)
mods=[int(x) for x in sys.argv[1].split(',') if x]; key=int(sys.argv[2]); when=sys.argv[3]; label=sys.argv[4]; n=int(sys.argv[5])
def paste(t):
    for p in ([],['--primary']): subprocess.run(['wl-copy',*p,'--type','text/plain;charset=utf-8'],input=t.encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(.15); k(50,1);k(118,1);k(118,0);k(50,0); time.sleep(.3)
for i in range(n):
    for m in mods: k(m,1)
    k(key,1); time.sleep(.05)
    if when=='held':      # modifiers up, key still down over the paste
        for m in mods: k(m,0)
        paste(f'{label}{i}z'); k(key,0)
    elif when=='after':
        k(key,0)
        for m in mods: k(m,0)
        time.sleep(.1); paste(f'{label}{i}z')
    elif when=='modslast':
        k(key,0); paste(f'{label}{i}z')
        for m in mods: k(m,0)
    time.sleep(.2)
