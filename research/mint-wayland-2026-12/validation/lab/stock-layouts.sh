#!/bin/bash
# Compiles every keyboard layout, variant and option a system ships into OUT,
# one keymap a file, for VOCO's test of the Shift key each one pastes with:
#
#   stock-layouts.sh OUT [XKB_DIRECTORY]
#   VOCO_TEST_KEYMAPS=OUT cargo test --lib stock_layouts -- --ignored --nocapture
#
# Needs xkbcli (libxkbcommon-tools).
set -eu
out=$1 data=${2:-/usr/share/X11/xkb}
mkdir -p "$out"
export out data
one() {
  IFS=$'\t' read -r layout variant option <<< "${1//|/$'\t'}"
  [ "$variant" = - ] && variant=
  [ "$option" = - ] && option=
  name=$(tr -c 'A-Za-z0-9_.,+\n-' _ <<< "$layout+$variant+$option")
  xkbcli compile-keymap --include "$data" --model pc105 --layout "$layout" \
    --variant "$variant" ${option:+--options "$option"} > "$out/$name" 2> /dev/null ||
    { rm -f "$out/$name"; echo "doesn't compile: $1"; }
}
export -f one
list=$data/rules/evdev.lst
{
  # Each layout and variant alone, and as the second one after US.
  awk '/^! /{s=$2;next} NF&&s=="layout"&&$1!="custom"{print $1"|-|-"; print "us,"$1"|-|-"}
    NF&&s=="variant"{sub(":","",$2); print $2"|"$1"|-"; print "us,"$2"|,"$1"|-"}' "$list"
  # Each option, with US alone and with a second layout for it to switch to.
  awk '/^! /{s=$2;next} s=="option"&&$1!~/^custom:/&&$1~/:/{print "us|-|"$1; print "us,de|-|"$1}' "$list"
} | tr '\n' '\0' | xargs -0 -P "$(nproc)" -I{} bash -c 'one "$1"' _ {}
