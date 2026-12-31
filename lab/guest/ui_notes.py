"""ui_notes.py FILE: runs until killed and writes one JSON line for each desktop notification any program asks for
(time, program, title, body), by watching the session bus as dbus-monitor does. The ui_* scenarios read FILE."""
import json, sys, time, gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

log = open(sys.argv[1], "a", buffering=1)
address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
bus = Gio.DBusConnection.new_for_address_sync(address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)


def seen(connection, message, incoming, *_):
    # The answer to this program's own request passes; a call it overhears is never answered.
    if not incoming or message.get_message_type() != Gio.DBusMessageType.METHOD_CALL: return message
    try:
        if message.get_member() == "Notify" and message.get_interface() == "org.freedesktop.Notifications":
            body = message.get_body().unpack()
            log.write(json.dumps({"t": time.time(), "app": body[0], "title": body[3], "body": body[4], "replaces": body[1], "sender": message.get_sender()}) + "\n")
    except Exception as e: log.write(json.dumps({"t": time.time(), "error": repr(e)}) + "\n")
    return None   # a monitor keeps nothing for itself


bus.add_filter(seen)
bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus.Monitoring", "BecomeMonitor",
    GLib.Variant("(asu)", (["type='method_call',interface='org.freedesktop.Notifications',member='Notify'"], 0)), None, Gio.DBusCallFlags.NONE, -1, None)
log.write(json.dumps({"t": time.time(), "watching": True}) + "\n")
GLib.MainLoop().run()
