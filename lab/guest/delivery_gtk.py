"""delivery_gtk.py LOG [textview|entry|password|grab|button] [TITLE]: a GTK 3 window with one text widget that logs every
insertion with its time, and keeps the widget's whole text in LOG.txt. A toolkit target (Shift+Insert pastes
CLIPBOARD) whose process the lab can stop and continue. grab is a text view that takes the X server's keyboard for
itself while its window is active, as a remote desktop viewer does; button has nothing that takes text.
While LOG.busy says "MS EVERY", the program itself is busy for MS of every EVERY milliseconds, between its own events, as
an app with much to do is."""
import json, os, sys, time, gi
gi.require_version("Gdk", "3.0"); gi.require_version("Gtk", "3.0")   # both: GTK 4's Gdk is there too on newer systems
from gi.repository import Gdk, Gtk, GLib

path = sys.argv[1]; kind = sys.argv[2] if len(sys.argv) > 2 else "textview"; title = sys.argv[3] if len(sys.argv) > 3 else "lab gtk"
log = open(path, "a", buffering=1)
def note(**k): log.write(json.dumps({"t": time.monotonic(), **k}) + "\n")
def whole(text):
    with open(path + ".txt.tmp", "w") as f: f.write(text)
    os.replace(path + ".txt.tmp", path + ".txt")

win = Gtk.Window(title=title); win.set_default_size(560, 380); win.maximize()   # so a click in the middle of the screen is in it
if kind in ("textview", "grab"):
    view = Gtk.TextView(); view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR); buf = view.get_buffer()
    def inserted(b, where, text, length): note(b=text, at=where.get_offset())
    def changed(b): whole(b.get_text(b.get_start_iter(), b.get_end_iter(), True))
    buf.connect("insert-text", inserted); buf.connect("changed", changed)
    scroll = Gtk.ScrolledWindow(); scroll.add(view); win.add(scroll); widget = view
elif kind == "button":
    widget = Gtk.Button(label="Nothing here takes text"); widget.connect("clicked", lambda b: note(clicked=True)); win.add(widget)
else:
    entry = Gtk.Entry(); entry.set_visibility(kind != "password")
    def inserted(e, text, length, position): note(b=text)
    def changed(e): whole(e.get_text())
    entry.connect("insert-text", inserted); entry.connect("changed", changed); win.add(entry); widget = entry
win.connect("destroy", Gtk.main_quit)
copies = [0]
def key(w, event):
    """Ctrl+C copies something of this app's own, [MINE0], [MINE1] ..., as a link or a table cell is copied."""
    if event.keyval in (Gdk.KEY_c, Gdk.KEY_C) and event.state & Gdk.ModifierType.CONTROL_MASK:
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(f"[MINE{copies[0]}]", -1); note(copied=copies[0]); copies[0] += 1; return True
    return False
win.connect("key-press-event", key)
def grab():
    """Takes the keyboard as GTK gives it to a menu; tried again while the window manager has it. Keys still reach the text view."""
    seat = Gdk.Display.get_default().get_default_seat(); got = seat.grab(win.get_window(), Gdk.SeatCapabilities.KEYBOARD, True, None, None, None)
    note(grab=str(got)); return got != Gdk.GrabStatus.SUCCESS
def focus(*a):
    note(focus=win.is_active())
    if kind == "grab" and win.is_active() and not grabbed: grabbed.append(1); GLib.timeout_add(200, grab)
grabbed = []
win.connect("notify::is-active", focus)
win.show_all(); widget.grab_focus(); whole("")
GLib.idle_add(lambda: note(ready=os.getpid(), b="") and False)
due = [0.0]
def busy():
    try: ms, every = map(int, open(path + ".busy").read().split())
    except (OSError, ValueError): return True
    if time.monotonic() >= due[0]: note(busy=ms); time.sleep(ms / 1000); due[0] = time.monotonic() + (every - ms) / 1000
    return True
GLib.timeout_add(20, busy)
Gtk.main()
