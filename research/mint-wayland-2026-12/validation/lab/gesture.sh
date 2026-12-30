#!/bin/bash
# rust2.sh LABEL DESKTOP N : VOCO's gesture and Shift choice, against the private Cinnamon
L=$(wc -l < $ROOT/lab/vte.log); K=
for i in $(seq 1 $3); do
 printf "$1$(printf %02d $i)z" > /tmp/lab/txt
 for p in "" --primary; do chroot $ROOT /lab/run.sh wl-copy $p --type 'text/plain;charset=utf-8' < /tmp/lab/txt >/dev/null 2>&1; done; sleep .15
 K="$K $(XDG_CURRENT_DESKTOP=$2 XDG_RUNTIME_DIR=$ROOT/tmp/rt WAYLAND_DISPLAY=wayland-0 $BIN lab_paste --ignored --nocapture 2>&1 | grep -oE 'KEY_[A-Z]+')"; sleep .3
done
tail -n +$((L+1)) $ROOT/lab/vte.log > /tmp/lab/$1.txt
echo "$1 $2 keys:$(echo $K | tr ' ' '\n' | sort | uniq -c | tr '\n' ' ') pasted=$(grep -ohE "$1[0-9]{2}z" /tmp/lab/$1.txt | sort -u | wc -l)/$3 bytes: $(grep ' pty ' /tmp/lab/$1.txt | sed 's/.* pty [0-9a-f]* //' | tr '\n' ' ' | head -c 220)"
