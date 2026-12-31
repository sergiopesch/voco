#!/bin/bash
# layouts.sh: old and new pastes in layouts whose Shift keys do something else.
cd "$(dirname "$0")"; vm="python3 vm.py"
S=org.cinnamon.desktop.input-sources
sources() { $vm user "gsettings set $S sources \"[('xkb','de')]\"; gsettings set $S xkb-options '[]'; sleep 1; gsettings set $S sources \"$1\"; gsettings set $S xkb-options \"$2\"; sleep 2"; }
row() { for b in ${BINS:-before held}; do ./trial.sh layout-$1-$b voco-$b ${N:-14} 700; done; }
$vm root "bash /share/layout.sh ''"; sources "[('xkb','us'),('xkb','de')]" "['grp:lshift_toggle']"; row option-lshift
$vm root "bash /share/layout.sh 'key <LFSH> { [ t, T ] };'"; sources "[('xkb','us')]" "[]"; row left-t
C='key <RTSH> { type="ONE_LEVEL", symbols[Group1]=[ Shift_R ], actions[Group1]=[ SetMods(modifiers=Control) ] };'
$vm root "bash /share/layout.sh 'key <LFSH> { [ t, T ] }; $C'"; sources "[('xkb','us')]" "[]"; row left-t-right-control
$vm root "bash /share/layout.sh '$C'"; sources "[('xkb','us')]" "[]"; row right-control
$vm root "bash /share/layout.sh ''"; sources "[('xkb','us')]" "[]"; row stock
