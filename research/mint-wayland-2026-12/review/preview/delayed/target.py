"""Delay VTE's primary request in a disposable test session. No shell or live desktop."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import time
import tty

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("Vte", "2.91")
from gi.repository import Gdk, GLib, Gtk, Vte

if not (os.getenv("DISPLAY") == ":0" and os.getenv("WAYLAND_DISPLAY") == "wayland-0"
        and Path("/dev/uinput").is_file() and not Path("/dev/input").exists()
        and Path("/h/muff68").is_file() and Path("/ev").is_dir()):
    raise SystemExit("Requires the private nested Muffin lab")

win = Gtk.Window(title="Private delayed terminal")
win.set_default_size(690, 265)
term = Vte.Terminal()
pty = Vte.Pty.new_sync(Vte.PtyFlags.DEFAULT)
term.set_pty(pty)
libc = ctypes.CDLL(None)
libc.ptsname.restype = ctypes.c_char_p
fd = os.open(libc.ptsname(pty.get_fd()), os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
tty.setraw(fd)
count = 0


def mark(kind, **data):
    print(json.dumps(dict(t=round(time.monotonic(), 4), event=kind, **data)), flush=True)


def receive(fd, flags):
    try:
        data = os.read(fd, 4096)
        if data:
            mark("pty", hex=data.hex())
    except BlockingIOError:
        pass
    return True


def observer(n):
    result = subprocess.run(["xclip", "-selection", "primary", "-o"],
                            timeout=1, check=True, capture_output=True)
    mark("observer", n=n, hex=result.stdout.hex())
    return False


def paste(n):
    mark("request", n=n)
    term.paste_primary()
    return False


def intercept(widget, event):
    global count
    if event.keyval != Gdk.KEY_Insert or not event.state & Gdk.ModifierType.SHIFT_MASK:
        return False
    count += 1
    extra = Path("/ev/compete").exists()
    mark("Insert", n=count, competitor=extra)
    if extra:
        GLib.timeout_add(5, observer, count)
    GLib.timeout_add(175, paste, count)
    return True


GLib.io_add_watch(fd, GLib.IO_IN, receive)
term.connect("key-press-event", intercept)
for event in ("focus-in-event", "focus-out-event"):
    win.connect(event, lambda *_, kind=event: mark(kind))
win.add(term)
win.show_all()
term.grab_focus()
mark("ready", display=Gdk.Display.get_default().get_name())
Gtk.main()
