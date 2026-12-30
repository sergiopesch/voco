#!/bin/bash
# review.sh: the third round's rows with Cinnamon's own IBus: new lets Shift up at any read of PRIMARY,
# final holds Shift 60 ms at least.
cd "$(dirname "$0")"; vm="python3 vm.py"; S=org.cinnamon.desktop.input-sources
$vm root 'cp /share/voco-final /lab/'
rd() { $vm root "systemctl stop reader 2>/dev/null; systemctl reset-failed reader 2>/dev/null; [ $1 = 0 ] || systemd-run -q --unit=reader --uid=mint --setenv=DISPLAY=:0 --setenv=XAUTHORITY=\$(ls /run/user/1000/.muffin-Xwaylandauth* | head -1) /bin/sh -c 'while :; do timeout 1 xclip -o -selection primary > /dev/null && echo read; sleep $1; done'"; }
ime() { $vm user "echo $1 > /lab/delay; ibus engine voco; ibus engine"; }
ime 45; rd .1; ./trial.sh ibus45-reader.1-final voco-final 15 1000; rd 1; ./trial.sh ibus45-reader1-final voco-final 15 1000
ime 150; rd .1; ./trial.sh ibus150-reader.1-final voco-final 15 1000; rd 0; ./trial.sh ibus150-final voco-final 15 1000
ime 0; for b in new final; do ./chords.sh chord0-super-$b voco-$b '<Super>t' meta_l+t; ./chords.sh chord0-alt-$b voco-$b '<Alt>t' alt+t; done
$vm user "gsettings set $S sources \"[('xkb','us')]\"; sleep 3; ps -e | grep -E 'ibus-daemon|fcitx'"
./trial.sh ibus-us-final voco-final 25 700
$vm root "for i in \$(seq 8); do systemd-run -q --unit=busy\$i /bin/sh -c 'while :; do :; done'; done; sleep 30; uptime"
$vm user 'echo 30 > /tmp/warm'
for b in before final; do ./trial.sh ibus-busy-$b voco-$b 25 700; done
$vm root 'uptime; echo "busy processes: $(pgrep -fc "^/bin/sh -c while")"'
$vm user 'rm /tmp/warm'; $vm root "systemctl stop 'busy*'"; echo DONE
