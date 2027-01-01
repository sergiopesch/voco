"""Prints every change of the X server's modifier mask, with the time. Lock is 2, Control 4, Alt 8, Super 64."""
import ctypes as c, time
x = c.CDLL("libX11.so.6"); x.XOpenDisplay.restype = c.c_void_p
x.XDefaultRootWindow.argtypes = [c.c_void_p]; x.XDefaultRootWindow.restype = c.c_ulong
d = x.XOpenDisplay(None); root = x.XDefaultRootWindow(d); last = None
a, b, i, j, k, l, m = c.c_ulong(), c.c_ulong(), c.c_int(), c.c_int(), c.c_int(), c.c_int(), c.c_uint()
x.XQueryPointer.argtypes = [c.c_void_p, c.c_ulong] + [c.c_void_p] * 7
while True:
    x.XQueryPointer(d, root, *(c.byref(v) for v in (a, b, i, j, k, l, m)))
    if m.value != last: last = m.value; print(f"{time.monotonic():.3f} {last:#x}", flush=True)
    time.sleep(.01)
