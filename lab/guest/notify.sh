#!/bin/sh
# Keeps every desktop notification, so a test can read back what VOCO told the person.
exec dbus-monitor --session "type='method_call',interface='org.freedesktop.Notifications',member='Notify'" > /tmp/lab-notify.log 2>&1
