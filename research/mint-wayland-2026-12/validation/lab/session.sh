#!/bin/bash
export XDG_RUNTIME_DIR=/tmp/rt HOME=/tmp/home XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=X-Cinnamon LIBGL_ALWAYS_SOFTWARE=1 GSETTINGS_BACKEND=keyfile NO_AT_BRIDGE=1 LANG=C.UTF-8 DISPLAY=:77
mkdir -p $XDG_RUNTIME_DIR $HOME; chmod 700 $XDG_RUNTIME_DIR
dbus-daemon --session --address=unix:path=/tmp/rt/sys --fork
export DBUS_SYSTEM_BUS_ADDRESS=unix:path=/tmp/rt/sys
gsettings set org.cinnamon.desktop.input-sources sources "${SOURCES:-[('xkb','us')]}"
gsettings set org.cinnamon.desktop.input-sources xkb-options "${XKBOPT:-[]}"
[ -n "$PERWIN" ] && gsettings set org.cinnamon.desktop.input-sources per-window true
env | grep -E 'DBUS|XDG_R|HOME=' | sed 's/^/export /; s/=\(.*\)/="\1"/' > /lab/env.sh
echo 'export GSETTINGS_BACKEND=keyfile LANG=C.UTF-8 XDG_CURRENT_DESKTOP=X-Cinnamon' >> /lab/env.sh
exec ${WM:-cinnamon --wayland --nested --sm-disable} > /lab/cinnamon.log 2>&1
