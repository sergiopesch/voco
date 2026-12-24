#!/usr/bin/env bash
# Private desktop for the delivery suites. VOCO_DELIVERY_SUITE picks
# applications (default), browser, or fix, the whole of VOCO on gnome-wayland
# (test-fix-gnome.py), which needs VOCO_NATIVE_APP_BINARY. VOCO_DELIVERY_PLATFORM picks x11 (default),
# the bare private Xvfb, or gnome-wayland, a nested GNOME Shell with XWayland on
# that Xvfb. VOCO_FIXTURE_PASTE_BINARY, when set, is the voco library test
# executable that pastes through production desktop_paste: on x11 through
# VOCO's own connection to that Xvfb. On gnome-wayland
# VOCO_DELIVERY_KEYS picks its keyboard: uinput (default), VOCO's real virtual
# keyboard, which needs VOCO_UINPUT_BRIDGE=1 on a disposable machine
# (scripts/fixtures/uinput-bridge.py), or companion, the session's GNOME
# companion typing inside the Shell, from integrations/gnome.
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ ${1:-} != --inside && ${1:-} != --session ]]; then
  export VOCO_DELIVERY_PLATFORM=${VOCO_DELIVERY_PLATFORM:-x11}
  case $VOCO_DELIVERY_PLATFORM in
    x11|gnome-wayland) ;;
    sway|labwc|kwin) [[ ${VOCO_DELIVERY_SUITE:-} == fix ]] || { echo "$VOCO_DELIVERY_PLATFORM runs only the fix suite" >&2; exit 1; } ;;
    *) echo 'Unsupported delivery platform' >&2; exit 1 ;;
  esac
  fixture=$(mktemp -d -t voco-application-delivery-XXXXXX)
  trap 'rm -rf "$fixture"' EXIT
  mkdir -p "$fixture"/{home,runtime,config,cache,data,state,evidence}
  chmod 700 "$fixture/runtime"
  deps=${VOCO_NATIVE_DEPS:-/usr}
  browsers=${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}
  node_binary=$(command -v node || true)
  production_paste=()
  bridged=false
  keys=${VOCO_DELIVERY_KEYS:-uinput}
  suite=${VOCO_DELIVERY_SUITE:-applications}
  if [[ $suite == fix ]]; then
    [[ -n ${VOCO_NATIVE_APP_BINARY:-} ]] || { echo 'The fix suite needs VOCO_NATIVE_APP_BINARY' >&2; exit 1; }
    # On GNOME VOCO itself serves the panel bridge, and only the companion can
    # type; on Sway only the keyboard VOCO makes inside it (wayland_keyboard.rs).
    [[ $VOCO_DELIVERY_PLATFORM != gnome-wayland ]] || keys=companion
    production_paste=(--setenv VOCO_FIXTURE_PANEL 1 --dev-bind /dev/null /dev/uinput)
    cp --reflink=auto "$VOCO_NATIVE_APP_BINARY" "$fixture/voco"
    if [[ $VOCO_DELIVERY_PLATFORM == kwin || $VOCO_DELIVERY_PLATFORM == labwc ]]; then
      # VOCO's keys reach these from its uinput keyboard only; the shim carries them where the machine has none.
      cc -shared -fPIC -o "$fixture/uinput-shim.so" "$ROOT_DIR/scripts/fixtures/uinput-shim.c" -ldl -lX11 -lXtst 2> /dev/null \
        || cp "${VOCO_UINPUT_SHIM:?No C compiler here: name a built uinput-shim.so}" "$fixture/uinput-shim.so"
      # A copy, since the installed one has a file capability that the sandbox may not grant.
      [[ $VOCO_DELIVERY_PLATFORM != kwin ]] || cp "$(command -v kwin_wayland)" "$fixture/kwin_wayland"
    fi
    if [[ ${VOCO_FIX_RECOGNIZER:-model} == scripted ]]; then
      mkdir "$fixture/speech"
      cp "$ROOT_DIR/scripts/fixtures/scripted-worker.py" "$fixture/speech/stream_worker.py"
      : > "$fixture/speech/say.txt"
      production_paste+=(--setenv VOCO_STREAM_WORKER "$fixture/speech/stream_worker.py")
    else
      source "$ROOT_DIR/scripts/lib/test-speech-runtime.sh"
      voco_stage_test_speech "$fixture"
    fi
    mkdir -p "$fixture/config/voco"
    # Settings' "Fix text with the clipboard", off for a new user: VOCO_FIX_CLIPBOARD=0 leaves it so.
    [[ ${VOCO_FIX_CLIPBOARD:-1} == 0 ]] && with_clipboard=false || with_clipboard=true
    printf '{"onboardingCompleted":true,"hotkey":"Super+X","fixWithClipboard":%s}\n' "$with_clipboard" \
      > "$fixture/config/voco/config.json"
  fi
  case $keys in
    uinput) ;;
    companion) [[ -n ${VOCO_FIXTURE_PASTE_BINARY:-}${production_paste[*]:-} && $VOCO_DELIVERY_PLATFORM == gnome-wayland ]] \
      || { echo 'The companion types only production pastes on gnome-wayland' >&2; exit 1; } ;;
    *) echo 'Unsupported delivery keys' >&2; exit 1 ;;
  esac
  if [[ -n ${VOCO_FIXTURE_PASTE_BINARY:-} ]]; then
    production_paste=(--ro-bind "$(realpath "$VOCO_FIXTURE_PASTE_BINARY")" /tmp/voco-fixture-paste
      --setenv VOCO_FIXTURE_PASTE_BINARY /tmp/voco-fixture-paste)
    if [[ $keys == companion ]]; then
      # The paste test serves VOCO's panel bridge, and the session's companion
      # attaches and types. The paste check still opens /dev/uinput, so the null
      # device stands in for it: a paste that reached for VOCO's own keyboard
      # couldn't create it, and no bridge runs.
      production_paste+=(--setenv VOCO_FIXTURE_PANEL 1 --dev-bind /dev/null /dev/uinput)
    elif [[ $VOCO_DELIVERY_PLATFORM == gnome-wayland ]]; then
      # Production pastes on Wayland through VOCO's own uinput keyboard. The
      # namespace gets /dev/uinput, still no /dev/input, and shares its X socket
      # directory, so the bridge outside grabs each VOCO keyboard and replays its
      # keys on the private Xvfb. Like /tmp/.X11-unix, which mutter checks, the
      # directory is sticky and world-writable, inside the owner-only fixture.
      mkdir -m 1777 "$fixture/x11"
      production_paste+=(--dev-bind /dev/uinput /dev/uinput --bind "$fixture/x11" /tmp/.X11-unix)
      source "$ROOT_DIR/scripts/lib/uinput-bridge.sh"
      voco_start_uinput_bridge "$fixture/evidence/uinput-bridge.jsonl" --display "$fixture/x11/X0"
      bridged=true
    fi
  fi
  if [[ $VOCO_DELIVERY_PLATFORM == gnome-wayland ]]; then
    # GNOME 49 removed the nested backend. Later Shells run headless, and only the
    # fix suite knows how to press keys there: through Mutter's RemoteDesktop.
    shell_version=$(gnome-shell --version)
    shell_major=${shell_version##* }
    shell_major=${shell_major%%.*}
    [[ $shell_major =~ ^[0-9]+$ ]] || { echo "Unrecognised GNOME Shell version: $shell_version" >&2; exit 1; }
    if (( shell_major >= 49 )); then export VOCO_DELIVERY_SHELL_MODE=headless; fi
    [[ ${VOCO_DELIVERY_SHELL_MODE:=nested} == nested || $suite == fix ]] \
      || { echo "Only the fix suite runs on GNOME $shell_major" >&2; exit 1; }
    export VOCO_DELIVERY_SHELL_MODE
    probe="$fixture/data/gnome-shell/extensions/voco-private-probe@test.invalid"
    mkdir -p "$probe"
    cp "$ROOT_DIR/scripts/fixtures/gnome-private-probe/"* "$probe/"
    if [[ $keys == companion ]]; then
      cp -r "${VOCO_FIX_OLD_PANEL:-$ROOT_DIR/integrations/gnome/voco-panel@sergiopesch.com}" "$fixture/data/gnome-shell/extensions/"
    fi
  fi
  status=0
  source "$(dirname "${BASH_SOURCE[0]}")/lib/test-sandbox.sh"
  voco_bwrap "$fixture" --ro-bind "$deps" /tmp/native-deps "${production_paste[@]}" \
    --setenv PLAYWRIGHT_BROWSERS_PATH "$browsers" \
    --setenv VOCO_DELIVERY_NODE "$node_binary" \
    -- bash "${BASH_SOURCE[0]}" --inside "$fixture" || status=$?
  if $bridged && ! voco_stop_uinput_bridge; then
    echo 'The uinput bridge rejected or lost paste keys; see uinput-bridge.jsonl' >&2
    (( status )) || status=1
  fi
  if [[ -n ${VOCO_DELIVERY_EVIDENCE_DIR:-} ]]; then
    mkdir -p "$VOCO_DELIVERY_EVIDENCE_DIR"
    cp -a "$fixture/evidence/." "$VOCO_DELIVERY_EVIDENCE_DIR/"
  fi
  exit "$status"
fi
fixture=${2:?}
# The layout that the fix suite types in, as the person's keyboard settings name it: de, fr, 'us(dvorak)', ru or us,ru.
layout=${VOCO_FIX_LAYOUT:-us}
if [[ ${1:-} == --session ]]; then
  if [[ $VOCO_DELIVERY_PLATFORM == gnome-wayland ]]; then
    [[ ! -e /dev/input ]]
    if [[ -n ${VOCO_FIXTURE_PANEL:-} ]]; then [[ /dev/uinput -ef /dev/null ]]
    elif [[ -n ${VOCO_FIXTURE_PASTE_BINARY:-} ]]; then [[ -c /dev/uinput ]]; else [[ ! -e /dev/uinput ]]; fi
    log=$fixture/evidence/gnome-shell.log
    export LIBGL_ALWAYS_SOFTWARE=1 XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=ubuntu:GNOME
    export GNOME_SHELL_SESSION_MODE=user
    # The Shell's login manager needs a system bus; this private one has no services.
    export DBUS_SYSTEM_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/system-test-bus"
    dbus-daemon --session --nofork --address="$DBUS_SYSTEM_BUS_ADDRESS" > "$fixture/evidence/system-bus.log" 2>&1 &
    for _ in {1..100}; do [[ -S $XDG_RUNTIME_DIR/system-test-bus ]] && break; sleep .02; done
    [[ -S $XDG_RUNTIME_DIR/system-test-bus ]]
    (
      # The Shell reads these from the fixture's dconf; applications keep the memory backend.
      unset GSETTINGS_BACKEND
      extensions="'voco-private-probe@test.invalid'"
      [[ -z ${VOCO_FIXTURE_PANEL:-} ]] || extensions+=", 'voco-panel@sergiopesch.com'"
      gsettings set org.gnome.shell enabled-extensions "[$extensions]"
      gsettings set org.gnome.shell disable-user-extensions false
      gsettings set org.gnome.shell welcome-dialog-last-shown-version "'999'"
      gsettings set org.gnome.desktop.interface enable-animations false
      gsettings set org.gnome.desktop.session idle-delay 'uint32 0'
      gsettings set org.gnome.desktop.interface enable-hot-corners false
      sources=$(sed "s/(/+/g; s/)//g; s/,/'), ('xkb', '/g; s/.*/[('xkb', '&')]/" <<< "$layout")
      gsettings set org.gnome.desktop.input-sources sources "$sources"
      if [[ $VOCO_DELIVERY_SHELL_MODE == headless ]]; then
        NO_AT_BRIDGE=1 exec gnome-shell --headless --virtual-monitor 1280x900 --wayland --wayland-display=voco-delivery
      fi
      NO_AT_BRIDGE=1 exec gnome-shell --nested --wayland --wayland-display=voco-delivery --sm-disable
    ) > "$log" 2>&1 &
    shell=$!
    # until_ready ATTEMPTS COMMAND...: retry every 50 ms while the Shell runs.
    until_ready() {
      local attempt
      for ((attempt = 0; attempt < $1; attempt++)); do
        kill -0 "$shell" 2> /dev/null || break
        "${@:2}" > /dev/null 2>&1 && return
        sleep .05
      done
      echo "GNOME Shell was not ready: ${*:2}" >&2
      tail -n 40 "$log" >&2
      exit 1
    }
    xwayland_ready() {
      [[ $(<"$log") =~ Using\ public\ X11\ display\ (:[0-9]+) ]] || return
      xwayland=${BASH_REMATCH[1]}
      local files=("$XDG_RUNTIME_DIR"/.mutter-Xwaylandauth.*)
      [[ ${#files[@]} == 1 && -f ${files[0]} ]] && auth=${files[0]}
    }
    until_ready 600 test -S "$XDG_RUNTIME_DIR/voco-delivery"
    until_ready 600 xwayland_ready
    until_ready 900 dbus-send --session --print-reply --dest=org.gnome.Shell \
      /org/voco/PrivateShellProbe org.voco.PrivateShellProbe.GetWindows
    until_ready 900 grep -q 'GNOME Shell started' "$log"
    if [[ $VOCO_DELIVERY_SHELL_MODE == headless ]]; then
      gdbus call --session --dest org.gnome.Shell --object-path /org/voco/PrivateShellProbe \
        --method org.voco.PrivateShellProbe.HideOverview > /dev/null
      export VOCO_DELIVERY_KEYBOARD_DISPLAY=mutter
    else
    # The Shell opens its overview at startup. Escape on its stage window closes
    # it, and the stage keeps the Xvfb keyboard focus for every later key.
    stage=
    for window in $(xdotool search --pid "$shell"); do
      eval "$(xdotool getwindowgeometry --shell "$window")"
      (( WIDTH >= 600 && HEIGHT >= 400 )) && stage=$window
    done
    [[ -n $stage ]] || { echo 'The nested Shell window is unavailable' >&2; exit 1; }
    xdotool windowfocus --sync "$stage"
    overview() {
      gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell \
        --method org.freedesktop.DBus.Properties.Get org.gnome.Shell OverviewActive
    }
    for _ in {1..20}; do
      [[ $(overview) == '(<false>,)' ]] && break
      xdotool key Escape
      sleep .5
    done
    [[ $(overview) == '(<false>,)' ]] || { echo 'The Shell overview stayed open' >&2; exit 1; }
    fi
    export WAYLAND_DISPLAY=voco-delivery GDK_BACKEND=wayland DISPLAY=$xwayland XAUTHORITY=$auth
    dbus-update-activation-environment DISPLAY XAUTHORITY WAYLAND_DISPLAY GDK_BACKEND \
      XDG_SESSION_TYPE XDG_CURRENT_DESKTOP DBUS_SYSTEM_BUS_ADDRESS LIBGL_ALWAYS_SOFTWARE
  fi
  if [[ $VOCO_DELIVERY_PLATFORM == sway ]]; then
    [[ ! -e /dev/input && /dev/uinput -ef /dev/null ]]
    export XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=sway LIBGL_ALWAYS_SOFTWARE=1
    log=$fixture/evidence/sway.log
    # The person's own lines, as docs/install.md gives them, on VOCO's own keys.
    {
      printf 'xwayland disable\n'
      for shift in '' Shift+; do
        printf 'bindsym Mod4+%sx exec %s/voco --toggle\n' "$shift" "$fixture"
        printf 'bindsym Mod4+%sz exec %s/voco --fix\n' "$shift" "$fixture"
      done
    } > "$fixture/config/sway.conf"
    WLR_BACKENDS=x11 WLR_RENDERER=pixman WLR_NO_HARDWARE_CURSORS=1 \
      sway -c "$fixture/config/sway.conf" > "$log" 2>&1 &
    sway_ready() {
      SWAYSOCK=$(find "$XDG_RUNTIME_DIR" -maxdepth 1 -name 'sway-ipc.*.sock' | head -1)
      WAYLAND_DISPLAY=$(find "$XDG_RUNTIME_DIR" -maxdepth 1 -name 'wayland-*' ! -name '*.lock' -printf '%f\n' | head -1)
      [[ -n $SWAYSOCK && -n $WAYLAND_DISPLAY ]] && SWAYSOCK=$SWAYSOCK swaymsg -t get_version > /dev/null 2>&1
    }
    for _ in {1..200}; do sway_ready && break; sleep .05; done
    sway_ready || { cat "$log" >&2; echo 'Sway was not ready' >&2; exit 1; }
    # Its nameless window, the last on Xvfb, keeps the keyboard for every later key.
    for _ in {1..100}; do
      window=$(xdotool search --onlyvisible --name '.*' | tail -n +2 | tail -1)
      [[ -n $window ]] && break
      sleep .05
    done
    [[ -n $window ]] || { echo "Sway's window is unavailable" >&2; exit 1; }
    xdotool windowfocus --sync "$window"
    export SWAYSOCK WAYLAND_DISPLAY GDK_BACKEND=wayland
    unset DISPLAY
    dbus-update-activation-environment WAYLAND_DISPLAY GDK_BACKEND SWAYSOCK XDG_SESSION_TYPE XDG_CURRENT_DESKTOP
  fi
  if [[ $VOCO_DELIVERY_PLATFORM == labwc ]]; then
    export XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=labwc:wlroots LIBGL_ALWAYS_SOFTWARE=1
    log=$fixture/evidence/labwc.log
    mkdir -p "$fixture/config/labwc"
    {
      printf '<labwc_config><keyboard>'
      for shift in '' S-; do
        printf '<keybind key="W-%sx"><action name="Execute" command="%s/voco --toggle"/></keybind>' "$shift" "$fixture"
        printf '<keybind key="W-%sz"><action name="Execute" command="%s/voco --fix"/></keybind>' "$shift" "$fixture"
      done
      printf '</keyboard></labwc_config>\n'
    } > "$fixture/config/labwc/rc.xml"
    WLR_BACKENDS=x11 WLR_RENDERER=pixman WLR_NO_HARDWARE_CURSORS=1 labwc > "$log" 2>&1 &
    for _ in {1..200}; do
      WAYLAND_DISPLAY=$(find "$XDG_RUNTIME_DIR" -maxdepth 1 -name 'wayland-*' ! -name '*.lock' -printf '%f\n' | head -1)
      window=$(xdotool search --onlyvisible --name '.*' | tail -n +2 | tail -1 || true)
      [[ -n $WAYLAND_DISPLAY && -n $window ]] && break
      sleep .05
    done
    [[ -n $WAYLAND_DISPLAY && -n $window ]] || { cat "$log" >&2; echo 'labwc was not ready' >&2; exit 1; }
    xdotool windowfocus --sync "$window"
    export WAYLAND_DISPLAY GDK_BACKEND=wayland VOCO_UINPUT_DISPLAY=:0
    unset DISPLAY
    dbus-update-activation-environment WAYLAND_DISPLAY GDK_BACKEND XDG_SESSION_TYPE XDG_CURRENT_DESKTOP
  fi
  if [[ $VOCO_DELIVERY_PLATFORM == x11 && ${VOCO_DELIVERY_SUITE:-} == fix ]]; then
    [[ $layout == us ]] || setxkbmap "$(sed 's/(.*//' <<< "$layout")" "$(sed -n 's/.*(\(.*\))/\1/p' <<< "$layout")"
    if [[ -n ${VOCO_DELIVERY_WM:-} ]]; then
      # Xfce's window manager is xfwm4 and Cinnamon's muffin.
      case $VOCO_DELIVERY_WM in xfwm4) export XDG_CURRENT_DESKTOP=XFCE ;; muffin) export XDG_CURRENT_DESKTOP=X-Cinnamon ;; esac
      LIBGL_ALWAYS_SOFTWARE=1 "$VOCO_DELIVERY_WM" > "$fixture/evidence/wm.log" 2>&1 &
      for _ in {1..200}; do xprop -root _NET_SUPPORTING_WM_CHECK 2> /dev/null | grep -q 'window id' && break; sleep .05; done
      xprop -root _NET_SUPPORTING_WM_CHECK | grep -q 'window id' || { cat "$fixture/evidence/wm.log" >&2; echo "$VOCO_DELIVERY_WM was not ready" >&2; exit 1; }
    fi
  fi
  if [[ $VOCO_DELIVERY_PLATFORM == kwin ]]; then
    # KWin with the keys as Plasma has them, on the private Xvfb, whose keyboard it takes as its own.
    export XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=KDE LIBGL_ALWAYS_SOFTWARE=1
    printf '[Layout]\nLayoutList=%s\nVariantList=%s\nUse=true\n' "${layout%%(*}" "$(sed -n 's/.*(\(.*\))/\1/p' <<< "$layout")" > "$fixture/config/kxkbrc"
    # KWin names its windows only to a program whose installed entry asks for that.
    # Plasma's session names the menu that lists those entries; without one KDE's libraries know no app.
    [[ -e /etc/xdg/menus/applications.menu ]] || export XDG_MENU_PREFIX=plasma-
    mkdir -p "${XDG_DATA_HOME:?}/applications"
    sed "s|^Exec=.*|Exec=$fixture/voco|" "$ROOT_DIR/packaging/tauri/VOCO.desktop" > "$XDG_DATA_HOME/applications/VOCO.desktop"
    "$(command -v kbuildsycoca6 || echo kbuildsycoca5)" > "$fixture/evidence/sycoca.log" 2>&1
    log=$fixture/evidence/kwin.log
    "$fixture/kwin_wayland" --x11-display :0 --width 1200 --height 800 --socket voco-delivery --no-lockscreen --xwayland > "$log" 2>&1 &
    for _ in {1..200}; do [[ -S $XDG_RUNTIME_DIR/voco-delivery ]] && gdbus introspect --session --dest org.kde.kglobalaccel --object-path /kglobalaccel > /dev/null 2>&1 && break; sleep .05; done
    [[ -S $XDG_RUNTIME_DIR/voco-delivery ]] || { cat "$log" >&2; echo 'KWin was not ready' >&2; exit 1; }
    for _ in {1..100}; do
      window=$(xdotool search --onlyvisible --name '.*' | tail -n +2 | tail -1 || true)
      [[ -n $window ]] && break
      sleep .05
    done
    [[ -n $window ]] || { echo "KWin's window is unavailable" >&2; exit 1; }
    xdotool windowfocus --sync "$window"
    # The outer server repeats a held key as releases and presses, which no real keyboard sends KWin.
    xset r off
    export WAYLAND_DISPLAY=voco-delivery GDK_BACKEND=wayland VOCO_UINPUT_DISPLAY=:0
    unset DISPLAY
    dbus-update-activation-environment WAYLAND_DISPLAY GDK_BACKEND XDG_SESSION_TYPE XDG_CURRENT_DESKTOP
  fi
  case ${VOCO_DELIVERY_SUITE:-applications} in
    applications) exec /usr/bin/python3 "$ROOT_DIR/scripts/test-application-delivery.py" "$fixture" ;;
    browser) exec "${VOCO_DELIVERY_NODE:?Node.js is required for the browser suite}" \
      "$ROOT_DIR/scripts/test-browser-delivery.mjs" "$fixture/evidence" ;;
    fix) exec /usr/bin/python3 "$ROOT_DIR/scripts/test-fix-gnome.py" "$fixture" ;;
    *) echo 'Unsupported delivery test suite' >&2; exit 1 ;;
  esac
fi
export PATH="/tmp/native-deps/bin:/usr/bin:/bin"
export LD_LIBRARY_PATH="/tmp/native-deps/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
# Every test key goes to the private Xvfb. On gnome-wayland the nested Shell
# forwards it to its focused client, and DISPLAY later names XWayland.
export DISPLAY=:0 VOCO_DELIVERY_KEYBOARD_DISPLAY=:0 XDG_SESSION_TYPE=x11 GDK_BACKEND=x11
export GSETTINGS_BACKEND=memory GIO_USE_VFS=local
# GPU-free Xvfb: keep GTK4 on Cairo instead of slow software GL.
export GSK_RENDERER=cairo
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C.UTF-8
if [[ ${VOCO_DELIVERY_SHELL_MODE:-} == headless ]]; then
  # Nothing here needs an X server but the Shell's own XWayland.
  mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix
else
  Xvfb :0 -screen 0 1280x900x24 -nolisten tcp -noreset > "$fixture/evidence/xvfb.log" 2>&1 &
  for _ in {1..100}; do [[ -S /tmp/.X11-unix/X0 ]] && break; sleep .02; done
  [[ -S /tmp/.X11-unix/X0 ]] || { cat "$fixture/evidence/xvfb.log" >&2; exit 1; }
fi
exec dbus-run-session -- bash "${BASH_SOURCE[0]}" --session "$fixture"
