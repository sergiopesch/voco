#!/usr/bin/env bash
# Fixing by voice in the desktop this runs in: a whole login, with its login
# manager, logind, its own compositor and VOCO's own keys, on a machine that is
# thrown away afterwards. Hyprland has no other way: it draws only on a kernel
# display. It types into that login, so it asks for VOCO_THROWAWAY_LOGIN=1.
#
#     VOCO_THROWAWAY_LOGIN=1 VOCO_NATIVE_APP_BINARY=voco scripts/test-fix-login.sh
#
# On Hyprland and Sway it binds the keys with the compositor's own command; on
# Plasma it gives this VOCO a desktop entry; GNOME's companion must run already.
# test-fix-gnome.py says which fields VOCO_FIX_FIELDS can name.
set -euo pipefail
[[ ${VOCO_THROWAWAY_LOGIN:-} == 1 ]] || { echo 'This types into the login: set VOCO_THROWAWAY_LOGIN=1 on a machine to throw away' >&2; exit 1; }
[[ ${XDG_SESSION_TYPE:-} == wayland && -w /dev/uinput ]] || { echo 'This needs a Wayland login that may open /dev/uinput' >&2; exit 1; }
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fixture=$(mktemp -d -t voco-fix-login-XXXXXX)
trap 'rm -rf "$fixture"' EXIT
mkdir -p "$fixture"/{home,config/voco,cache,data,state,evidence,speech}
cp "${VOCO_NATIVE_APP_BINARY:?}" "$fixture/voco"
cp "$ROOT_DIR/scripts/fixtures/scripted-worker.py" "$fixture/speech/stream_worker.py"
: > "$fixture/speech/say.txt"
printf '{"onboardingCompleted":true,"hotkey":"Super+X","fixWithClipboard":%s}\n' "$([[ ${VOCO_FIX_CLIPBOARD:-1} == 0 ]] && echo false || echo true)" \
  > "$fixture/config/voco/config.json"
case ${XDG_CURRENT_DESKTOP:-} in
  *KDE*)
    mkdir -p "$HOME/.local/share/applications"
    sed "s|^Exec=.*|Exec=$fixture/voco|" "$ROOT_DIR/packaging/tauri/VOCO.desktop" > "$HOME/.local/share/applications/VOCO.desktop"
    kbuildsycoca6 > "$fixture/evidence/sycoca.log" 2>&1
    ;;
  *Hyprland*)
    for shift in '' ' SHIFT'; do
      hyprctl keyword bind "SUPER$shift,X,exec,$fixture/voco --toggle"
      hyprctl keyword bind "SUPER$shift,Z,exec,$fixture/voco --fix"
    done > "$fixture/evidence/binds.log"
    ;;
  *sway*)
    for shift in '' Shift+; do
      swaymsg "bindsym Mod4+${shift}x exec $fixture/voco --toggle, bindsym Mod4+${shift}z exec $fixture/voco --fix"
    done > "$fixture/evidence/binds.log"
    ;;
esac
# The suite's own PulseAudio, with its virtual microphone, takes the login's place for sound.
systemctl --user stop pipewire-pulse.socket pipewire-pulse.service 2> /dev/null || true
status=0
HOME="$fixture/home" XDG_CONFIG_HOME="$fixture/config" XDG_CACHE_HOME="$fixture/cache" XDG_DATA_HOME="$fixture/data" \
  XDG_STATE_HOME="$fixture/state" VOCO_STREAM_WORKER="$fixture/speech/stream_worker.py" VOCO_FIX_RECOGNIZER=scripted \
  VOCO_DELIVERY_PLATFORM=login PYTHONDONTWRITEBYTECODE=1 \
  /usr/bin/python3 "$ROOT_DIR/scripts/test-fix-gnome.py" "$fixture" || status=$?
if [[ -n ${VOCO_DELIVERY_EVIDENCE_DIR:-} ]]; then mkdir -p "$VOCO_DELIVERY_EVIDENCE_DIR"; cp -a "$fixture/evidence/." "$VOCO_DELIVERY_EVIDENCE_DIR/"; fi
exit "$status"
