"""delivery_gtk.py LOG [textview|entry|password] [TITLE]: a GTK 3 window with one text widget that logs every
insertion with its time, and keeps the widget's whole text in LOG.txt. A toolkit target (Shift+Insert pastes
CLIPBOARD) whose process the lab can stop and continue."""
import json, os, sys, time, gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

path = sys.argv[1]; kind = sys.argv[2] if len(sys.argv) > 2 else "textview"; title = sys.argv[3] if len(sys.argv) > 3 else "lab gtk"
log = open(path, "a", buffering=1)
def note(**k): log.write(json.dumps({"t": time.monotonic(), **k}) + "\n")
def whole(text):
    with open(path + ".txt.tmp", "w") as f: f.write(text)
    os.replace(path + ".txt.tmp", path + ".txt")

win = Gtk.Window(title=title); win.set_default_size(560, 380)
if kind == "textview":
    view = Gtk.TextView(); view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR); buf = view.get_buffer()
    def inserted(b, where, text, length): note(b=text, at=where.get_offset())
    def changed(b): whole(b.get_text(b.get_start_iter(), b.get_end_iter(), True))
    buf.connect("insert-text", inserted); buf.connect("changed", changed)
    scroll = Gtk.ScrolledWindow(); scroll.add(view); win.add(scroll); widget = view
else:
    entry = Gtk.Entry(); entry.set_visibility(kind != "password")
    def inserted(e, text, length, position): note(b=text)
    def changed(e): whole(e.get_text())
    entry.connect("insert-text", inserted); entry.connect("changed", changed); win.add(entry); widget = entry
win.connect("destroy", Gtk.main_quit)
def focus(*a): note(focus=win.is_active())
win.connect("notify::is-active", focus)
win.show_all(); widget.grab_focus(); whole("")
GLib.idle_add(lambda: note(ready=os.getpid(), b="") and False)
Gtk.main()
