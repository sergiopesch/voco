"""Private lab only. Logs events and content in its own synthetic test window."""

import os
import sys
import time
import tty

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

mode = sys.argv[1]


def event(*a):
    print(round(time.monotonic(), 3), *a, flush=True)


win = Gtk.Window(title="VOCO fixture " + mode)
win.set_default_size(690, 265)
if mode == "vte":
    gi.require_version("Vte", "2.91")
    from gi.repository import Vte

    item = Vte.Terminal()
    pty = Vte.Pty.new_sync(Vte.PtyFlags.DEFAULT)
    item.set_pty(pty)
    import ctypes

    c = ctypes.CDLL(None)
    c.ptsname.restype = ctypes.c_char_p
    fd = os.open(c.ptsname(pty.get_fd()), os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
    tty.setraw(fd)

    def read(fd, flags):
        try:
            b = os.read(fd, 4096)
            if b:
                event("pty", b.hex(), repr(b))
        except BlockingIOError:
            pass
        return True

    GLib.io_add_watch(fd, GLib.IO_IN, read)
else:
    item = Gtk.Entry()
    item.connect("changed", lambda x: event("field", repr(x.get_text())))
for ev in ["key-press-event", "key-release-event"]:
    win.connect(
        ev,
        lambda w, k, ev=ev: event(
            ev, k.hardware_keycode, Gdk.keyval_name(k.keyval), int(k.state)
        ),
    )
for ev in ["focus-in-event", "focus-out-event"]:
    win.connect(ev, lambda *_, ev=ev: event(ev))
win.add(item)
win.connect("destroy", Gtk.main_quit)
win.show_all()
item.grab_focus()
event("connected", Gdk.Display.get_default().get_name(), mode)
Gtk.main()
