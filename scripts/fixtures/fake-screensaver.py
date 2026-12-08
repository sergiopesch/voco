#!/usr/bin/python3
"""TEST ONLY: a minimal org.xfce.ScreenSaver on the session bus.

  fake-screensaver.py READY_FILE [--active]

It owns the name xfce4-screensaver owns, answers GetActive and writes READY_FILE
once it owns the name. With --active it starts active, so a program that was
already running sees that only by asking when the name appears. SIGUSR1 makes
it active and SIGUSR2 not: each emits ActiveChanged, as xfce4-screensaver does
when it covers the screen and when it is dismissed. It answers only what VOCO
asks.
"""
from pathlib import Path
import signal
import sys

from gi.repository import Gio, GLib

ready = Path(sys.argv[1])
NAME = 'org.xfce.ScreenSaver'
PATH = '/org/xfce/ScreenSaver'
NODE = Gio.DBusNodeInfo.new_for_xml('''<node>
  <interface name="org.xfce.ScreenSaver">
    <method name="GetActive"><arg type="b" direction="out"/></method>
    <signal name="ActiveChanged"><arg type="b"/></signal>
  </interface>
</node>''')
state = {'active': sys.argv[2:] == ['--active']}


def call(connection, sender, path, interface, method, parameters, invocation):
    invocation.return_value(GLib.Variant('(b)', (state['active'],)))


bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
bus.register_object(PATH, NODE.interfaces[0], call, None, None)


def set_active(active):
    state['active'] = active
    bus.emit_signal(None, PATH, NAME, 'ActiveChanged', GLib.Variant('(b)', (active,)))
    return GLib.SOURCE_CONTINUE


loop = GLib.MainLoop()
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, set_active, True)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, set_active, False)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: loop.quit() or GLib.SOURCE_REMOVE)
Gio.bus_own_name_on_connection(bus, NAME, Gio.BusNameOwnerFlags.NONE,
                               lambda *_: ready.write_text('ready\n'), lambda *_: loop.quit())
loop.run()
