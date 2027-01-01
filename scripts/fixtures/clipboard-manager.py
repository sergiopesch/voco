"""Reads each new copy once by itself, as Xfce's clipboard manager does."""
import gi
gi.require_version('Gdk', '3.0')
gi.require_version('Gtk', '3.0')
from gi.repository import Gdk, Gtk

clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
clipboard.connect('owner-change', lambda *_: clipboard.request_text(lambda *_: None))
Gtk.main()
