#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "${ROOT_DIR}/scripts/lib/install-common.sh"

fail() {
  printf 'Installer helper test failed: %s\n' "$*" >&2
  exit 1
}

TEST_ROOT="$(mktemp -d)"
cleanup() {
  rm -rf "${TEST_ROOT}"
}
trap cleanup EXIT

MOCK_BIN="${TEST_ROOT}/mock-package-bin"
MOCK_PACKAGE_STATE="${TEST_ROOT}/mock-voco-package-state"
MOCK_PACKAGE_LOG="${TEST_ROOT}/mock-package.log"
MOCK_DEB="${TEST_ROOT}/voco-test.deb"
ORIGINAL_PATH="${PATH}"
mkdir -p "${MOCK_BIN}"
: > "${MOCK_DEB}"

cat > "${MOCK_BIN}/sudo" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
printf 'sudo\t%s\n' "$*" >> "${MOCK_PACKAGE_LOG:?}"
exec "$@"
SH

# The installer never runs dpkg itself; this only records an attempt.
cat > "${MOCK_BIN}/dpkg" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
printf 'dpkg\t%s\n' "$*" >> "${MOCK_PACKAGE_LOG:?}"
exit 64
SH

cat > "${MOCK_BIN}/apt-get" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
printf 'apt-get\t%s\n' "$*" >> "${MOCK_PACKAGE_LOG:?}"
if [[ "${MOCK_APT_EXIT:-0}" != "0" && "${MOCK_APT_OUTCOME:-}" != another-broken ]]; then
  exit "${MOCK_APT_EXIT}"
fi
# APT 2.8, 3.0 and 3.2 can't reinstall a release that isn't configured yet.
if [[ " $* " == *" --reinstall "* ]] && grep -Eqs "^install ok (unpacked|half-configured)" "${MOCK_PACKAGE_STATE:?}"; then
  echo "E: Internal Error, No file name for voco:amd64" >&2
  exit 100
fi
case "${MOCK_APT_OUTCOME:-installed}" in
  installed)
    printf 'install ok installed\t%s\t%s\n' \
      "${MOCK_EXPECTED_VERSION:?}" "${MOCK_EXPECTED_ARCHITECTURE:?}" > "${MOCK_PACKAGE_STATE:?}"
    ;;
  another-broken)
    printf 'install ok %s\t%s\t%s\n' "${MOCK_VOCO_STATE:-installed}" \
      "${MOCK_EXPECTED_VERSION:?}" "${MOCK_EXPECTED_ARCHITECTURE:?}" > "${MOCK_PACKAGE_STATE:?}"
    exit "${MOCK_APT_EXIT:?}"
    ;;
  removed)
    rm -f -- "${MOCK_PACKAGE_STATE:?}"
    ;;
  wrong-version)
    printf 'install ok installed\t2026.0.20\t%s\n' \
      "${MOCK_EXPECTED_ARCHITECTURE:?}" > "${MOCK_PACKAGE_STATE:?}"
    ;;
  wrong-architecture)
    printf 'install ok installed\t%s\tarm64\n' \
      "${MOCK_EXPECTED_VERSION:?}" > "${MOCK_PACKAGE_STATE:?}"
    ;;
  unpacked)
    printf 'install ok unpacked\t%s\t%s\n' \
      "${MOCK_EXPECTED_VERSION:?}" "${MOCK_EXPECTED_ARCHITECTURE:?}" > "${MOCK_PACKAGE_STATE:?}"
    ;;
  *)
    exit 65
    ;;
esac
SH

cat > "${MOCK_BIN}/dpkg-query" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
printf 'dpkg-query\t%s\n' "$*" >> "${MOCK_PACKAGE_LOG:?}"
[[ -f "${MOCK_PACKAGE_STATE:?}" ]] || exit 1
[[ "$*" != *Last-Modified* ]] || stat -c %y -- "${MOCK_PACKAGE_STATE}"
cat -- "${MOCK_PACKAGE_STATE}"
SH

chmod 0700 "${MOCK_BIN}/sudo" "${MOCK_BIN}/dpkg" "${MOCK_BIN}/apt-get" "${MOCK_BIN}/dpkg-query"
export PATH="${MOCK_BIN}:${ORIGINAL_PATH}"
export MOCK_PACKAGE_STATE MOCK_PACKAGE_LOG
export MOCK_EXPECTED_VERSION="2026.0.21"
export MOCK_EXPECTED_ARCHITECTURE="amd64"

reset_mock_package_case() {
  rm -f -- "${MOCK_PACKAGE_STATE}" "${MOCK_PACKAGE_LOG}"
  export MOCK_APT_EXIT=0
  export MOCK_APT_OUTCOME=installed
}

# APT receives only the local package, in both sessions: VOCO pastes through its
# own virtual keyboard, so no session needs an extra input package.
for session in x11 wayland; do
  reset_mock_package_case
  export XDG_SESSION_TYPE="$session"
  voco_install_deb_package "${MOCK_DEB}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}" ||
    fail "APT install was rejected: ${VOCO_INSTALL_ERROR}"
  grep -Fxq $'apt-get\tinstall -y -o DPkg::Lock::Timeout=120 -- '"${MOCK_DEB}" "${MOCK_PACKAGE_LOG}" ||
    fail "installer did not ask APT to wait for its lock and resolve exactly the local package"
  if grep -q '^dpkg\s' "${MOCK_PACKAGE_LOG}"; then
    fail "installer bypassed APT dependency resolution"
  fi
done

# APT calls an installed release done, whatever its files, and one whose
# reinstallation was cut off too: only --reinstall puts the files back. A release
# that is unpacked and not configured yet is finished by a plain install.
for recorded in 'install ok installed|2026.0.20|install -y' \
  "install ok installed|${MOCK_EXPECTED_VERSION}|install -y --reinstall" \
  "install ok unpacked|${MOCK_EXPECTED_VERSION}|install -y" \
  "install ok half-configured|${MOCK_EXPECTED_VERSION}|install -y" \
  'install reinstreq half-installed|2026.0.20|install -y' \
  "install reinstreq half-installed|${MOCK_EXPECTED_VERSION}|install -y --reinstall"; do
  reset_mock_package_case
  IFS='|' read -r status version action <<< "${recorded}"
  printf '%s\t%s\t%s\n' "${status}" "${version}" "${MOCK_EXPECTED_ARCHITECTURE}" > "${MOCK_PACKAGE_STATE}"
  voco_install_deb_package "${MOCK_DEB}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}" ||
    fail "APT install over '${status}' ${version} was rejected: ${VOCO_INSTALL_ERROR}"
  grep -Fxq $'apt-get\t'"${action} -o DPkg::Lock::Timeout=120 -- ${MOCK_DEB}" "${MOCK_PACKAGE_LOG}" ||
    fail "installer did not ask APT to ${action} over '${status}' ${version}"
done

for outcome in removed wrong-version wrong-architecture unpacked; do
  reset_mock_package_case
  export MOCK_APT_OUTCOME="$outcome"
  if voco_install_deb_package "${MOCK_DEB}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}"; then
    fail "APT result $outcome was incorrectly accepted"
  fi
  [[ -n "$VOCO_INSTALL_ERROR" ]] || fail "Missing package verification error"
done
reset_mock_package_case
export MOCK_APT_EXIT=100
if voco_install_deb_package "${MOCK_DEB}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}"; then
  fail "Failed APT installation was accepted"
fi
[[ "$VOCO_INSTALL_ERROR" == *APT* ]] || fail "APT failure returned an unclear error"
# APT fails too when it installed VOCO and can't finish another package. VOCO is
# installed then, over the same release too, but not where APT left it as it was.
for before in '' "${MOCK_EXPECTED_VERSION}"; do
  reset_mock_package_case
  [[ -z "${before}" ]] || printf 'install ok installed\t%s\tamd64\n' "${before}" > "${MOCK_PACKAGE_STATE}"
  export MOCK_APT_EXIT=100 MOCK_APT_OUTCOME=another-broken
  voco_install_deb_package "${MOCK_DEB}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}" ||
    fail "VOCO beside a broken package was not taken for installed: ${VOCO_INSTALL_ERROR}"
  [[ "${VOCO_INSTALL_NOTE}" == *'sudo dpkg --configure -a'* ]] || fail "No word about the broken package"
done
export MOCK_APT_OUTCOME=installed
if voco_install_deb_package "${MOCK_DEB}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}"; then
  fail "An APT that changed nothing was taken for an installation"
fi
export MOCK_APT_OUTCOME=another-broken MOCK_VOCO_STATE=half-configured
if voco_install_deb_package "${MOCK_DEB}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}"; then
  fail "A VOCO that APT left half configured was accepted"
fi
unset MOCK_VOCO_STATE
cat > "${MOCK_BIN}/voco" <<'SH'
#!/usr/bin/env bash
[[ "$*" == --check-desktop-input ]] || exit 64
if [[ "${MOCK_INPUT_READY}" != true ]]; then echo "VOCO can't open /dev/uinput. Sign out and back in once." >&2; exit 1; fi
echo "Desktop input is ready."
SH
chmod 0700 "${MOCK_BIN}/voco"
# Shadow only the packaged command; a PATH-installed legacy VOCO must never run.
/usr/bin/voco() { "${MOCK_BIN}/voco" "$@"; }
voco() { fail "Readiness used a PATH VOCO instead of the verified package"; }
export MOCK_INPUT_READY=false
if voco_verify_desktop_input; then fail "Installer accepted incomplete desktop setup"; fi
[[ "$VOCO_INPUT_ERROR" == *'/dev/uinput'* ]] || fail "Lost the actionable input error"
export MOCK_INPUT_READY=true
voco_verify_desktop_input || fail "Installer rejected ready desktop input"

# Fedora: DNF installs the local RPM; rpm reports what is installed.
MOCK_RPM="${TEST_ROOT}/voco-test.rpm"
: > "${MOCK_RPM}"
cat > "${MOCK_BIN}/dnf" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
printf 'dnf\t%s\n' "$*" >> "${MOCK_PACKAGE_LOG:?}"
# Fedora 44's DNF 5 refuses a "--" that ends the options.
for argument; do
  [[ "${argument}" != -- ]] || { echo 'Unknown argument "--" for command "install".' >&2; exit 2; }
done
if [[ "${MOCK_DNF_EXIT:-0}" != "0" && "${MOCK_DNF_OUTCOME:-}" != installed-and-failed ]]; then
  exit "${MOCK_DNF_EXIT}"
fi
case "${MOCK_DNF_OUTCOME:-installed}" in
  installed) printf '%s\t%s\n' "${MOCK_EXPECTED_VERSION:?}" "${MOCK_EXPECTED_ARCHITECTURE:?}" > "${MOCK_PACKAGE_STATE:?}" ;;
  installed-and-failed)
    printf '%s\t%s\n' "${MOCK_EXPECTED_VERSION:?}" "${MOCK_EXPECTED_ARCHITECTURE:?}" > "${MOCK_PACKAGE_STATE:?}"
    exit "${MOCK_DNF_EXIT:?}"
    ;;
  removed) rm -f -- "${MOCK_PACKAGE_STATE:?}" ;;
  wrong-version) printf '2026.0.20-1\t%s\n' "${MOCK_EXPECTED_ARCHITECTURE:?}" > "${MOCK_PACKAGE_STATE:?}" ;;
  wrong-architecture) printf '%s\taarch64\n' "${MOCK_EXPECTED_VERSION:?}" > "${MOCK_PACKAGE_STATE:?}" ;;
  two-installed)
    printf '%s\t%s\n2026.0.20-1\t%s\n' "${MOCK_EXPECTED_VERSION:?}" "${MOCK_EXPECTED_ARCHITECTURE:?}" \
      "${MOCK_EXPECTED_ARCHITECTURE:?}" > "${MOCK_PACKAGE_STATE:?}"
    ;;
  *) exit 65 ;;
esac
SH
cat > "${MOCK_BIN}/rpm" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
printf 'rpm\t%s\n' "$*" >> "${MOCK_PACKAGE_LOG:?}"
if [[ "$*" == "-q --queryformat %{VERSION}-%{RELEASE}\t%{INSTALLTIME}\n voco" ]]; then
  stat -c %y -- "${MOCK_PACKAGE_STATE:?}" 2>/dev/null
  exit
fi
# The installer must ask for VERSION-RELEASE and the architecture of voco only.
[[ "$*" == "-q --queryformat %{VERSION}-%{RELEASE}\t%{ARCH}\n voco" ]] || exit 64
if [[ ! -f "${MOCK_PACKAGE_STATE:?}" ]]; then
  echo "package voco is not installed"
  exit 1
fi
cat -- "${MOCK_PACKAGE_STATE}"
SH
chmod 0700 "${MOCK_BIN}/dnf" "${MOCK_BIN}/rpm"
export MOCK_EXPECTED_VERSION="2026.0.21-1"
export MOCK_EXPECTED_ARCHITECTURE="x86_64"

reset_mock_rpm_case() {
  rm -f -- "${MOCK_PACKAGE_STATE}" "${MOCK_PACKAGE_LOG}"
  export MOCK_DNF_EXIT=0
  export MOCK_DNF_OUTCOME=installed
}

reset_mock_rpm_case
voco_install_rpm_package "${MOCK_RPM}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}" ||
  fail "DNF install was rejected: ${VOCO_INSTALL_ERROR}"
grep -Fxq $'dnf\tinstall -y '"${MOCK_RPM}" "${MOCK_PACKAGE_LOG}" ||
  fail "installer did not ask DNF to resolve exactly the local RPM"
# DNF calls an installed release done, whatever its files: only "reinstall" puts
# them back, and only when exactly that release is installed. An installation
# stopped at its very end leaves the earlier release beside it.
for installed in '2026.0.20-1 install' "${MOCK_EXPECTED_VERSION} reinstall" "2026.0.20-1 ${MOCK_EXPECTED_VERSION} reinstall"; do
  reset_mock_rpm_case
  printf "%s\t${MOCK_EXPECTED_ARCHITECTURE}\n" ${installed% *} > "${MOCK_PACKAGE_STATE}"
  voco_install_rpm_package "${MOCK_RPM}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}" ||
    fail "DNF install over ${installed% *} was rejected: ${VOCO_INSTALL_ERROR}"
  grep -Fxq $'dnf\t'"${installed##* } -y ${MOCK_RPM}" "${MOCK_PACKAGE_LOG}" ||
    fail "installer did not ask DNF to ${installed##* } over ${installed% *}"
done
if grep -Eq $'^rpm\t(-i|-U|--install|--upgrade)' "${MOCK_PACKAGE_LOG}"; then
  fail "installer bypassed DNF dependency resolution"
fi
for outcome in removed wrong-version wrong-architecture two-installed; do
  reset_mock_rpm_case
  export MOCK_DNF_OUTCOME="$outcome"
  if voco_install_rpm_package "${MOCK_RPM}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}"; then
    fail "DNF result $outcome was incorrectly accepted"
  fi
  [[ -n "$VOCO_INSTALL_ERROR" ]] || fail "Missing RPM verification error"
done
reset_mock_rpm_case
export MOCK_DNF_EXIT=1
if voco_install_rpm_package "${MOCK_RPM}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}"; then
  fail "Failed DNF installation was accepted"
fi
[[ "$VOCO_INSTALL_ERROR" == *DNF* ]] || fail "DNF failure returned an unclear error"
# DNF can install VOCO and still fail, as when it is stopped at the very end.
export MOCK_DNF_OUTCOME=installed-and-failed
for again in '' again; do
  voco_install_rpm_package "${MOCK_RPM}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}" ||
    fail "VOCO was not taken for installed ${again}: ${VOCO_INSTALL_ERROR}"
  [[ "${VOCO_INSTALL_NOTE}" == *DNF* ]] || fail "No word about DNF's failure"
done
export MOCK_DNF_OUTCOME=installed
if voco_install_rpm_package "${MOCK_RPM}" "${MOCK_EXPECTED_VERSION}" "${MOCK_EXPECTED_ARCHITECTURE}"; then
  fail "A DNF that changed nothing was taken for an installation"
fi

# The package manager decides the format. Where a system has both, as Fedora has
# with its apt package, the one whose database lists its own tool installed it.
DETECT_BIN="${TEST_ROOT}/detect-bin"
mkdir -p "${DETECT_BIN}"
cat > "${MOCK_BIN}/package-database" <<'SH'
#!/bin/bash
case "${0##*/} $*" in
  "dpkg-query -W dpkg") [[ "${MOCK_SYSTEM:-}" == debian ]] ;;
  "rpm -q rpm") [[ "${MOCK_SYSTEM:-}" == fedora ]] ;;
  *) exit 64 ;;
esac
SH
chmod 0700 "${MOCK_BIN}/package-database"
detect_with() {
  rm -f -- "${DETECT_BIN}"/*
  local tool
  for tool in "$@"; do ln -s "${MOCK_BIN}/package-database" "${DETECT_BIN}/${tool}"; done
  hash -r
  PATH="${DETECT_BIN}" voco_detect_package_manager
}
detect_with apt-get dpkg-query && [[ "${VOCO_PACKAGE_MANAGER}" == apt ]] || fail "APT system not detected"
detect_with dnf rpm && [[ "${VOCO_PACKAGE_MANAGER}" == dnf ]] || fail "DNF system not detected"
for system in debian:apt fedora:dnf unknown:apt; do
  export MOCK_SYSTEM="${system%:*}"
  detect_with apt-get dpkg-query dnf rpm && [[ "${VOCO_PACKAGE_MANAGER}" == "${system#*:}" ]] ||
    fail "A ${MOCK_SYSTEM} system with both package managers must use ${system#*:}, not ${VOCO_PACKAGE_MANAGER}"
done
unset MOCK_SYSTEM
for tools in "" "apt-get" "dnf" "dpkg-query rpm"; do
  if detect_with ${tools}; then fail "Incomplete package tools '${tools}' were accepted"; fi
  [[ -z "${VOCO_PACKAGE_MANAGER}" ]] || fail "Detection left a package manager for '${tools}'"
done
export PATH="${ORIGINAL_PATH}"

# Platform floors refuse only a glibc version or processor flag list that was
# read and falls short; anything unreadable is left to the package manager.
PLATFORM_BIN="${TEST_ROOT}/platform-bin"
mkdir -p "${PLATFORM_BIN}"
cat > "${PLATFORM_BIN}/getconf" <<'SH'
#!/usr/bin/env bash
[[ "$*" == GNU_LIBC_VERSION && -n "${MOCK_GLIBC}" ]] || exit 1
printf '%s\n' "${MOCK_GLIBC}"
SH
chmod 0700 "${PLATFORM_BIN}/getconf"
printf 'processor\t: 0\nflags\t\t: fpu sse2 avx avx2 fma f16c bmi2\n\nprocessor\t: 1\nflags\t\t: fpu sse2 avx avx2 fma f16c bmi2\n' \
  > "${TEST_ROOT}/cpuinfo"
printf 'flags\t\t: fpu sse2 avx avx2 fma4 f16c\n' > "${TEST_ROOT}/cpuinfo-fma4"
printf 'flags\t\t: fpu sse2 avx fma\n' > "${TEST_ROOT}/cpuinfo-old"
printf 'processor\t: 0\n' > "${TEST_ROOT}/cpuinfo-no-flags"
platform_floors() {
  hash -r
  MOCK_GLIBC="$1" PATH="${PLATFORM_BIN}:${ORIGINAL_PATH}" voco_check_platform_floors "${2:-${TEST_ROOT}/cpuinfo}"
}
for glibc in 'glibc 2.39' 'glibc 2.43' 'glibc 2.43.9000' 'glibc 3.0' '' 'musl libc' 'glibc stable'; do
  platform_floors "${glibc}" || fail "Platform check refused '${glibc}': ${VOCO_PLATFORM_ERROR}"
done
if platform_floors 'glibc 2.36'; then fail "glibc 2.36 was accepted"; fi
[[ "${VOCO_PLATFORM_ERROR}" == *'glibc 2.39 or later'*'glibc 2.36.' ]] || fail "Old glibc returned an unclear error"
if platform_floors 'glibc 2.39' "${TEST_ROOT}/cpuinfo-fma4"; then fail "FMA4 was taken for FMA"; fi
[[ "${VOCO_PLATFORM_ERROR}" == *'lacks FMA.'* ]] || fail "Missing FMA returned an unclear error"
if platform_floors 'glibc 2.39' "${TEST_ROOT}/cpuinfo-old"; then fail "A processor without AVX2 or F16C was accepted"; fi
[[ "${VOCO_PLATFORM_ERROR}" == *'lacks AVX2, F16C.'* ]] || fail "Missing flags were not all named"
for cpuinfo in "${TEST_ROOT}/missing-cpuinfo" "${TEST_ROOT}/cpuinfo-no-flags"; do
  platform_floors 'glibc 2.39' "${cpuinfo}" || fail "Unreadable processor flags blocked the install"
done

# What a small system lacks is named at once, with the packages that hold it.
TOOLS_BIN="${TEST_ROOT}/tools-bin"
missing_tools() {
  local tool
  rm -rf -- "${TOOLS_BIN}"
  mkdir -p "${TOOLS_BIN}"
  for tool in sudo wget gpgv sha256sum base64 stat; do
    [[ " $2 " == *" ${tool} "* ]] || printf '#!/bin/sh\n' > "${TOOLS_BIN}/${tool}"
  done
  printf '#!/bin/sh\necho fixture\n' > "${TOOLS_BIN}/id"
  chmod 0700 "${TOOLS_BIN}"/*
  hash -r
  VOCO_PACKAGE_MANAGER="$1" PATH="${TOOLS_BIN}" voco_check_tools
}
missing_tools apt '' || fail "A system with every tool was refused: ${VOCO_TOOLS_ERROR}"
while IFS='|' read -r manager missing remedy; do
  if missing_tools "${manager}" "${missing}"; then fail "${manager} without ${missing} was accepted"; fi
  [[ "${VOCO_TOOLS_ERROR}" == *"needs ${missing// /, },"*"${remedy}"*'run the installer again.' ]] ||
    fail "No remedy for ${manager} without ${missing}: ${VOCO_TOOLS_ERROR}"
done <<'CASES'
apt|wget gpgv|Run: sudo apt install wget gpgv.
dnf|wget gpgv|Run: sudo dnf install wget2-wget gnupg2-verify.
apt|sha256sum stat|Run: sudo apt install coreutils.
CASES
for case in 'apt sudo' 'dnf wheel'; do
  if missing_tools "${case% *}" 'sudo wget'; then fail "A system without sudo was accepted"; fi
  remedy=" run: ${case% *} install sudo wget"
  [[ "${case% *}" == apt ]] || remedy+=2-wget
  if (( EUID == 0 )); then remedy="${remedy/ run/ Run}."; else remedy+=", then: usermod -aG ${case#* } fixture."; fi
  [[ "${VOCO_TOOLS_ERROR}" == *"${remedy}"* ]] || fail "No remedy without sudo: ${VOCO_TOOLS_ERROR}"
done

# sudo's own words, from sudo 1.9.15 and 1.9.17 and sudo-rs 0.2.13, to `sudo -n -v`.
SUDO_BIN="${TEST_ROOT}/sudo-bin"
mkdir -p "${SUDO_BIN}"
cat > "${SUDO_BIN}/sudo" <<'SH'
#!/usr/bin/env bash
[[ "$*" == "-n -v" && "${LC_ALL:-}" == C ]] || exit 64
if [[ -z "${MOCK_SUDO_ANSWER}" ]]; then exit 0; fi
printf '%s\n' "${MOCK_SUDO_ANSWER}" >&2
exit 1
SH
chmod 0700 "${SUDO_BIN}/sudo"
sudo_rights() {
  hash -r
  MOCK_SUDO_ANSWER="$1" VOCO_PACKAGE_MANAGER="${2:-apt}" PATH="${SUDO_BIN}:${ORIGINAL_PATH}" voco_check_sudo_rights
}
for answer in '' 'sudo: a password is required' 'sudo: interactive authentication is required' 'sudo: something new'; do
  sudo_rights "${answer}" || fail "'${answer}' was taken for an account without sudo rights"
done
for answer in 'Sorry, user fixture may not run sudo on fixture.' "sudo: I'm sorry fixture. I'm afraid I can't do that"; do
  if sudo_rights "${answer}"; then fail "'${answer}' was not understood"; fi
  [[ "${VOCO_SUDO_ERROR}" == "Your account isn't allowed to use sudo,"*"usermod -aG sudo $(id -un)."* ]] || fail "No remedy for an account without sudo rights"
done
if sudo_rights 'Sorry, user fixture may not run sudo on fixture.' dnf; then fail "Fedora's account was accepted"; fi
[[ "${VOCO_SUDO_ERROR}" == *"usermod -aG wheel $(id -un)."* ]] || fail "Fedora's group for administrators is wheel"

# setup.sh asks for a password only where APT needs one: "sudo -v" asks an account
# with a rule that needs none too, if another of its rules wants one.
SETUP_ASKS="$(sed -n '/^    if ! sudo -n -v/,/^    fi$/p' "${ROOT_DIR}/scripts/setup.sh")"
[[ "${SETUP_ASKS}" == *'sudo -v ||'* ]] || fail "setup.sh's password question was not found"
for free in true false; do
  asked="$(dim() { :; }; sudo() { case "$*" in -v) echo asks ;; '-n -v') false ;; *) "${free}" ;; esac; }; eval "${SETUP_ASKS}")"
  case "${free} ${asked}" in "true " | "false asks") ;; *) fail "setup.sh asked '${asked}' where APT runs without a password: ${free}" ;; esac
done

# VOCO's snap, where snapd keeps it on Ubuntu and on Fedora.
SNAP_ROOT="${TEST_ROOT}/snap-root"
mkdir -p "${SNAP_ROOT}/snap/other/current" "${SNAP_ROOT}/snap/voco"
voco_check_snap "${SNAP_ROOT}" || fail "Another snap, or what a removed one left, was taken for VOCO's"
for folder in snap var/lib/snapd/snap; do
  rm -rf "${SNAP_ROOT}"
  mkdir -p "${SNAP_ROOT}/${folder}/voco/x1"
  ln -s x1 "${SNAP_ROOT}/${folder}/voco/current"
  if voco_check_snap "${SNAP_ROOT}"; then fail "VOCO's snap in /${folder} was not seen"; fi
  [[ "${VOCO_SNAP_ERROR}" == *"sudo snap remove voco"* ]] || fail "No remedy for VOCO's snap"
done
echo "Installer helper behavior is valid."
