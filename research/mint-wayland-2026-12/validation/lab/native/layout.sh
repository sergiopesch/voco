#!/bin/bash
# layout.sh 'SYMBOLS': as root, adds SYMBOLS to the US layout of this disposable computer; nothing restores it.
f=/usr/share/X11/xkb/symbols/us; [ -f /lab/us.orig ] || cp $f /lab/us.orig
awk -v add="$1" '{print} /^xkb_symbols "basic"/ && !done {print add; done=1}' /lab/us.orig > $f
xkbcli compile-keymap --layout us | grep -A3 -E 'key <(LFSH|RTSH)>' | head -8
