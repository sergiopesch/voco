#!/usr/bin/python3
"""TEST ONLY: a minimal org.freedesktop.RealtimeKit1 on a private system bus.

  fake-realtimekit.py BUS_ADDRESS READY_FILE REQUESTS_FILE

It grants every request for a high priority, without giving one, and adds it to
REQUESTS_FILE as one line of JSON: the process, the thread and the nice level.
READY_FILE is written once it owns the name.
"""
import json
from pathlib import Path
import sys

from gi.repository import Gio, GLib

address, ready, requests = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
NAME = 'org.freedesktop.RealtimeKit1'
NODE = Gio.DBusNodeInfo.new_for_xml('''<node>
  <interface name="org.freedesktop.RealtimeKit1">
    <method name="MakeThreadHighPriorityWithPID">
      <arg name="process" type="t" direction="in"/>
      <arg name="thread" type="t" direction="in"/>
      <arg name="priority" type="i" direction="in"/>
    </method>
  </interface>
</node>''')


def call(connection, sender, path, interface, method, parameters, invocation):
    with requests.open('a') as lines:
        lines.write(json.dumps(parameters.unpack()) + '\n')
    invocation.return_value(None)


bus = Gio.DBusConnection.new_for_address_sync(
    address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
bus.register_object('/org/freedesktop/RealtimeKit1', NODE.interfaces[0], call, None, None)
Gio.bus_own_name_on_connection(bus, NAME, Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
                               lambda *_: ready.write_text('ready\n'), lambda *_: sys.exit('Could not own ' + NAME))
GLib.MainLoop().run()
