#!/usr/bin/env bash
# Install steps that setup.sh sources, embedded into the standalone installer
# by sync-installer-ui.py.

voco_verify_installed_package() {
  local expected_version="$1"
  local expected_architecture="$2"
  local package_record
  local installed_status
  local installed_version
  local installed_architecture
  local unexpected_field

  VOCO_INSTALL_ERROR=""
  if ! package_record="$(LC_ALL=C dpkg-query -W -f='${Status}\t${Version}\t${Architecture}\n' voco 2>/dev/null)"; then
    VOCO_INSTALL_ERROR="Package 'voco' is not installed after the package operation."
    return 1
  fi

  IFS=$'\t' read -r installed_status installed_version installed_architecture unexpected_field <<< "${package_record}"
  if [[ -n "${unexpected_field}" || -z "${installed_status}" || -z "${installed_version}" || -z "${installed_architecture}" ]]; then
    VOCO_INSTALL_ERROR="Package manager returned an incomplete VOCO installation record."
    return 1
  fi
  if [[ "${installed_status}" != "install ok installed" ]]; then
    VOCO_INSTALL_ERROR="Package 'voco' is not fully installed (status: ${installed_status})."
    return 1
  fi
  if [[ "${installed_version}" != "${expected_version}" ]]; then
    VOCO_INSTALL_ERROR="Installed VOCO version is ${installed_version}; expected ${expected_version}."
    return 1
  fi
  if [[ "${installed_architecture}" != "${expected_architecture}" ]]; then
    VOCO_INSTALL_ERROR="Installed VOCO architecture is ${installed_architecture}; expected ${expected_architecture}."
    return 1
  fi

  return 0
}

voco_package_record() {
  # VOCO's entry in the package database, with the time its files last changed: it
  # differs after every run that installed VOCO, over the same release too.
  if [[ "$1" == dnf ]]; then
    LC_ALL=C rpm -q --queryformat '%{VERSION}-%{RELEASE}\t%{INSTALLTIME}\n' voco 2>/dev/null </dev/null || true
  else
    LC_ALL=C dpkg-query -W -f='${Status}\t${Version}\t${db-fsys:Last-Modified}\n' voco 2>/dev/null || true
  fi
}

voco_apt_action() {
  # A plain install leaves the files of a release that is installed already as they
  # are, and one whose reinstallation was cut off as broken as it is, and reports
  # success: --reinstall puts them back. But APT can't reinstall a release that is
  # unpacked and not configured yet, as after a package's script failed. A plain
  # install finishes that one. "install -y" comes first, for a sudo policy that
  # permits just that.
  local package_record
  VOCO_APT_ACTION=(install -y)
  package_record="$(LC_ALL=C dpkg-query -W -f='${Status}\t${Version}\t${Architecture}\n' voco 2>/dev/null)" || return 0
  case "${package_record}" in
    $'install ok installed\t'"$1"$'\t'* | $'install reinstreq half-installed\t'"$1"$'\t'*) VOCO_APT_ACTION+=(--reinstall) ;;
  esac
}

voco_install_deb_package() {
  local deb_file="$1"
  local expected_version="$2"
  local expected_architecture="$3"
  local before result=0
  local -a packages

  VOCO_INSTALL_ERROR="" VOCO_INSTALL_NOTE=""
  deb_file="$(realpath -- "${deb_file}")" || return 1
  packages=("${deb_file}")
  voco_apt_action "${expected_version}"
  local -a install_command=(sudo apt-get "${VOCO_APT_ACTION[@]}" -o DPkg::Lock::Timeout=120 --)
  if declare -F voco_run_apt >/dev/null; then install_command=(voco_run_apt "${expected_version}"); fi
  before="$(voco_package_record apt)"
  "${install_command[@]}" "${packages[@]}" || result=$?
  if (( result == 130 )); then
    VOCO_INSTALL_ERROR="The installation was stopped. Run the installer again."
    return 130
  fi
  if (( result != 0 )); then
    # APT fails too after it installed VOCO, when another package was left half
    # configured: it tries to finish that one in the same run.
    if [[ "$(voco_package_record apt)" != "${before}" ]] &&
      voco_verify_installed_package "${expected_version}" "${expected_architecture}"; then
      VOCO_INSTALL_NOTE="VOCO is installed, but APT also reported the error above. If it names another package, run: sudo dpkg --configure -a"
      return 0
    fi
    VOCO_INSTALL_ERROR="APT could not install VOCO and its desktop dependencies. Resolve the error above, then run the installer again."
    return 1
  fi
  voco_verify_installed_package "${expected_version}" "${expected_architecture}"
}

voco_detect_package_manager() {
  # Ubuntu and Debian install the .deb with APT, Fedora the RPM with DNF. Either
  # can have the other's tools too, but only the database that installed the
  # system lists its own. Where rpm's doesn't, a system with both uses APT.
  # While another program installs software, rpm waits for it, without a word and
  # without end, where stdin is a terminal. So it never is for a question.
  VOCO_PACKAGE_MANAGER=""
  if command -v dnf >/dev/null 2>&1 && command -v rpm >/dev/null 2>&1; then
    VOCO_PACKAGE_MANAGER="dnf"
  fi
  if command -v apt-get >/dev/null 2>&1 && command -v dpkg-query >/dev/null 2>&1; then
    if [[ -z "${VOCO_PACKAGE_MANAGER}" ]] || dpkg-query -W dpkg >/dev/null 2>&1 || ! rpm -q rpm >/dev/null 2>&1 </dev/null; then
      VOCO_PACKAGE_MANAGER="apt"
    fi
  fi
  [[ -n "${VOCO_PACKAGE_MANAGER}" ]]
}

voco_check_tools() {
  # What the download, its checks and the installation run. A small system can
  # lack sudo, wget or gpgv: name all that is missing and the line that gets it.
  local tool package missing="" packages="" installer=apt group=sudo
  VOCO_TOOLS_ERROR=""
  if [[ "${VOCO_PACKAGE_MANAGER}" == dnf ]]; then installer=dnf group=wheel; fi
  for tool in sudo wget gpgv sha256sum base64 stat; do
    if command -v "${tool}" >/dev/null 2>&1; then continue; fi
    missing+="${missing:+, }${tool}"
    case "${installer} ${tool}" in
      "dnf wget") package=wget2-wget ;;
      "dnf gpgv") package=gnupg2-verify ;;
      *" sha256sum" | *" base64" | *" stat") package=coreutils ;;
      *) package="${tool}" ;;
    esac
    [[ " ${packages} " == *" ${package} "* ]] || packages+="${packages:+ }${package}"
  done
  [[ -n "${missing}" ]] || return 0
  VOCO_TOOLS_ERROR="The installer needs ${missing}, which this system lacks."
  if command -v sudo >/dev/null 2>&1; then
    VOCO_TOOLS_ERROR+=" Run: sudo ${installer} install ${packages}. Then run the installer again."
  elif (( EUID == 0 )); then
    VOCO_TOOLS_ERROR+=" Run: ${installer} install ${packages}. Then run the installer again."
  else
    VOCO_TOOLS_ERROR+=" As root (su -), run: ${installer} install ${packages}, then: usermod -aG ${group} $(id -un). Sign out and back in, then run the installer again."
  fi
  return 1
}

voco_check_platform_floors() {
  # Both packages need glibc_floor (check-devops.sh keeps it equal to theirs), and
  # the speech engine is built for AVX2, FMA and F16C with no fallback. Refuse only
  # a version or flag list that was read and falls short; leave anything unreadable
  # to the package manager.
  local cpuinfo="${1:-/proc/cpuinfo}" glibc_floor=2.39 version flags feature missing=""
  VOCO_PLATFORM_ERROR=""
  version="$(getconf GNU_LIBC_VERSION 2>/dev/null)" || version=""
  if [[ "${version}" =~ ^glibc\ ([0-9]+)\.([0-9]+) ]] &&
    (( 10#${BASH_REMATCH[1]} * 1000 + 10#${BASH_REMATCH[2]} < ${glibc_floor%.*} * 1000 + ${glibc_floor#*.} )); then
    VOCO_PLATFORM_ERROR="VOCO needs glibc ${glibc_floor} or later, as on Ubuntu 24.04 and 26.04, Debian 13 and Fedora 44; this system has ${version}."
    return 1
  fi
  flags="$(grep -m 1 '^flags' "${cpuinfo}" 2>/dev/null)" || return 0
  for feature in avx2 fma f16c; do
    [[ " ${flags#*:} " == *" ${feature} "* ]] || missing+="${missing:+, }${feature^^}"
  done
  if [[ -n "${missing}" ]]; then
    VOCO_PLATFORM_ERROR="VOCO's speech recognition needs a processor with AVX2, FMA and F16C; this one lacks ${missing}. In a virtual machine, pass the host CPU through."
    return 1
  fi
}

voco_check_sudo_rights() {
  # sudo and sudo-rs both say without a password that an account may use nothing
  # through sudo. Any other answer, "a password is required" above all, is left to
  # the install step, which asks for the password when it needs it.
  local answer group=sudo
  VOCO_SUDO_ERROR=""
  answer="$(LC_ALL=C sudo -n -v 2>&1)" && return 0
  if [[ "${answer}" == *"may not run sudo"* || "${answer}" == *"I'm afraid I can't do that"* ]]; then
    if [[ "${VOCO_PACKAGE_MANAGER}" == dnf ]]; then group=wheel; fi
    VOCO_SUDO_ERROR="Your account isn't allowed to use sudo, and VOCO needs it to install. Ask an administrator, or as root (su -) run: usermod -aG ${group} $(id -un). Then sign out and back in, and run the installer again."
    return 1
  fi
}

voco_check_snap() {
  # Both claim the same name on the session bus, so the snap's VOCO would answer
  # when the package's is opened. Fedora's snapd has no /snap of its own.
  local root="${1:-}" folder
  VOCO_SNAP_ERROR=""
  for folder in "${root}/snap" "${root}/var/lib/snapd/snap"; do
    [[ -e "${folder}/voco/current" ]] || continue
    VOCO_SNAP_ERROR="VOCO is installed as a snap, and only one VOCO can run. To install this one instead, run: sudo snap remove voco. Then run the installer again. To keep the snap, do nothing: the Snap Store updates it."
    return 1
  done
}

voco_verify_installed_rpm() {
  local expected_version="$1"
  local expected_architecture="$2"
  local package_record
  local installed_version
  local installed_architecture
  local unexpected_field

  VOCO_INSTALL_ERROR=""
  # rpm records only completed installations; expected_version is VERSION-RELEASE.
  if ! package_record="$(LC_ALL=C rpm -q --queryformat '%{VERSION}-%{RELEASE}\t%{ARCH}\n' voco 2>/dev/null </dev/null)"; then
    VOCO_INSTALL_ERROR="Package 'voco' is not installed after the package operation."
    return 1
  fi
  if [[ "${package_record}" == *$'\n'* ]]; then
    VOCO_INSTALL_ERROR="More than one VOCO package is installed. Remove the extra ones with DNF, then run the installer again."
    return 1
  fi

  IFS=$'\t' read -r installed_version installed_architecture unexpected_field <<< "${package_record}"
  if [[ -n "${unexpected_field}" || -z "${installed_version}" || -z "${installed_architecture}" ]]; then
    VOCO_INSTALL_ERROR="Package manager returned an incomplete VOCO installation record."
    return 1
  fi
  if [[ "${installed_version}" != "${expected_version}" ]]; then
    VOCO_INSTALL_ERROR="Installed VOCO version is ${installed_version}; expected ${expected_version}."
    return 1
  fi
  if [[ "${installed_architecture}" != "${expected_architecture}" ]]; then
    VOCO_INSTALL_ERROR="Installed VOCO architecture is ${installed_architecture}; expected ${expected_architecture}."
    return 1
  fi

  return 0
}

voco_install_rpm_package() {
  local rpm_file="$1"
  local expected_version="$2"
  local expected_architecture="$3"
  local before result=0

  VOCO_INSTALL_ERROR="" VOCO_INSTALL_NOTE=""
  rpm_file="$(realpath -- "${rpm_file}")" || return 1
  # As with APT's --reinstall, put back the files of a release that is installed
  # already. DNF has its own command for that, which installs nothing new. It also
  # mends a run that was stopped at its very end, which leaves the earlier release
  # recorded beside this one: "install" has nothing to do then.
  local action=install installed
  installed="$(LC_ALL=C rpm -q --queryformat '%{VERSION}-%{RELEASE}\t%{ARCH}\n' voco 2>/dev/null </dev/null)" || installed=""
  case $'\n'"${installed}"$'\n' in
    *$'\n'"${expected_version}"$'\t'"${expected_architecture}"$'\n'*) action=reinstall ;;
  esac
  # No "--" here: DNF 5 refuses it as an unknown argument. The path is absolute,
  # so DNF can't read it as an option.
  local -a install_command=(sudo dnf "${action}" -y)
  if declare -F voco_run_dnf >/dev/null; then install_command=(voco_run_dnf "${action}"); fi
  before="$(voco_package_record dnf)"
  "${install_command[@]}" "${rpm_file}" || result=$?
  if (( result == 130 )); then
    VOCO_INSTALL_ERROR="The installation was stopped. Run the installer again."
    return 130
  fi
  if (( result != 0 )); then
    if [[ "$(voco_package_record dnf)" != "${before}" ]] &&
      voco_verify_installed_rpm "${expected_version}" "${expected_architecture}"; then
      VOCO_INSTALL_NOTE="VOCO is installed, but DNF also reported the error above."
      return 0
    fi
    VOCO_INSTALL_ERROR="DNF could not install VOCO and its desktop dependencies. Resolve the error above, then run the installer again."
    return 1
  fi
  voco_verify_installed_rpm "${expected_version}" "${expected_architecture}"
}

voco_verify_desktop_input() {
  VOCO_INPUT_ERROR=""
  if ! VOCO_INPUT_ERROR="$(/usr/bin/voco --check-desktop-input 2>&1)"; then
    return 1
  fi
}
