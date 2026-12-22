#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
USERNS_POLICY="/proc/sys/kernel/apparmor_restrict_unprivileged_userns"
ORIGINAL_USERNS_POLICY=""
case "${1:-}" in
  "") TEST_SCRIPT="test-private-ibus-engine.sh" ;;
  --application-delivery) TEST_SCRIPT="test-application-delivery.sh"; export VOCO_DELIVERY_SUITE=applications ;;
  --browser-delivery) TEST_SCRIPT="test-application-delivery.sh"; export VOCO_DELIVERY_SUITE=browser ;;
  --fix-application)
    : "${VOCO_NATIVE_APP_BINARY:?Set the built application executable}"
    TEST_SCRIPT="test-application-delivery.sh"
    export VOCO_DELIVERY_SUITE=fix VOCO_DELIVERY_PLATFORM=gnome-wayland
    ;;
  --fix-shortcuts)
    : "${VOCO_NATIVE_APP_BINARY:?Set the built application executable}"
    : "${VOCO_DELIVERY_EVIDENCE_DIR:?Set a directory for evidence}"
    TEST_SCRIPT="test-application-delivery.sh"
    export VOCO_DELIVERY_SUITE=fix VOCO_FIX_RECOGNIZER=scripted
    ;;
  --gnome-panel)
    : "${VOCO_NATIVE_DEPS:?Set the installed or extracted Xvfb root/usr}"
    : "${VOCO_PANEL_EVIDENCE_DIR:?Set a fresh directory for GNOME evidence}"
    TEST_SCRIPT="test-gnome-panel.sh"
    ;;
  --gnome-portals)
    : "${VOCO_PORTAL_TEST_BINARY:?Set the lib test binary that cargo test --lib --no-run built}"
    : "${VOCO_PORTAL_EVIDENCE_DIR:?Set a fresh directory for portal evidence}"
    TEST_SCRIPT="test-gnome-portals.sh"
    ;;
  --gnome-panel-container)
    : "${VOCO_PANEL_IMAGE:?Set a Fedora image pinned by digest}"
    : "${VOCO_PANEL_EVIDENCE_DIR:?Set a fresh directory for GNOME evidence}"
    TEST_SCRIPT="test-gnome-panel-container.sh"
    ;;
  --native-desktop) TEST_SCRIPT="test-native-desktop.sh" ;;
  --native-pulse-latency)
    : "${VOCO_NATIVE_PULSE_EVIDENCE_DIR:?Set a fresh directory for native Pulse evidence}"
    TEST_SCRIPT="test-native-capture-pulse-latency.py"
    ;;
  --native-wayland)
    : "${VOCO_WAYLAND_DEPS:?Set the installed or extracted Weston root/usr}"
    : "${VOCO_WAYLAND_EVIDENCE_DIR:?Set a directory for Wayland evidence}"
    TEST_SCRIPT="test-native-wayland.sh"
    ;;
  --browser-application)
    : "${VOCO_BROWSER_HOST_BINARY:?Set the packaged native host executable}"
    : "${VOCO_BROWSER_EXTENSION_DIR:?Set the packaged Chromium extension directory}"
    : "${VOCO_NATIVE_APP_BINARY:?Set the built application executable}"
    : "${VOCO_BROWSER_EVIDENCE_DIR:?Set a directory for browser application evidence}"
    TEST_SCRIPT="test-browser-full-app.sh"
    ;;
  --browser-toolbar)
    : "${VOCO_NATIVE_APP_BINARY:?Set the built application executable}"
    : "${VOCO_BROWSER_HOST_BINARY:?Set the built native host executable}"
    : "${VOCO_BROWSER_EVIDENCE_DIR:?Set a fresh directory for toolbar evidence}"
    TEST_SCRIPT="test-browser-toolbar-app.sh"
    ;;
  --full-application)
    : "${VOCO_NATIVE_APP_BINARY:?Set the built application executable}"
    : "${VOCO_NATIVE_EVIDENCE_DIR:?Set a directory for native application evidence}"
    TEST_SCRIPT="test-native-desktop.sh"
    ;;
  *) echo "Unknown hosted IBus test selection: $1" >&2; exit 1 ;;
esac

if [[ "${GITHUB_ACTIONS:-}" != "true" ]]; then
  echo "The hosted IBus wrapper may run only on an ephemeral GitHub Actions runner." >&2
  exit 1
fi

restore_userns_policy() {
  local status=$?
  trap - EXIT
  if [[ -n "${ORIGINAL_USERNS_POLICY}" ]]; then
    sudo -n sysctl -q -w \
      "kernel.apparmor_restrict_unprivileged_userns=${ORIGINAL_USERNS_POLICY}" \
      >/dev/null
  fi
  exit "${status}"
}
trap restore_userns_policy EXIT

# Ubuntu 24.04's hosted-runner AppArmor policy can deny Bubblewrap's
# loopback setup. Relax only that ephemeral policy for this test, then restore
# it even when the test fails. Bubblewrap still creates private user, network,
# mount, IPC, PID, and UTS namespaces in test-private-ibus-engine.sh.
if [[ -r "${USERNS_POLICY}" ]]; then
  current_userns_policy="$(<"${USERNS_POLICY}")"
  if [[ "${current_userns_policy}" == "1" ]]; then
    ORIGINAL_USERNS_POLICY="${current_userns_policy}"
    sudo -n sysctl -q -w kernel.apparmor_restrict_unprivileged_userns=0 \
      >/dev/null
  fi
fi

if [[ "${1:-}" == --browser-application ]]; then
  browser_evidence="${VOCO_BROWSER_EVIDENCE_DIR}"
  VOCO_BROWSER_LONG_CAPTURE=0 VOCO_BROWSER_EVIDENCE_DIR="${browser_evidence}/short" \
    bash "${ROOT_DIR}/scripts/${TEST_SCRIPT}"
  VOCO_BROWSER_LONG_CAPTURE=1 VOCO_BROWSER_EVIDENCE_DIR="${browser_evidence}/long" \
    bash "${ROOT_DIR}/scripts/${TEST_SCRIPT}"
elif [[ "${1:-}" == --native-pulse-latency ]]; then
  mkdir -m 700 "${VOCO_NATIVE_PULSE_EVIDENCE_DIR}"
  for fixture in short long; do
    PYTHONDONTWRITEBYTECODE=1 python3 "${ROOT_DIR}/scripts/${TEST_SCRIPT}" \
      --fixture "${fixture}" --output "${VOCO_NATIVE_PULSE_EVIDENCE_DIR}/${fixture}"
  done
  if PYTHONDONTWRITEBYTECODE=1 python3 "${ROOT_DIR}/scripts/${TEST_SCRIPT}" \
    --fixture long --tick-ms 500 --output "${VOCO_NATIVE_PULSE_EVIDENCE_DIR}/starved"; then
    echo "Starved capture unexpectedly reported healthy completion." >&2
    exit 1
  fi
  python3 -c 'import json,sys; result=json.load(open(sys.argv[1])); assert result.get("error") == "capture-duration-deficit" and result["passed"] is False; print("PASS: starved capture rejected missing audio")' \
    "${VOCO_NATIVE_PULSE_EVIDENCE_DIR}/starved/result.json"
elif [[ "${1:-}" == --fix-shortcuts ]]; then
  evidence="${VOCO_DELIVERY_EVIDENCE_DIR}"
  VOCO_DELIVERY_PLATFORM=kwin VOCO_FIX_FIELDS=gtk3,webkit VOCO_DELIVERY_EVIDENCE_DIR="${evidence}/kwin" \
    bash "${ROOT_DIR}/scripts/${TEST_SCRIPT}"
  VOCO_DELIVERY_PLATFORM=x11 VOCO_FIX_FIELDS=gtk3 VOCO_FIX_RACE=12 VOCO_DELIVERY_EVIDENCE_DIR="${evidence}/x11-fast" \
    bash "${ROOT_DIR}/scripts/${TEST_SCRIPT}"
elif [[ "${1:-}" == --full-application ]]; then
  application_evidence="${VOCO_NATIVE_EVIDENCE_DIR}"
  for app_case in delivery focus-switch spelling lock screensaver lockers web-process modifier-hold slow-reader super-key default-microphone recognition-failure held-command fix launcher autostart; do
    # The web-process case sometimes loses the Alt+D after the reload (#153):
    # its IBus engine traces each shortcut decision into callbacks.log.
    trace=0
    [[ ${app_case} == web-process ]] && trace=1
    VOCO_NATIVE_TRACE="${trace}" VOCO_NATIVE_APP_CASE="${app_case}" VOCO_NATIVE_EVIDENCE_DIR="${application_evidence}/${app_case}" \
      PYTHONDONTWRITEBYTECODE=1 bash "${ROOT_DIR}/scripts/${TEST_SCRIPT}"
  done
else
  PYTHONDONTWRITEBYTECODE=1 bash "${ROOT_DIR}/scripts/${TEST_SCRIPT}"
fi
