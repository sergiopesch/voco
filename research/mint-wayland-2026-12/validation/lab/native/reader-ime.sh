#!/bin/bash
# reader-ime.sh: pastes with VOCO's own IBus engine as a slow input method, alone and beside a program that
# reads PRIMARY ten times a second, or once.
cd "$(dirname "$0")"; vm="python3 vm.py"
rd() { $vm root "systemctl stop reader 2>/dev/null; systemctl reset-failed reader 2>/dev/null; [ $1 = 0 ] || systemd-run -q --unit=reader --uid=mint --setenv=DISPLAY=:0 --setenv=XAUTHORITY=\$(ls /run/user/1000/.muffin-Xwaylandauth* | head -1) /bin/sh -c 'while :; do timeout 1 xclip -o -selection primary > /dev/null && echo read; sleep $1; done'"; }
for d in 45 150; do
  $vm user "echo $d > /lab/delay; ibus engine voco; ibus engine"
  rd 0; ./trial.sh ibus$d-new voco-new 15 1000
  for s in .1 1; do rd $s; ./trial.sh ibus$d-reader$s-new voco-new 15 1000; done
done
rd 0; echo DONE
