#!/bin/bash
rm -rf /tmp/rt /tmp/home
Xvfb :77 -screen 0 1280x900x24 >/lab/xvfb.log 2>&1 &
sleep 1
dbus-run-session -- /lab/session.sh
