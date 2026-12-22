#!/usr/bin/env bash
# Moves Settings' "Fix text in more apps" switch on and off through VOCO's own
# code, on a private session bus with a throwaway home, and reads the desktop's
# setting back. Needs at-spi2-core, dconf and gsettings; the argument is VOCO's
# library test binary, which cargo test --no-run names.
set -euo pipefail
binary=${1:?Give the library test binary}
run=$(mktemp -d)
trap 'rm -rf "$run"' EXIT
mkdir -m 700 "$run/runtime"
env -u DBUS_SESSION_BUS_ADDRESS HOME="$run" XDG_CONFIG_HOME="$run/config" XDG_CACHE_HOME="$run/cache" \
  XDG_RUNTIME_DIR="$run/runtime" VOCO_PRIVATE_SESSION=1 \
  dbus-run-session -- "$binary" --ignored --exact text_sharing::tests::the_desktops_own_setting_follows_the_switch
