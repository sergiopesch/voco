#!/bin/bash
# Writes every call between the GNOME companion and VOCO, and every answer on the session bus, to /tmp/lab-bus.txt.
exec dbus-monitor --session "interface=com.sergiopesch.voco.Panel1" "type=method_return" "type=error" \
  "type=signal,interface=org.freedesktop.DBus,member=NameOwnerChanged,arg0=com.sergiopesch.voco.Panel" > /tmp/lab-bus.txt 2> /tmp/lab-bus.err
