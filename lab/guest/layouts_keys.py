"""Paste gestures of the lab's own, with other timings and keys than VOCO's, to see which of them a desktop takes:
layouts_keys.py x11|uinput JSON. The JSON: n words, shifts ("L", "R" or "LR" in turn), gap (Shift to Insert), hold
(Insert), after (Insert's release to Shift's), pause (to the next paste), all in ms; tap true lets Shift go before
Insert, as a Sticky Keys user types. Each paste carries a word of its own, w0 w1 ..., copied as VOCO copies: xclip, or
wl-copy with "copy": "wl". On X11 the keys go through XTEST, on Wayland through a keyboard on /dev/uinput, as VOCO's do."""
import ctypes, fcntl, json, os, struct, subprocess, sys, time

how, P = sys.argv[1], {"n": 10, "shifts": "L", "gap": 12, "hold": 12, "after": 12, "pause": 150, "tap": False, "copy": "xclip", **json.loads(sys.argv[2])}
if how == "x11":
    X, T = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6"); X.XOpenDisplay.restype = ctypes.c_void_p
    X.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]; T.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
    d = X.XOpenDisplay(None); CODE = {"L": 50, "R": 62, "I": 118}   # Linux X servers: the kernel's code plus 8
    def key(k, down): T.XTestFakeKeyEvent(d, CODE[k], down, 0); X.XSync(d, 0)
else:
    fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK); CODE = {"L": 42, "R": 54, "I": 110}
    fcntl.ioctl(fd, 0x40045564, 1)   # UI_SET_EVBIT, EV_KEY
    for c in CODE.values(): fcntl.ioctl(fd, 0x40045565, c)   # UI_SET_KEYBIT
    fcntl.ioctl(fd, 0x405C5503, struct.pack("HHHH80sI", 3, 0x1234, 0x5678, 1, b"lab paste keyboard", 0))   # UI_DEV_SETUP
    fcntl.ioctl(fd, 0x5501); time.sleep(1.5)   # UI_DEV_CREATE
    def key(k, down): os.write(fd, struct.pack("llHHi", 0, 0, 1, CODE[k], down) + struct.pack("llHHi", 0, 0, 0, 0, 0))


def copy(text):
    for primary in (False, True):
        cmd = ["wl-copy"] + ["--primary"] * primary if P["copy"] == "wl" else ["xclip", "-selection", "primary" if primary else "clipboard", "-i"]
        subprocess.run(cmd, input=text.encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ms(name): time.sleep(P[name] / 1000)
for i in range(P["n"]):
    s = P["shifts"][i % len(P["shifts"])]; copy(f"w{i} "); time.sleep(.06); key(s, 1); ms("gap")
    if P["tap"]: key(s, 0); ms("gap"); key("I", 1); ms("hold"); key("I", 0)
    else: key("I", 1); ms("hold"); key("I", 0); ms("after"); key(s, 0)
    ms("pause")
time.sleep(.6)
