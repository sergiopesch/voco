"""The one thing Mutter and Muffin do on X11 that VOCO must know of, on the
private X server: under their name, they read each new CLIPBOARD once by
themselves, here 30 ms after the copy, and keep nothing else. It manages no window.
Prints a line once it is ready.

Usage: python3 x11-window-manager.py NAME
"""
import ctypes as C
import sys

import gi
gi.require_version('Gdk', '3.0')
gi.require_version('Gtk', '3.0')
from gi.repository import Gdk, GLib, Gtk

x11 = C.CDLL('libX11.so.6')
x11.XOpenDisplay.restype = C.c_void_p
x11.XInternAtom.argtypes = [C.c_void_p, C.c_char_p, C.c_int]
x11.XInternAtom.restype = x11.XDefaultRootWindow.restype = x11.XCreateSimpleWindow.restype = C.c_ulong
x11.XDefaultRootWindow.argtypes = [C.c_void_p]
x11.XSync.argtypes = [C.c_void_p, C.c_int]
x11.XCreateSimpleWindow.argtypes = [C.c_void_p, C.c_ulong] + [C.c_int] * 2 + [C.c_uint] * 3 + [C.c_ulong] * 2
x11.XChangeProperty.argtypes = [C.c_void_p, C.c_ulong, C.c_ulong, C.c_ulong, C.c_int, C.c_int, C.c_void_p, C.c_int]
display = x11.XOpenDisplay(None)
root = x11.XDefaultRootWindow(display)
window = C.c_ulong(x11.XCreateSimpleWindow(display, root, -9, -9, 1, 1, 0, 0, 0))
atom = lambda name: x11.XInternAtom(display, name, False)
name = sys.argv[1].encode()
x11.XChangeProperty(display, window, atom(b'_NET_WM_NAME'), atom(b'UTF8_STRING'), 8, 0, name, len(name))
for owner in (root, window):  # As EWMH has it: the window names itself too.
    x11.XChangeProperty(display, owner, atom(b'_NET_SUPPORTING_WM_CHECK'), atom(b'WINDOW'), 32, 0, C.byref(window), 1)
x11.XSync(display, False)

clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
text = Gdk.Atom.intern('UTF8_STRING', False)


def read():
    clipboard.request_contents(text, lambda *_: None)
    return False


clipboard.connect('owner-change', lambda *_: GLib.timeout_add(30, read))
print('ready', flush=True)
Gtk.main()
