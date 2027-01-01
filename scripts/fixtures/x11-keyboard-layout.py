#!/usr/bin/python3
"""Give a private X11 test session another keyboard layout, switch between its layouts, or press keys.

    x11-keyboard-layout.py set LAYOUTS [VARIANTS [OPTION]]   as setxkbmap takes them, e.g. "us,us" ",dvorak"
    x11-keyboard-layout.py use INDEX                the layout in use, counted from 0
    x11-keyboard-layout.py press KEYCODE...         the keys by number, down in order and up in reverse
    x11-keyboard-layout.py free KEYCODE MODIFIERS   the children of the root on which no client has that grab
    x11-keyboard-layout.py hold KEYCODE MODIFIERS   grab that chord, as a desktop's own shortcut does, until stdin ends

The keymap is compiled here and sent whole, as a desktop's settings daemon sends
it: a private X server can't write the keymap it would compile itself. The keys
go out as they are, in the layout in use: xdotool switches to the first layout
around every key it sends.
"""
import ctypes as C
import os
import subprocess
import sys
import time

USE_CORE_KEYBOARD = 0x100


def without_grab(x11, display, keycode, modifiers):
    # The X server gives a key on a window to one client, so a grab it accepts
    # from here is one nobody has. A window that closes meanwhile isn't counted.
    refused = []
    handler = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(lambda _display, _error: refused.append(True) or 0)
    x11.XSetErrorHandler(handler)
    x11.XQueryTree.argtypes = [C.c_void_p, C.c_ulong] + [C.c_void_p] * 4
    x11.XGrabKey.argtypes = [C.c_void_p, C.c_int, C.c_uint, C.c_ulong, C.c_int, C.c_int, C.c_int]
    root, parent, children, count = C.c_ulong(), C.c_ulong(), C.POINTER(C.c_ulong)(), C.c_uint()
    x11.XQueryTree(display, x11.XDefaultRootWindow(display), C.byref(root), C.byref(parent),
                   C.byref(children), C.byref(count))
    free = []
    for window in children[:count.value]:
        refused.clear()
        x11.XGrabKey(display, keycode, modifiers, window, False, 1, 1)
        x11.XSync(display, False)
        if not refused:
            free.append(window)
    # Leaving gives back whatever was granted.
    return free


def main(action, *values):
    if action == "set":
        layouts, variants, option = [*values, "", ""][:3]
        described = subprocess.run(["setxkbmap", "-print", "-layout", layouts, "-variant", variants, "-option", option],
                                   capture_output=True, text=True, check=True).stdout
        subprocess.run(["xkbcomp", "-w", "0", "-", os.environ["DISPLAY"]], input=described, text=True, check=True)
        return
    if action not in ("use", "press", "free", "hold"):
        raise SystemExit(__doc__)
    x11 = C.CDLL("libX11.so.6")
    x11.XOpenDisplay.argtypes = [C.c_char_p]
    x11.XOpenDisplay.restype = C.c_void_p
    x11.XkbLockGroup.argtypes = [C.c_void_p, C.c_uint, C.c_uint]
    x11.XSync.argtypes = [C.c_void_p, C.c_int]
    x11.XCloseDisplay.argtypes = [C.c_void_p]
    x11.XDefaultRootWindow.argtypes = [C.c_void_p]
    x11.XDefaultRootWindow.restype = C.c_ulong
    display = x11.XOpenDisplay(os.environ["DISPLAY"].encode())
    if not display:
        raise RuntimeError("The private X11 display is unavailable")
    try:
        if action == "use":
            if not x11.XkbLockGroup(display, USE_CORE_KEYBOARD, int(values[0])):
                raise RuntimeError("The X server refused to switch layouts")
            x11.XSync(display, False)
            return
        if action == "free":
            print(*(hex(window) for window in without_grab(x11, display, *map(int, values))))
            return
        if action == "hold":
            x11.XGrabKey.argtypes = [C.c_void_p, C.c_int, C.c_uint, C.c_ulong, C.c_int, C.c_int, C.c_int]
            x11.XGrabKey(display, int(values[0]), int(values[1]), x11.XDefaultRootWindow(display), False, 1, 1)
            x11.XSync(display, False)
            print("held", flush=True)
            sys.stdin.read()
            return
        xtest = C.CDLL("libXtst.so.6")
        xtest.XTestFakeKeyEvent.argtypes = [C.c_void_p, C.c_uint, C.c_int, C.c_ulong]
        keys = [int(value) for value in values]
        for keycode, down in [(key, True) for key in keys] + [(key, False) for key in reversed(keys)]:
            if not xtest.XTestFakeKeyEvent(display, keycode, down, 0):
                raise RuntimeError("The X server refused key %d" % keycode)
            x11.XSync(display, False)
            time.sleep(.02)
    finally:
        x11.XCloseDisplay(display)


if __name__ == "__main__":
    main(*sys.argv[1:])
